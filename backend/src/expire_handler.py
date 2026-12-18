"""ExpireClaimFunction: invoked by a one-time EventBridge Scheduler schedule at the end of a lease."""

import json

import relief


def handler(event, context):
    claim_id = event.get("claim_id")
    expired = bool(claim_id) and relief.expire_claim(claim_id)
    print(json.dumps({"msg": "claim expired" if expired else "claim already moved on", "claim_id": claim_id}))
    return {"claim_id": claim_id, "expired": expired}
