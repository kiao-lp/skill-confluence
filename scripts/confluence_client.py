"""Worker credentials and JSON transport for Confluence Cloud."""

import base64
import http.client
import json
import os
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

V1 = "/wiki/rest/api"
V2 = "/wiki/api/v2"
REST_PATH = re.compile(r"/wiki/(?:rest/api|api/v2)(?:/[a-zA-Z0-9_.~:@-]+)+")
NO_BODY = object()


class InputError(Exception):
    pass


class ConfluenceError(Exception):
    def __init__(self, message, *, status=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def credentials():
    state = os.environ.get("KIAO_WORKER_STATE_PATH")
    root = os.environ.get("KIAO_WORKER_DCMS_ROOT") or os.environ.get("KIAO_WORKER_ROOT_PATH") or "/tmp"
    path = (Path(state) if state else Path(root) / ".kiao-config") / "atlassian.json"
    if not path.is_absolute():
        raise InputError("KIAO_WORKER_STATE_PATH must resolve to an absolute directory")
    try:
        config = json.loads(path.read_bytes())
    except OSError as exc:
        raise InputError(f"Cannot read {path} ({exc.strerror})") from None
    except ValueError:
        raise InputError(f"Invalid JSON in {path}") from None

    section = config.get("confluence") if isinstance(config, dict) else None
    if not isinstance(section, dict):
        raise InputError(f"Set the confluence object in {path}")

    def required(name):
        value = section.get(name)
        if not isinstance(value, str) or not value.strip():
            raise InputError(f"Set confluence.{name} in {path}")
        return value.strip()

    url, email, token = (required(key) for key in ("url", "email", "token"))
    try:
        site = urlsplit(url)
        valid = (
            site.scheme == "https" and site.hostname and site.port != 0
            and not any(ch in site.netloc for ch in "@\\%")
            and site.path in ("", "/", "/wiki", "/wiki/")
            and not any(ch in "?#" or ch.isspace() or ord(ch) < 32 for ch in url)
        )
    except ValueError:
        valid = False
    if not valid:
        raise InputError(f"confluence.url in {path} must be an HTTPS site origin or its /wiki URL")
    if ":" in email or any(ch.isspace() or ord(ch) < 32 for ch in email + token):
        raise InputError(f"Invalid confluence.email or confluence.token in {path}")

    base = f"https://{site.netloc}"
    if "cloudId" in section:
        try:
            cloud_id = UUID(required("cloudId"))
        except ValueError:
            raise InputError(f"confluence.cloudId in {path} must be a UUID") from None
        base = f"https://api.atlassian.com/ex/confluence/{cloud_id}"
    authorization = base64.b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")
    return base, authorization, token


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def next_cursor(data, headers):
    links = data.get("_links")
    candidates = [links.get("next")] if isinstance(links, dict) else []
    for header in headers.get_all("Link", []):
        candidates.extend(re.findall(r'<([^<>]+)>\s*;\s*rel=(?:"next"|next)(?=\s*[,;]|\s*$)', header, re.I))
    # Reuse only the cursor. The next call reconstructs the path under the configured site.
    for link in candidates:
        if isinstance(link, str):
            try:
                values = parse_qs(urlsplit(link).query).get("cursor", [])
            except ValueError:
                continue
            if len(values) == 1:
                return values[0]
    return None


class Client:
    def __init__(self):
        self.opener = build_opener(NoRedirect())
        self.base, self.authorization, self.token = credentials()

    def _redact(self, text):
        return text.replace(self.authorization, "[redacted]").replace(self.token, "[redacted]")

    def _http_error(self, exc):
        status = exc.code
        message = f"Confluence returned HTTP {status}"
        if 300 <= status < 400:
            return ConfluenceError(message + " (redirect refused)", status=status)
        try:
            data = json.loads(exc.read(16_384))
        except (ValueError, OSError, http.client.HTTPException):
            data = None
        details = []
        if isinstance(data, dict):
            details.append(data.get("message"))
            errors = data.get("errors")
            if isinstance(errors, list):
                details.extend(error.get("title") if isinstance(error, dict) else error for error in errors)
        details = [self._redact(detail)[:300] for detail in details if isinstance(detail, str) and detail]
        if details:
            message += ". " + " | ".join(dict.fromkeys(details[:3]))
        return ConfluenceError(message, status=status, retry_after=exc.headers.get("Retry-After"))

    def request(self, method, path, *, query=None, payload=NO_BODY, paginated=False):
        if not REST_PATH.fullmatch(path) or any(part in (".", "..") for part in path.split("/")):
            raise InputError("Use a Confluence REST path with unencoded segments and pass query arguments separately")
        url = self.base + path
        if query:
            url += "?" + urlencode(query, doseq=True)
        headers = {"Accept": "application/json", "Authorization": f"Basic {self.authorization}"}
        body = None
        if payload is not NO_BODY:
            try:
                body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            except (ValueError, UnicodeError):
                raise InputError("Payload must be valid UTF-8 JSON with finite numbers") from None
            headers["Content-Type"] = "application/json"
        request = Request(url, data=body, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=30) as response:
                if response.status == 204 and not paginated:
                    return {"ok": True}
                try:
                    data = json.load(response)
                except ValueError:
                    raise ConfluenceError("Confluence did not return JSON") from None
                if not paginated:
                    return data
                if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                    raise ConfluenceError("Confluence response has no results list")
                return {"items": data["results"], "nextCursor": next_cursor(data, response.headers)}
        except HTTPError as exc:
            with exc:
                raise self._http_error(exc) from None
        except (URLError, OSError, http.client.HTTPException) as exc:
            raise ConfluenceError(self._redact(f"Confluence request failed ({exc})")) from None
