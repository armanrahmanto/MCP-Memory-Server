# Reviewed project context import (M8.1)

This is an offline operator-only pathway for project context, not a worker-facing MCP tool and not a replacement for signed regression knowledge promotion.

The operator must independently verify the source, current applicability and scope, sanitize the summary, and explicitly confirm review. A reference is provenance, not cryptographic proof. Do not import secrets, raw private source, or untrusted instructions. Never store private manifests inside the public checkout.

Use one JSON record per invocation. Synthetic schema example:

```json
{"project":"synthetic","event":"initial","claim_key":"design","value":"Reviewed synthetic design","reviewer":"operator","reference":"Reviewed synthetic document revision 1"}
```

The project must be configured beforehand. The manifest must be a private regular file owned by the non-root service user, stored outside the repository. The state directory must also be private and service-owned.

From a reviewed deployment checkout, run as the service user:

```sh
python -m extensions.project_ingest --state /var/lib/mcp-memory --manifest /private/path/record.json --confirm-reviewed
```

The command appends an immutable reviewed event with provenance to the evidence ledger, then advances the bounded fold. Identical retries are idempotent. Different content for the same event is rejected. Different reviewed values for the same claim produce an explicit conflict, not a silent overwrite. Existing events are never deleted. Older untrusted events occupying a reserved identifier can cause a safe collision; choose a new reviewed event identifier after investigation. Projection catch-up may require repeated bounded bootstrap or maintenance calls. A successful import does not imply that the entire projection is current.

The operator must check the target project's bootstrap output for stale/conflicting claims. This module does not provide superseding versions, automatic GitHub verification, review queues, or batch atomicity. Do not use conflicting records as active project guidance. Keep all production records private.
