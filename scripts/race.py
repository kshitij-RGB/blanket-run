"""Real-contention proof against the DEPLOYED API.

Re-seeds the board, signs in the demo volunteers, then releases N POST /claims at the same instant
(threads parked on a barrier, tokens fetched beforehand) for the same hub -> shelter.

usage: python scripts/race.py [dev|prod] [--n 5] [--quantity 10] [--hub H-1] [--shelter S-2]
"""

import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter

from stack import id_token, outputs, users


def call(base, token, method, path, body=None):
    req = urllib.request.Request(
        base + path, method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": token, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", nargs="?", default="dev", choices=["dev", "prod"])
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--quantity", type=int, default=10)
    ap.add_argument("--hub", default="H-1")
    ap.add_argument("--shelter", default="S-2")
    args = ap.parse_args()

    out = outputs(args.stage)
    base = out["ApiUrl"]
    accounts = users(args.stage)
    coord = next(u for u, a in accounts.items() if a["group"] == "coordinators")
    vols = [u for u, a in accounts.items() if a["group"] == "volunteers"]
    tokens = {u: id_token(out, u, accounts[u]["password"]) for u in [coord, *vols]}

    status, seeded = call(base, tokens[coord], "POST", "/admin/seed")
    assert status == 200, (status, seeded)
    stock = next(h["available_qty"] for h in seeded["hubs"] if h["hub_id"] == args.hub)
    need = next(s["open_need"] for s in seeded["shelters"] if s["shelter_id"] == args.shelter)
    expected_wins = min(args.n, stock // args.quantity, need // args.quantity)

    print(f"{base}  ({args.stage})")
    print(f"{args.n} parallel claims x {args.quantity} blankets, {args.hub} (stock {stock}) -> "
          f"{args.shelter} (open need {need})\n")

    barrier = threading.Barrier(args.n)
    results = [None] * args.n

    def fire(i):
        who = vols[i % len(vols)]
        body = {"request_id": str(uuid.uuid4()), "hub_id": args.hub, "shelter_id": args.shelter,
                "quantity": args.quantity}
        barrier.wait()
        t0 = time.perf_counter()
        status, data = call(base, tokens[who], "POST", "/claims", body)
        results[i] = (who, status, data, (time.perf_counter() - t0) * 1000)

    threads = [threading.Thread(target=fire, args=(i,)) for i in range(args.n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    print(f"{'#':>2}  {'volunteer':9} {'status':>6}  {'result':22} {'retries':>7} {'latency':>9}")
    for i, (who, status, data, ms) in enumerate(results):
        result = data.get("claim", {}).get("status") if status == 200 else (data.get("error") or str(data)[:22])
        print(f"{i + 1:>2}  {who:9} {status:>6}  {result:22} {data.get('retries', '-'):>7} {ms:7.0f} ms")

    _, board = call(base, tokens[coord], "GET", "/board")
    hub = next(h for h in board["hubs"] if h["hub_id"] == args.hub)
    shelter = next(s for s in board["shelters"] if s["shelter_id"] == args.shelter)
    codes = Counter(s for _, s, _, _ in results)
    retries = sum(d.get("retries", 0) for _, s, d, _ in results if s == 200)
    lat = sorted(ms for *_, ms in results)
    wins = codes[200]

    print(f"\nstatus codes: {dict(sorted(codes.items()))}   TransactionConflict retries: {retries}")
    print(f"latency ms: min {lat[0]:.0f}  p50 {lat[len(lat) // 2]:.0f}  max {lat[-1]:.0f}")
    print(f"{args.hub} available_qty: {stock} -> {hub['available_qty']}")
    print(f"{args.shelter} reserved_qty {shelter['reserved_qty']}, open_need {shelter['open_need']}")

    ok = (
        wins == expected_wins
        and codes[409] == args.n - wins
        and hub["available_qty"] == stock - wins * args.quantity
        and shelter["reserved_qty"] == wins * args.quantity
        and shelter["open_need"] == need - wins * args.quantity
    )
    if codes[503]:
        print("note: 503 'Service Unavailable' comes from API Gateway when Lambda is throttled "
              "(account concurrency limit), not from the claim logic")
    print(f"\n{'PASS' if ok else 'FAIL'}: expected {expected_wins} x 200 and {args.n - expected_wins} x 409, "
          "no oversell")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
