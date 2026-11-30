import base64
import io
import json
import os
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from confluence import parser
from confluence_client import Client, ConfluenceError, InputError, V1, V2, credentials


class CommandsTest(unittest.TestCase):
    def run_command(self, client, *argv):
        args = parser().parse_args(argv)
        return args.handler(client, args)

    def test_title_edit_keeps_the_body_and_increments_the_reviewed_version(self):
        client = Mock()
        body = '<ac:structured-macro ac:name="info"><ac:rich-text-body><p>Keep me</p></ac:rich-text-body></ac:structured-macro>'
        client.request.side_effect = [
            {"title": "Before", "status": "current", "version": {"number": 7}, "body": {"storage": {"value": body}}},
            {"title": "After", "version": {"number": 8}},
        ]
        path = f"{V2}/pages/12345"
        result = self.run_command(client, "page", "edit", "12345", "--version", "7", "--title", "After")
        self.assertEqual(result["version"]["number"], 8)
        self.assertEqual(client.request.call_args_list[0].args, ("GET", path))
        self.assertEqual(client.request.call_args_list[0].kwargs["query"], {"status": "current", "body-format": "storage"})
        client.request.assert_called_with("PUT", path, payload={
            "id": "12345", "status": "current", "title": "After",
            "version": {"number": 8}, "body": {"representation": "storage", "value": body},
        })

    def test_stale_edit_never_writes(self):
        client = Mock()
        client.request.return_value = {"status": "current", "version": {"number": 8}}
        with self.assertRaises(ConfluenceError) as raised:
            self.run_command(client, "page", "edit", "12345", "--version", "7", "--title", "After")
        self.assertEqual(raised.exception.status, 409)
        client.request.assert_called_once_with(
            "GET", f"{V2}/pages/12345", query={"status": "current", "body-format": "storage"},
        )

    def test_blog_edit_sends_adf_as_a_string_and_retains_title(self):
        client = Mock()
        client.request.return_value = {"title": "Release notes", "status": "current", "version": {"number": 3}}
        body = '{"type":"doc","version":1,"content":[{"type":"paragraph"}]}\n'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "body.json"
            path.write_text(body, encoding="utf-8")
            self.run_command(client, "blog", "edit", "12346", "--version", "3", "--format", "atlas_doc_format",
                             "--body-file", str(path))
        client.request.assert_called_with("PUT", f"{V2}/blogposts/12346", payload={
            "id": "12346", "status": "current", "title": "Release notes",
            "version": {"number": 4}, "body": {"representation": "atlas_doc_format", "value": body},
        })

    def test_inline_edit_uses_its_own_endpoint_and_version(self):
        client = Mock()
        client.request.return_value = {"version": {"number": 2}}
        self.run_command(client, "comment", "edit", "30001", "--kind", "inline", "--version", "2",
                         "--text", "A < B\nNext line")
        path = f"{V2}/inline-comments/30001"
        self.assertEqual(client.request.call_args_list[0].args, ("GET", path))
        client.request.assert_called_with("PUT", path, payload={
            "version": {"number": 3},
            "body": {"representation": "storage", "value": "<p>A &lt; B<br />Next line</p>"},
        })

    def test_page_create_and_label_remove_target_the_requested_items(self):
        client = Mock()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "new.xhtml"
            path.write_text("<p>Guide</p>", encoding="utf-8")
            self.run_command(client, "page", "create", "10001", "Guide",
                             "--parent", "12345", "--draft", "--body-file", str(path))
        client.request.assert_called_with("POST", f"{V2}/pages", payload={
            "spaceId": "10001", "title": "Guide", "status": "draft", "parentId": "12345",
            "body": {"representation": "storage", "value": "<p>Guide</p>"},
        })
        self.run_command(client, "label", "remove", "12345", "team/cloud")
        client.request.assert_called_with("DELETE", f"{V1}/content/12345/label", query={"name": "team/cloud"})


class TransportTest(unittest.TestCase):
    def setUp(self):
        with patch("confluence_client.credentials", return_value=("https://example.atlassian.net", "encoded", "api-token")):
            self.client = Client()
        self.client.opener = Mock()

    def respond(self, data, **headers):
        response = io.BytesIO(json.dumps(data).encode("utf-8"))
        response.status = 200
        response.headers = Message()
        for name, value in headers.items():
            response.headers[name] = value
        self.client.opener.open.return_value = response

    def test_search_encodes_query_once_and_extracts_cursor(self):
        self.respond({
            "results": [{"content": {"id": "12345"}}],
            "_links": {"next": "/wiki/rest/api/search?cursor=m%2B%2F%3D"},
        })
        cql = 'type = page AND (title ~ "R&D")'
        args = parser().parse_args(["search", cql, "--cursor", "c+/="])
        self.assertEqual(args.handler(self.client, args), {
            "items": [{"content": {"id": "12345"}}], "nextCursor": "m+/=",
        })
        request = self.client.opener.open.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Basic encoded")
        url = urlsplit(request.full_url)
        self.assertEqual(url.path, f"{V1}/search")
        self.assertEqual(parse_qs(url.query), {"cql": [cql], "cursor": ["c+/="], "limit": ["25"]})

    def test_reads_v2_link_header_and_retains_path_for_continuation(self):
        self.respond({"results": []}, Link=(
            '</wiki/api/v2/spaces?cursor=previous>; rel="prev", '
            '<https://example.atlassian.net/wiki/api/v2/spaces?cursor=n%2Bext>; rel="next"'
        ))
        result = self.client.request("GET", f"{V2}/spaces", paginated=True)
        self.assertEqual(result, {"items": [], "nextCursor": "n+ext"})

    def test_rejects_paths_that_could_change_the_endpoint(self):
        for path in ("https://other.example/wiki/api/v2/pages", f"{V2}/../pages", f"{V1}/%2e%2e/pages",
                     f"{V2}/pages?title=guide", f"{V2}//pages"):
            with self.subTest(path=path), self.assertRaises(InputError):
                self.client.request("GET", path)
        self.client.opener.open.assert_not_called()

    def test_rate_limit_redacts_token_and_does_not_retry_a_write(self):
        headers = Message()
        headers["Retry-After"] = "10"
        self.client.opener.open.side_effect = HTTPError(
            f"https://example.atlassian.net{V2}/pages", 429, "Too Many Requests", headers,
            io.BytesIO(b'{"message":"api-token and encoded"}'),
        )
        with self.assertRaises(ConfluenceError) as raised:
            self.client.request("POST", f"{V2}/pages", payload={"title": "Guide"})
        self.assertEqual(raised.exception.status, 429)
        self.assertEqual(raised.exception.retry_after, "10")
        self.assertNotIn("api-token", str(raised.exception))
        self.assertNotIn("encoded", str(raised.exception))
        self.client.opener.open.assert_called_once()


class CredentialsTest(unittest.TestCase):
    def test_uses_worker_state_and_selects_the_site_or_confluence_gateway(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ, {"KIAO_WORKER_STATE_PATH": directory, "KIAO_WORKER_DCMS_ROOT": "/invalid"},
        ):
            path = Path(directory) / "atlassian.json"
            settings = {"url": "https://example.atlassian.net/wiki/", "email": "user@example.com", "token": "secret"}
            path.write_text(json.dumps({"confluence": settings}), encoding="utf-8")
            authorization = base64.b64encode(b"user@example.com:secret").decode("ascii")
            self.assertEqual(credentials(), ("https://example.atlassian.net", authorization, "secret"))
            cloud_id = "16bdfdba-1748-404e-b11e-bc2ccae1b6e5"
            settings["cloudId"] = cloud_id
            path.write_text(json.dumps({"confluence": settings}), encoding="utf-8")
            self.assertEqual(credentials(), (f"https://api.atlassian.com/ex/confluence/{cloud_id}", authorization, "secret"))


if __name__ == "__main__":
    unittest.main()
