---
document:
  status: APPROVED
  role: PRIMARY_SOURCE
---

# Confluence Cloud operations

## Find content

Use **CQL** with `search`. Scope it by space and content type when known. Search
returns excerpts and links. Read the current item by ID before changing it. Use
`space list --key ENG` to find the numeric space ID for `page list --space ID` or
`blog list --space ID`. `page children ID` lists direct child pages and other
items in the content tree. [CQL](https://developer.atlassian.com/cloud/confluence/advanced-searching-using-cql/)
· [Content tree](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-children/)

When reporting a link, use the returned web link or resolve it against the site URL.
A `_links.webui` path starting with `/spaces/` belongs under the site's `/wiki` prefix.

## Read and write bodies

Use **`view`** for rendered HTML, **`storage`** for editable XHTML and
**`atlas_doc_format`** for Atlassian Document Format (ADF). Get commands default to
`storage`. For an edit, save the string at `body.storage.value` or
`body.atlas_doc_format.value` to a UTF-8 file without the surrounding JSON quotes.
Change that body in place. In storage format, preserve Confluence elements such as
`ac:structured-macro` and `ri:attachment`. Pass `--format atlas_doc_format` when
the file contains an ADF document.
[Page REST API](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-page/)
· [ADF structure](https://developer.atlassian.com/cloud/jira/platform/apis/document/structure/)

```bash
python3 "$C" page create 10001 'Deployment guide' --parent 12345 --body-file guide.xhtml
python3 "$C" page edit 12345 --version 7 --title 'Deployment guide'
python3 "$C" blog list --space 10001
python3 "$C" blog edit 12346 --version 3 --body-file update.adf.json --format atlas_doc_format
```

The create commands publish content by default. Use `--draft` when a draft is requested.
Page and blog edit commands update published content. A title-only edit preserves
the editable body. Confluence may merge an update to a published page into a shared
draft and can overwrite diverged draft content. Coordinate when you know there is
pending work in a draft. [Pages](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-page/)
· [Blog posts](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-blog-post/)

## Comments, labels and attachments

```bash
python3 "$C" comment list --page 12345 --kind inline --body-format storage
python3 "$C" comment get 30001 --kind inline
python3 "$C" comment edit 30001 --kind inline --version 2 --body-file comment.xhtml
python3 "$C" comment create --parent 30002 --text 'Thanks for checking.'
python3 "$C" label list --page 12345
python3 "$C" label add 12345 deployment release-notes
python3 "$C" label remove 12345 release-notes
python3 "$C" attachment list --blog 12346
python3 "$C" attachment get att40001
```

Comments default to footer comments. List by `--page`, `--blog` or `--parent`
to find replies. `comment create` creates a footer comment or a reply to one.
Use `--text` for plain text and `--body-file` for rich text. For a new inline
comment, use the documented inline endpoint with an anchor from the current page.
Label changes target page or blog post content IDs. Attachment commands return
metadata and links. [Comments](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-comment/)
· [Labels](https://developer.atlassian.com/cloud/confluence/rest/v1/api-group-content-labels/)
· [Attachments](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-attachment/)

## Other REST resources

Use `api` with an official Confluence Cloud JSON endpoint for tasks, folders,
content properties and other operations supported by Atlassian. Supply the
API path and pass each query argument separately. For a write, use the
endpoint's documented JSON and concurrency rules.

```bash
python3 "$C" api GET /wiki/api/v2/folders/12347
python3 "$C" api GET /wiki/api/v2/pages/12345/versions --query limit=5
python3 "$C" api PUT /wiki/api/v2/tasks/50001 --json-file task-update.json
```

Read the response before reporting an outcome. Include the affected item link
and the result of any requested update.
[REST API v2](https://developer.atlassian.com/cloud/confluence/rest/v2/intro/)
· [REST API v1](https://developer.atlassian.com/cloud/confluence/rest/v1/intro/)
