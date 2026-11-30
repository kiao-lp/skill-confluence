#!/usr/bin/env python3
"""Find, read and edit Confluence Cloud content from a KIAO turn."""

import argparse
import html
import json
import re
import sys
from pathlib import Path

from confluence_client import Client, ConfluenceError, InputError, NO_BODY, V1, V2

EDITABLE_FORMATS = ("storage", "atlas_doc_format")
CONTENT_PATHS = {"page": "pages", "blog": "blogposts"}
COMMENT_TARGETS = {"page": "pageId", "blog": "blogPostId", "parent": "parentCommentId"}


def identifier(value):
    if not re.fullmatch(r"[1-9][0-9]*", value):
        raise argparse.ArgumentTypeError("expected a positive numeric ID")
    return value


def attachment_id(value):
    if not re.fullmatch(r"(?:att)?[1-9][0-9]*", value):
        raise argparse.ArgumentTypeError("expected a numeric attachment ID, optionally prefixed by att")
    return value


def positive_int(value):
    try:
        number = int(value)
    except ValueError:
        number = 0
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def query_argument(value):
    key, separator, data = value.partition("=")
    if not key or not separator:
        raise argparse.ArgumentTypeError("expected KEY=VALUE")
    return key, data


def read_text(path):
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeError:
        raise InputError(f"Expected a UTF-8 file at {path}") from None
    except OSError as exc:
        raise InputError(f"Cannot read {path} ({exc.strerror})") from None


def parse_document(value, path):
    try:
        return json.loads(value)
    except ValueError:
        raise InputError(f"Invalid JSON in {path}") from None


def request_body(path, representation):
    value = read_text(path)
    if representation == "atlas_doc_format":
        document = parse_document(value, path)
        if (not isinstance(document, dict) or document.get("type") != "doc"
                or type(document.get("version")) is not int or document["version"] != 1
                or not isinstance(document.get("content"), list)):
            raise InputError("Expected an ADF document with type doc, version 1 and a content array")
    return {"representation": representation, "value": value}


def list_items(client, path, args, **filters):
    query = {key: value for key, value in filters.items() if value is not None}
    query["limit"] = args.limit
    if args.cursor is not None:
        query["cursor"] = args.cursor
    return client.request("GET", path, query=query, paginated=True)


def search(client, args):
    return list_items(client, f"{V1}/search", args, cql=args.cql)


def space_list(client, args):
    return list_items(client, f"{V2}/spaces", args, keys=args.key)


def space_get(client, args):
    return client.request("GET", f"{V2}/spaces/{args.id}", query={"description-format": "plain"})


def content_list(client, args):
    return list_items(
        client, f"{V2}/{CONTENT_PATHS[args.resource]}", args,
        **{"space-id": args.space, "title": args.title},
    )


def content_get(client, args):
    path = f"{V2}/{CONTENT_PATHS[args.resource]}/{args.id}"
    return client.request("GET", path, query={"body-format": args.body_format})


def content_create(client, args):
    payload = {
        "spaceId": args.space,
        "title": args.title,
        "status": "draft" if args.draft else "current",
        "body": request_body(args.body_file, args.format),
    }
    if args.resource == "page" and args.parent is not None:
        payload["parentId"] = args.parent
    return client.request("POST", f"{V2}/{CONTENT_PATHS[args.resource]}", payload=payload)


def check_version(current, expected):
    version = current.get("version") if isinstance(current, dict) else None
    number = version.get("number") if isinstance(version, dict) else None
    if type(number) is not int or number < 1:
        raise ConfluenceError("Confluence did not return the current version number")
    if number != expected:
        raise ConfluenceError(
            f"Content has version {number}. Read it and reconcile the edit based on version {expected}",
            status=409,
        )


def content_edit(client, args):
    if args.title is None and args.body_file is None:
        raise InputError("Provide --title, --body-file or both")
    path = f"{V2}/{CONTENT_PATHS[args.resource]}/{args.id}"
    query = {"status": "current"}
    if args.body_file is None:
        query["body-format"] = args.format
    current = client.request("GET", path, query=query)
    check_version(current, args.version)
    if current.get("status") != "current":
        raise ConfluenceError("The edit requires published content")

    title = args.title if args.title is not None else current.get("title")
    if not isinstance(title, str) or not title.strip():
        raise InputError("A nonempty title is required")
    if args.body_file is None:
        bodies = current.get("body")
        stored = bodies.get(args.format) if isinstance(bodies, dict) else None
        value = stored.get("value") if isinstance(stored, dict) else None
        if not isinstance(value, str):
            raise ConfluenceError(f"Confluence did not return the {args.format} body for the title edit")
        body = {"representation": args.format, "value": value}
    else:
        body = request_body(args.body_file, args.format)

    version = {"number": args.version + 1}
    if args.message is not None:
        version["message"] = args.message
    return client.request("PUT", path, payload={
        "id": args.id, "status": "current", "title": title, "body": body, "version": version,
    })


def page_children(client, args):
    return list_items(client, f"{V2}/pages/{args.id}/direct-children", args)


def target(args, kinds):
    for kind in kinds:
        value = getattr(args, kind)
        if value is not None:
            return kind, value
    raise InputError("Specify a content target")


def comment_list(client, args):
    kind, item_id = target(args, COMMENT_TARGETS)
    comments = f"{args.kind}-comments"
    if kind == "parent":
        path = f"{V2}/{comments}/{item_id}/children"
    else:
        path = f"{V2}/{CONTENT_PATHS[kind]}/{item_id}/{comments}"
    return list_items(client, path, args, **{"body-format": args.body_format})


def comment_get(client, args):
    path = f"{V2}/{args.kind}-comments/{args.id}"
    return client.request("GET", path, query={"body-format": args.body_format})


def comment_body(args):
    if args.body_file is not None:
        return request_body(args.body_file, args.format)
    if args.format != "storage":
        raise InputError("--text uses storage format. Supply an ADF file with --body-file")
    if not args.text.strip():
        raise InputError("Comment text must be nonempty")
    value = "<br />".join(html.escape(line) for line in args.text.split("\n"))
    return {"representation": "storage", "value": f"<p>{value}</p>"}


def comment_create(client, args):
    kind, item_id = target(args, COMMENT_TARGETS)
    payload = {COMMENT_TARGETS[kind]: item_id, "body": comment_body(args)}
    return client.request("POST", f"{V2}/footer-comments", payload=payload)


def comment_edit(client, args):
    body = comment_body(args)
    path = f"{V2}/{args.kind}-comments/{args.id}"
    check_version(client.request("GET", path), args.version)
    return client.request("PUT", path, payload={"body": body, "version": {"number": args.version + 1}})


def content_details(client, args):
    kind, item_id = target(args, CONTENT_PATHS)
    collections = {"attachment": "attachments", "label": "labels"}
    return list_items(client, f"{V2}/{CONTENT_PATHS[kind]}/{item_id}/{collections[args.resource]}", args)


def label_add(client, args):
    labels = [{"prefix": "global", "name": name} for name in args.names]
    return client.request("POST", f"{V1}/content/{args.id}/label", payload=labels)


def label_remove(client, args):
    return client.request("DELETE", f"{V1}/content/{args.id}/label", query={"name": args.name})


def attachment_get(client, args):
    return client.request("GET", f"{V2}/attachments/{args.id}")


def api(client, args):
    payload = NO_BODY
    if args.json_file is not None:
        payload = parse_document(read_text(args.json_file), args.json_file)
    return client.request(args.method, args.path, query=args.query, payload=payload)


def command(group, name, handler, help_text):
    parser = group.add_parser(name, help=help_text, description=help_text)
    parser.set_defaults(handler=handler)
    return parser


def resource(group, name, help_text):
    return group.add_parser(name, help=help_text).add_subparsers(dest="action", required=True)


def paging(parser):
    parser.add_argument("--limit", type=positive_int, default=25)
    parser.add_argument("--cursor", help="nextCursor from the preceding response")


def target_options(parser, kinds):
    group = parser.add_mutually_exclusive_group(required=True)
    for kind in kinds:
        group.add_argument(f"--{kind}", type=identifier, metavar="ID")


def read_body_option(parser, *, listed=False):
    formats = EDITABLE_FORMATS if listed else (*EDITABLE_FORMATS, "view")
    parser.add_argument("--body-format", choices=formats, default=None if listed else "storage")


def write_body_options(parser, *, required, plain_text=False):
    group = parser.add_mutually_exclusive_group(required=required) if plain_text else parser
    if plain_text:
        group.add_argument("--text", help="Plain comment text")
    group.add_argument("--body-file", type=Path, required=required and not plain_text, help="Complete UTF-8 body")
    parser.add_argument("--format", choices=EDITABLE_FORMATS, default="storage")


def expected_version(parser):
    parser.add_argument("--version", required=True, type=positive_int, help="Current version.number you reviewed")


def content_commands(root, name, display_name):
    actions = resource(root, name, f"Read, create and edit {display_name}")
    listing = command(actions, "list", content_list, f"List {display_name}")
    listing.add_argument("--space", type=identifier, metavar="ID")
    listing.add_argument("--title", help="Filter by exact title")
    paging(listing)
    get = command(actions, "get", content_get, "Read an item and its body")
    get.add_argument("id", type=identifier)
    read_body_option(get)
    create = command(actions, "create", content_create, "Create an item")
    create.add_argument("space", type=identifier, metavar="SPACE_ID")
    create.add_argument("title")
    create.add_argument("--draft", action="store_true")
    if name == "page":
        create.add_argument("--parent", type=identifier, metavar="ID")
        children = command(actions, "children", page_children, "List direct children in the content tree")
        children.add_argument("id", type=identifier)
        paging(children)
    write_body_options(create, required=True)
    edit = command(actions, "edit", content_edit, "Edit the title or body of a published item")
    edit.add_argument("id", type=identifier)
    edit.add_argument("--title")
    edit.add_argument("--message", help="Version message")
    expected_version(edit)
    write_body_options(edit, required=False)


def comment_commands(root):
    actions = resource(root, "comment", "Read, create and edit comments")
    listing = command(actions, "list", comment_list, "List comments on a page, post or parent comment")
    target_options(listing, COMMENT_TARGETS)
    read_body_option(listing, listed=True)
    paging(listing)
    get = command(actions, "get", comment_get, "Read a comment by ID")
    get.add_argument("id", type=identifier)
    read_body_option(get)
    create = command(actions, "create", comment_create, "Create a footer comment or reply")
    target_options(create, COMMENT_TARGETS)
    write_body_options(create, required=True, plain_text=True)
    edit = command(actions, "edit", comment_edit, "Edit a comment body")
    edit.add_argument("id", type=identifier)
    expected_version(edit)
    write_body_options(edit, required=True, plain_text=True)
    for parser in (listing, get, edit):
        parser.add_argument("--kind", choices=("footer", "inline"), default="footer")


def parser():
    cli = argparse.ArgumentParser(description="Confluence Cloud commands for the KIAO worker")
    root = cli.add_subparsers(dest="resource", required=True)
    find = command(root, "search", search, "Find content with CQL")
    find.add_argument("cql")
    paging(find)

    spaces = resource(root, "space", "Find and inspect spaces")
    listing = command(spaces, "list", space_list, "List spaces")
    listing.add_argument("--key", action="append")
    paging(listing)
    command(spaces, "get", space_get, "Read a space by ID").add_argument("id", type=identifier)
    content_commands(root, "page", "pages")
    content_commands(root, "blog", "blog posts")
    comment_commands(root)

    labels = resource(root, "label", "List and change labels")
    attachments = resource(root, "attachment", "Inspect attachment metadata")
    for actions in (labels, attachments):
        listing = command(actions, "list", content_details, "List items on a page or blog post")
        target_options(listing, CONTENT_PATHS)
        paging(listing)
    add = command(labels, "add", label_add, "Add global labels to a page or blog post")
    add.add_argument("id", type=identifier)
    add.add_argument("names", nargs="+")
    remove = command(labels, "remove", label_remove, "Remove a label from a page or blog post")
    remove.add_argument("id", type=identifier)
    remove.add_argument("name")
    command(attachments, "get", attachment_get, "Read attachment metadata by ID").add_argument("id", type=attachment_id)

    raw = command(root, "api", api, "Call a Confluence Cloud JSON REST endpoint")
    raw.add_argument("method", type=str.upper, choices=("GET", "POST", "PUT", "PATCH", "DELETE"))
    raw.add_argument("path", help="/wiki/api/v2/... or /wiki/rest/api/...")
    raw.add_argument("--query", action="append", type=query_argument, metavar="KEY=VALUE")
    raw.add_argument("--json-file", type=Path)
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = args.handler(Client(), args)
    except (InputError, ConfluenceError) as exc:
        error = {"error": str(exc)}
        if isinstance(exc, ConfluenceError):
            if exc.status is not None:
                error["status"] = exc.status
            if exc.retry_after is not None:
                error["retryAfter"] = exc.retry_after
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
