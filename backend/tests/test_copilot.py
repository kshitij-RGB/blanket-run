"""Dispatch copilot: deterministic candidates, strict validation of the model's output, fallbacks."""

import json
import uuid

import pytest

import copilot
from conftest import COORD, VOL


@pytest.fixture
def model(monkeypatch):
    """Enable the copilot with a fake Bedrock. `reply(prompt_candidates) -> text` decides the answer."""
    seen = {}

    def install(reply):
        def fake(system, prompt):
            cands = json.loads(prompt.split("\n", 1)[1])
            seen["candidates"] = cands
            return reply(cands)
        monkeypatch.setattr(copilot, "ENABLED", True)
        monkeypatch.setattr(copilot, "ask_model", fake)
        return seen
    return install


def answer(*items):
    return json.dumps({"suggestions": [{"candidate": c, "reason": r} for c, r in items]})


def suggest(api, who=COORD):
    return api.call("POST /copilot/suggest", who, {})


def first(cands, **match):
    return next(c for c in cands if all(c.get(k) == v for k, v in match.items()))


def test_off_by_default_is_404_and_board_says_so(api):
    assert suggest(api)[0] == 404
    assert api.board()["copilot"] is False


def test_coordinators_only(api, model):
    model(lambda c: answer())
    assert suggest(api, VOL)[0] == 403


def test_candidates_are_real_moves_with_quantities_from_the_board(api, model):
    seen = model(lambda c: answer(("C1", "S-1 is CRITICAL and needs 10.")))
    status, body = suggest(api)
    assert status == 200 and body["source"] == "bedrock"
    cands = seen["candidates"]
    # Seed: urgent = S-1 CRITICAL (need 10), S-2 HIGH (need 25); two quickest stocked hubs each.
    assert {(c["action"], c["shelter_id"]) for c in cands} == {("dispatch", "S-1"), ("dispatch", "S-2")}
    assert len(cands) == 4
    for c in cands:
        hub = next(h for h in api.board()["hubs"] if h["hub_id"] == c["hub_id"])
        assert c["quantity"] == min(hub["available_qty"], c["open_need"])
    assert "claim_id" not in json.dumps(cands)  # the model never sees claim ids


def test_reroute_candidate_for_claim_going_to_less_urgent_shelter(api, model):
    assert api.claim("H-1", "S-3", 10)[0] == 200  # MEDIUM shelter
    seen = model(lambda c: answer((first(c, action="reroute")["id"], "Move this run from MEDIUM S-3 to CRITICAL S-1.")))
    status, body = suggest(api)
    (s,) = body["suggestions"]
    assert s["action"] == "reroute" and s["from_shelter_id"] == "S-3" and s["shelter_id"] == "S-1"
    assert s["quantity"] == 10 and s["claim_id"]
    assert any(c["action"] == "reroute" for c in seen["candidates"])


def test_suggestions_carry_our_numbers_not_the_models(api, model):
    def reply(c):
        item = {"candidate": "C1", "reason": "Send them now.", "quantity": 999, "eta_min": 1}
        return json.dumps({"suggestions": [item]})
    seen = model(reply)
    (s,) = suggest(api)[1]["suggestions"]
    c1 = first(seen["candidates"], id="C1")
    assert s["quantity"] == c1["quantity"] != 999
    assert s["eta_min"] == c1["eta_min"]


def test_reason_with_invented_number_is_dropped(api, model):
    model(lambda c: answer(("C1", "Only 3 minutes away with 40 blankets."), ("C2", "Nearest hub with stock.")))
    body = suggest(api)[1]
    assert [s["id"] for s in body["suggestions"]] == ["C2"]


def test_reason_may_repeat_given_numbers_and_ids(api, model):
    def reply(c):
        c1 = first(c, id="C1")
        return answer(("C1", f"{c1['hub_id']} can cover all {c1['quantity']} for {c1['shelter_id']}."))
    model(reply)
    assert len(suggest(api)[1]["suggestions"]) == 1


def test_unknown_duplicate_and_extra_ids_are_dropped_and_capped_at_3(api, model):
    model(lambda c: answer(("C9", "Ghost hub."), ("C1", "Good."), ("C1", "Again."), ("C2", "Fine."),
                           ("C3", "Also fine."), ("C4", "One too many.")))
    body = suggest(api)[1]
    assert [s["id"] for s in body["suggestions"]] == ["C1", "C2", "C3"]


@pytest.mark.parametrize("text", ["", "I suggest sending blankets to S-1.", "{not json", '{"suggestions": "C1"}',
                                  answer(("C1", "")), answer(("C1", "x" * 300))])
def test_malformed_output_means_no_suggestion(api, model, text):
    model(lambda c: text)
    status, body = suggest(api)
    assert status == 200 and body["suggestions"] == [] and body["message"] == "No suggestion right now"
    assert body["source"] == "rejected"


def test_model_failure_means_no_suggestion_not_an_error(api, monkeypatch):
    monkeypatch.setattr(copilot, "ENABLED", True)

    def boom(system, prompt):
        raise RuntimeError("AccessDeniedException: account is being verified")
    monkeypatch.setattr(copilot, "ask_model", boom)
    status, body = suggest(api)
    assert status == 200 and body["suggestions"] == [] and body["source"] == "error"


def test_no_candidates_skips_the_model(api, model):
    calls = []
    model(lambda c: calls.append(1) or answer())
    api.call("PATCH /shelters/{shelter_id}", COORD, {"needed_qty": 0}, shelter_id="S-1")
    api.call("PATCH /shelters/{shelter_id}", COORD, {"needed_qty": 0}, shelter_id="S-2")
    body = suggest(api)[1]
    assert body["suggestions"] == [] and body["source"] == "none" and calls == []


def test_stale_candidate_is_rejected_by_board_recheck(api):
    board = api.board()
    cands = copilot.candidates(board["hubs"], board["shelters"], board["claims"], {})
    c1 = cands[0]
    hubs = [{**h, "available_qty": 0} if h["hub_id"] == c1["hub_id"] else h for h in board["hubs"]]
    assert not copilot.still_valid(c1, hubs, board["shelters"], board["claims"])
    shelters = [{**x, "open_need": 1} if x["shelter_id"] == c1["shelter_id"] else x for x in board["shelters"]]
    assert not copilot.still_valid(c1, board["hubs"], shelters, board["claims"])
    assert copilot.still_valid(c1, board["hubs"], board["shelters"], board["claims"])


def test_apply_dispatch_goes_through_the_claim_transaction(api, model):
    model(lambda c: answer(("C1", "Most urgent shelter.")))
    (s,) = suggest(api)[1]["suggestions"]
    status, body = api.call("POST /claims", COORD, {"request_id": str(uuid.uuid4()), "hub_id": s["hub_id"],
                                                    "shelter_id": s["shelter_id"], "quantity": s["quantity"]})
    assert status == 200
    # Applying the same suggestion again after the board changed is refused like any claim.
    status, body = api.call("POST /claims", COORD, {"request_id": str(uuid.uuid4()), "hub_id": s["hub_id"],
                                                    "shelter_id": s["shelter_id"], "quantity": s["quantity"]})
    assert status == 409


def test_apply_reroute_goes_through_the_reroute_transaction(api, model):
    assert api.claim("H-1", "S-3", 10)[0] == 200
    model(lambda c: answer((first(c, action="reroute")["id"], "Critical shelter first.")))
    (s,) = suggest(api)[1]["suggestions"]
    status, _ = api.call("POST /claims/{claim_id}/reroute", COORD, {"new_shelter_id": s["shelter_id"]},
                         claim_id=s["claim_id"])
    assert status == 200
    assert next(x for x in api.board()["shelters"] if x["shelter_id"] == "S-1")["open_need"] == 0
