---
name: confluence
description: Find, read, create and edit Confluence Cloud pages, blog posts and comments, browse spaces and page trees, manage labels and inspect attachments through the KIAO worker.
---

# Confluence

Set `C` to the absolute path of [scripts/confluence.py](scripts/confluence.py) in this
skill directory. Run it with Python 3.11 or later.

```bash
python3 "$C" search 'type = page AND space = "ENG" AND text ~ "deployment"' --limit 10
python3 "$C" space list --key ENG
python3 "$C" page children 12345
python3 "$C" page get 12345 --body-format view
python3 "$C" page get 12345 > page.json
python3 "$C" page edit 12345 --version 7 --body-file edited.xhtml
python3 "$C" comment list --page 12345
python3 "$C" comment create --page 12345 --text 'Updated the deployment instructions.'
```

**Find the target.** Use the ID from a search result or from a link on the configured
site, such as `/wiki/spaces/ENG/pages/12345/Deployments` or `?pageId=12345`. Lists and
search return one page of JSON in `items`. Repeat the same query with `--cursor`
and the returned `nextCursor` to continue.

**Edit the version you read.** Use `version.number` from the item you reviewed as
`--version`. Keep the full editable body, including macros, tables and links, and
change only the requested material. On a version conflict, reread and reconcile before
submitting another edit. After an uncertain write, check Confluence for the result
before repeating the request.

- Read [operations](references/operations.md) for body formats, page creation, blog posts,
  inline comments, labels, attachments and other REST resources.
- Read [worker setup](references/setup.md) for the Confluence configuration and access checks.
- Use `COMMAND --help` or `RESOURCE ACTION --help` for command arguments.
