"""Dispatch copilot: deterministic candidate moves, ranked and explained by Amazon Bedrock (Nova).

The backend decides WHAT is possible from the live board: only moves that the transactional routes
would accept right now, with quantities from current stock/need and road ETAs from Amazon Location.
The model only picks up to 3 candidate ids and writes one sentence each. Its output is validated:
unknown or duplicate ids are dropped, and a reason that mentions a number not in that candidate's
facts is dropped. Every number shown to the coordinator comes from our data, never the model.
"""

import json
import os
import re
from functools import cache

import boto3
from botocore.config import Config

import routes

ENABLED = os.environ.get("COPILOT_ENABLED", "false").lower() == "true"
MODEL_ID = os.environ.get("COPILOT_MODEL_ID", "apac.amazon.nova-lite-v1:0")
URGENT = ("CRITICAL", "HIGH")
RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2}
MAX_SUGGESTIONS = 3
MAX_CANDIDATES = 8
NO_SUGGESTION = "No suggestion right now"

SYSTEM = (
    "You are a dispatch assistant for a winter relief board. You receive candidate moves that are all "
    "already valid. Choose up to 3 that best get blankets to the most urgent shelters soonest "
    "(CRITICAL before HIGH, then bigger open need, then shorter drive). For each, write ONE short "
    "sentence (max 25 words) explaining why, using only facts given for that candidate. Do not invent "
    "numbers, places or moves. Reply with JSON only, no prose: "
    '{"suggestions": [{"candidate": "C1", "reason": "..."}]}'
)


@cache
def client():
    return boto3.client("bedrock-runtime", config=Config(connect_timeout=2, read_timeout=8, retries={"max_attempts": 1}))


def ask_model(system, prompt):
    resp = client().converse(
        modelId=MODEL_ID,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": 400, "temperature": 0},
    )
    return resp["output"]["message"]["content"][0]["text"]


# ---------- candidates (deterministic) ----------

def candidates(hubs, shelters, claims, trips):
    hubs_by_id = {h["hub_id"]: h for h in hubs}
    shelters_by_id = {s["shelter_id"]: s for s in shelters}
    urgent = sorted((s for s in shelters if s["urgency"] in URGENT and s["open_need"] > 0),
                    key=lambda s: (RANK[s["urgency"]], -s["open_need"]))
    out = []

    # Reroute: an active claim heading to a less urgent shelter, to an urgent shelter that can take it all.
    for c in claims:
        if c["status"] not in ("CLAIMED", "IN_TRANSIT"):
            continue
        current = shelters_by_id.get(c["shelter_id"])
        hub = hubs_by_id.get(c["hub_id"])
        if not current or not hub:
            continue
        for s in urgent:
            if RANK[s["urgency"]] < RANK.get(current["urgency"], 9) and s["open_need"] >= c["quantity"]:
                t = routes.trip(hub, s, trips)
                out.append({"action": "reroute", "claim_id": c["claim_id"], "hub_id": hub["hub_id"],
                            "from_shelter_id": current["shelter_id"], "from_urgency": current["urgency"],
                            "shelter_id": s["shelter_id"], "shelter_name": s["name"], "urgency": s["urgency"],
                            "open_need": s["open_need"], "quantity": c["quantity"], "volunteer": c.get("volunteer_name"),
                            **t})
                break

    # Dispatch: stock from the two quickest hubs to each urgent shelter.
    for s in urgent:
        options = [(routes.trip(h, s, trips), h) for h in hubs if h["available_qty"] > 0]
        options.sort(key=lambda o: (o[0]["eta_min"] if o[0]["eta_min"] is not None else 1e9, o[0]["distance_km"]))
        for t, h in options[:2]:
            out.append({"action": "dispatch", "hub_id": h["hub_id"], "hub_name": h["name"],
                        "available_qty": h["available_qty"], "shelter_id": s["shelter_id"], "shelter_name": s["name"],
                        "urgency": s["urgency"], "open_need": s["open_need"],
                        "quantity": min(h["available_qty"], s["open_need"]), **t})

    for i, c in enumerate(out[:MAX_CANDIDATES], 1):
        c["id"] = f"C{i}"
    return out[:MAX_CANDIDATES]


# ---------- validation ----------

NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _facts_numbers(c):
    nums = set()
    for v in c.values():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            nums.update({str(v), f"{v:g}"})
        elif isinstance(v, str):
            nums.update(NUMBER.findall(v))  # ids like S-1, H-3, C2
    return nums


def _parse(text):
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    items = data.get("suggestions") if isinstance(data, dict) else None
    return items if isinstance(items, list) else None


def still_valid(c, hubs, shelters, claims):
    """Re-check a candidate against the board: real ids, quantity within current stock and need."""
    hub = next((h for h in hubs if h["hub_id"] == c["hub_id"]), None)
    shelter = next((s for s in shelters if s["shelter_id"] == c["shelter_id"]), None)
    if not hub or not shelter or not isinstance(c.get("quantity"), int) or c["quantity"] < 1:
        return False
    if c["quantity"] > shelter["open_need"]:
        return False
    if c["action"] == "dispatch":
        return c["quantity"] <= hub["available_qty"]
    claim = next((k for k in claims if k["claim_id"] == c.get("claim_id")), None)
    return bool(claim) and claim["status"] in ("CLAIMED", "IN_TRANSIT") and claim["quantity"] == c["quantity"] \
        and claim["shelter_id"] == c["from_shelter_id"]


def validate(text, cands, hubs, shelters, claims):
    items = _parse(text)
    if items is None:
        return []
    by_id = {c["id"]: c for c in cands}
    picked, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            continue
        cid, reason = item.get("candidate"), item.get("reason")
        if cid not in by_id or cid in seen or not isinstance(reason, str):
            continue
        reason = " ".join(reason.split())
        c = by_id[cid]
        if not 0 < len(reason) <= 240 or not set(NUMBER.findall(reason)) <= _facts_numbers(c):
            continue  # empty, rambling, or mentions a number we didn't give it
        if not still_valid(c, hubs, shelters, claims):
            continue
        seen.add(cid)
        picked.append({**c, "reason": reason})
        if len(picked) == MAX_SUGGESTIONS:
            break
    return picked


# ---------- entry point ----------

def suggest(hubs, shelters, claims):
    trips = routes.matrix(hubs, shelters)
    cands = candidates(hubs, shelters, claims, trips)
    if not cands:
        return {"suggestions": [], "message": NO_SUGGESTION, "candidates": 0, "source": "none"}
    facts = [{k: v for k, v in c.items() if k not in ("claim_id", "distance_source")} for c in cands]
    prompt = "Candidate moves (JSON):\n" + json.dumps(facts, indent=1, default=str)
    try:
        text = ask_model(SYSTEM, prompt)
    except Exception as exc:  # throttled, no access, timeout: no suggestion rather than an error page
        print(json.dumps({"msg": "copilot model call failed", "error": str(exc)[:300]}))
        return {"suggestions": [], "message": NO_SUGGESTION, "candidates": len(cands), "source": "error"}
    picked = validate(text, cands, hubs, shelters, claims)
    if not picked:
        print(json.dumps({"msg": "copilot output rejected", "output": (text or "")[:500]}))
        return {"suggestions": [], "message": NO_SUGGESTION, "candidates": len(cands), "source": "rejected"}
    return {"suggestions": picked, "candidates": len(cands), "source": "bedrock", "model": MODEL_ID}
