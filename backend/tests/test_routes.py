"""Road distance/ETA from Amazon Location (faked here) with the straight-line fallback."""

import pytest

import routes
from conftest import COORD


class FakeRoutes:
    """Stands in for the geo-routes client: every trip is 2x the straight line, 3 min per km."""

    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def calculate_route_matrix(self, Origins, Destinations, **kwargs):
        self.calls += 1
        if self.fail:
            raise RuntimeError("Location unavailable")
        assert kwargs["TravelMode"] == "Car" and kwargs["RoutingBoundary"] == {"Unbounded": True}
        import geo
        rows = []
        for o in Origins:
            row = []
            for d in Destinations:
                km = geo.distance_km({"lng": o["Position"][0], "lat": o["Position"][1]},
                                     {"lng": d["Position"][0], "lat": d["Position"][1]})
                row.append({"Distance": int(km * 2000), "Duration": int(km * 2 * 180)})
            rows.append(row)
        return {"RouteMatrix": rows}


@pytest.fixture
def fake(monkeypatch):
    def install(fail=False):
        client = FakeRoutes(fail)
        monkeypatch.setattr(routes, "ENABLED", True)
        monkeypatch.setattr(routes, "client", lambda: client)
        routes.reset_cache()
        return client
    yield install
    routes.reset_cache()


def test_board_carries_road_matrix_for_every_hub_and_shelter_to_each_shelter(api, fake):
    client = fake()
    board = api.board()
    assert set(board["routes"]) == {f"{o}>{d}" for o in ("H-1", "H-2", "H-3", "S-1", "S-2", "S-3")
                                    for d in ("S-1", "S-2", "S-3") if o != d}
    trip = board["routes"]["H-3>S-1"]
    assert trip["km"] > 0 and trip["min"] >= 1
    api.board()
    assert client.calls == 1  # cached: polls and pushes don't call Location again


def test_409_alternatives_use_road_distance_and_eta(api, fake):
    fake()
    assert api.claim("H-1", "S-2", 20)[0] == 200
    status, body = api.claim("H-1", "S-2", 5)
    assert status == 409 and body["error"] == "HUB_STOCK_EXHAUSTED"
    first = body["alternate_hubs"][0]
    assert first["distance_source"] == "road" and first["eta_min"] >= 1
    assert first["distance_km"] == api.board()["routes"][f"{first['hub_id']}>S-2"]["km"]


def test_reroute_recommendations_use_road_distance(api, fake):
    fake()
    assert api.claim("H-1", "S-2", 10)[0] == 200
    status, body = api.call("PATCH /shelters/{shelter_id}", COORD, {"needed_qty": 4}, shelter_id="S-2")
    assert status == 200 and body["reroute_required"]
    recs = body["recommended_shelters"]
    assert recs and all(r["distance_source"] == "road" and r["eta_min"] >= 1 for r in recs)


def test_routing_failure_falls_back_to_straight_line_and_retries_later(api, fake, monkeypatch):
    client = fake(fail=True)
    board = api.board()
    assert board["routes"] == {}
    assert api.claim("H-1", "S-2", 20)[0] == 200
    status, body = api.claim("H-1", "S-2", 5)
    assert status == 409
    alt = body["alternate_hubs"][0]
    assert alt["distance_source"] == "straight" and alt["eta_min"] is None and alt["distance_km"] > 0
    calls = client.calls
    api.board()
    assert client.calls == calls  # failure is cached briefly, not retried on every request
    monkeypatch.setattr(routes, "RETRY_AFTER_FAILURE_SECONDS", -1)
    api.board()
    assert client.calls == calls + 1


def test_routing_off_by_default_in_tests(api):
    assert routes.ENABLED is False
    assert api.board()["routes"] == {}
