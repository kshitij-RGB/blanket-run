"""Smoke-test every route on a deployed stack, then prove EventBridge Scheduler expires a lease on its own.

The expiry check reads the claim straight from DynamoDB and never calls GET /board, so the lazy
fallback cannot be what expired it. Takes ~2 minutes because of the 90 s lease.

usage: python scripts/smoke.py [dev|prod] [--skip-expiry]
"""

import argparse
import time
import uuid

import boto3

from race import call
from stack import REGION, id_token, outputs, users

failures = []


def check(label, cond, detail=""):
    print(f"{'ok  ' if cond else 'FAIL'} {label}{'' if cond else f'  -> {detail}'}")
    if not cond:
        failures.append(label)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", nargs="?", default="dev", choices=["dev", "prod"])
    ap.add_argument("--skip-expiry", action="store_true")
    args = ap.parse_args()

    out, accounts = outputs(args.stage), users(args.stage)
    base, group = out["ApiUrl"], out["ScheduleGroup"]
    coord = id_token(out, "asha", accounts["asha"]["password"])
    ravi = id_token(out, "ravi", accounts["ravi"]["password"])
    meena = id_token(out, "meena", accounts["meena"]["password"])
    scheduler = boto3.client("scheduler", region_name=REGION)
    claims_table = boto3.resource("dynamodb", region_name=REGION).Table(f"blanket-run-{args.stage}-claims")

    def schedule_exists(name):
        try:
            scheduler.get_schedule(Name=name, GroupName=group)
            return True
        except scheduler.exceptions.ResourceNotFoundException:
            return False

    def claim(token, hub, shelter, qty):
        return call(base, token, "POST", "/claims",
                    {"request_id": str(uuid.uuid4()), "hub_id": hub, "shelter_id": shelter, "quantity": qty})

    def status(token, claim_id, to):
        return call(base, token, "PATCH", f"/claims/{claim_id}/status", {"status": to})

    def board():
        b = call(base, coord, "GET", "/board")[1]
        return {x["hub_id"]: x for x in b["hubs"]}, {x["shelter_id"]: x for x in b["shelters"]}

    print(f"{base}  ({args.stage})\n-- auth")
    check("no token -> 401", call(base, "", "GET", "/board")[0] == 401)
    check("volunteer cannot seed -> 403", call(base, ravi, "POST", "/admin/seed")[0] == 403)
    check("coordinator seeds -> 200", call(base, coord, "POST", "/admin/seed")[0] == 200)

    print("-- claim, start, deliver")
    s, d = claim(ravi, "H-3", "S-1", 6)
    c = d.get("claim", {})
    check("claim -> 200 CLAIMED, name from token", s == 200 and c.get("volunteer_name") == "Ravi Kumar", d)
    check("expiry schedule created", c.get("scheduled") is True and schedule_exists(c.get("schedule_name", "-")))
    check("other volunteer cannot start it -> 403", status(meena, c["claim_id"], "IN_TRANSIT")[0] == 403)
    check("IN_TRANSIT -> 200", status(ravi, c["claim_id"], "IN_TRANSIT")[0] == 200)
    check("schedule deleted on IN_TRANSIT", not schedule_exists(c["schedule_name"]))
    check("DELIVERED -> 200", status(ravi, c["claim_id"], "DELIVERED")[0] == 200)
    hubs, shelters = board()
    check("H-3 25 -> 19, S-1 reserved 6 delivered 6 open 4",
          (hubs["H-3"]["available_qty"], shelters["S-1"]["reserved_qty"], shelters["S-1"]["delivered_qty"],
           shelters["S-1"]["open_need"]) == (19, 6, 6, 4), (hubs["H-3"], shelters["S-1"]))

    print("-- cancel, restock")
    s, d = claim(meena, "H-2", "S-3", 5)
    status(meena, d["claim"]["claim_id"], "CANCELLED")
    hubs, shelters = board()
    check("cancel restocks H-2 to 15, S-3 open 15", (hubs["H-2"]["available_qty"], shelters["S-3"]["open_need"]) == (15, 15))
    check("schedule deleted on CANCELLED", not schedule_exists(d["claim"]["schedule_name"]))
    s, d = call(base, coord, "POST", "/hubs/H-2/restock", {"quantity": 10})
    check("restock H-2 +10 -> 25", s == 200 and d["hub"]["available_qty"] == 25, d)

    print("-- 409 alternatives")
    s, d = claim(ravi, "H-1", "S-2", 21)
    check("too many from H-1 -> HUB_STOCK_EXHAUSTED + alternate_hubs",
          s == 409 and d.get("error") == "HUB_STOCK_EXHAUSTED" and d.get("alternate_hubs"), d)

    print("-- shrink need, reroute")
    s, d = claim(ravi, "H-1", "S-2", 10)
    rerouted = d["claim"]["claim_id"]
    s, d = call(base, coord, "PATCH", "/shelters/S-2", {"needed_qty": 4})
    check("shrink S-2 below reserved -> reroute_required + affected + recommended",
          s == 200 and d.get("reroute_required") and d["affected_claims"][0]["claim_id"] == rerouted
          and d["recommended_shelters"], d)
    target = d["recommended_shelters"][0]["shelter_id"]
    s, d = call(base, coord, "POST", f"/claims/{rerouted}/reroute", {"new_shelter_id": target})
    hubs, shelters = board()
    check(f"reroute to {target} -> S-2 open_need recomputed to 4",
          s == 200 and shelters["S-2"]["open_need"] == 4 and shelters["S-2"]["reserved_qty"] == 0, d)
    status(ravi, rerouted, "CANCELLED")

    if not args.skip_expiry:
        print("-- EventBridge Scheduler expiry (no GET /board while waiting)")
        s, d = claim(ravi, "H-1", "S-3", 3)
        c = d["claim"]
        check("schedule created", schedule_exists(c["schedule_name"]))
        deadline = c["expires_at"] + 120
        item = {}
        while time.time() < deadline:
            item = claims_table.get_item(Key={"claim_id": c["claim_id"]}, ConsistentRead=True)["Item"]
            if item["status"] != "CLAIMED":
                break
            time.sleep(5)
        late = item.get("updated_at", 0) - c["expires_at"]  # server clock on both sides
        check(f"claim EXPIRED by Scheduler ({late:.0f} s after lease end)", item.get("status") == "EXPIRED", item)
        check("one-time schedule removed after it fired", not schedule_exists(c["schedule_name"]))
        hubs, _ = board()
        check("H-1 stock back to 20", hubs["H-1"]["available_qty"] == 20, hubs["H-1"])

    print(f"\n{'PASS' if not failures else f'FAIL ({len(failures)})'}")
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
