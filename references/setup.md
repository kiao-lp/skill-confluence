---
document:
  status: APPROVED
  role: PRIMARY_SOURCE
---

# Confluence Cloud setup

The skill reads `atlassian.json` from `KIAO_WORKER_STATE_PATH`. If unset, it uses
`.kiao-config` under `KIAO_WORKER_DCMS_ROOT`, then the legacy `KIAO_WORKER_ROOT_PATH`
or the standalone default root `/tmp`. Outside a worker turn, set
`KIAO_WORKER_STATE_PATH` to the absolute state directory of the intended worker.

Add a `confluence` object and retain the other sections. Keep the file readable by the
worker account and store the actual token there.

```json
{
  "confluence": {
    "url": "https://example.atlassian.net/wiki",
    "email": "account@example.com",
    "token": "<Confluence API token>"
  }
}
```

Use the HTTPS site origin or its `/wiki` URL. For a token with scopes, add the
site's Cloud ID as `confluence.cloudId`. The client sends these requests to the
Atlassian Confluence gateway. Both the token scopes and account permissions apply.
[API tokens](https://support.atlassian.com/atlassian-account/docs/manage-api-tokens-for-your-atlassian-account/)
· [Cloud ID](https://support.atlassian.com/jira/kb/retrieve-my-atlassian-sites-cloud-id/)

Run `python3 "$C" space list --limit 1` to check access. On `401`, check the
account, token and site. On `403`, check the endpoint's scopes and the account's
permissions. A `404` can also mean the account cannot see the item. A rate-limit
response may include `retryAfter` in the error JSON.
[Confluence authentication](https://developer.atlassian.com/cloud/confluence/basic-auth-for-rest-apis/)
