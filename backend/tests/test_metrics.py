"""Embedded Metric Format lines: what the CloudWatch dashboard is built from."""

import json

import metrics


def emf_lines(capsys):
    out = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    return [line for line in out if "_aws" in line]


def directive(line):
    (d,) = line["_aws"]["CloudWatchMetrics"]
    return d


def test_emit_is_valid_emf():
    line = metrics.emit({"Claims": (1, "Count")}, ["Outcome"], Outcome="200")
    d = directive(line)
    assert d["Namespace"] == metrics.NAMESPACE
    assert d["Dimensions"] == [["Outcome"]]
    assert d["Metrics"] == [{"Name": "Claims", "Unit": "Count"}]
    assert line["Claims"] == 1 and line["Outcome"] == "200"
    assert isinstance(line["_aws"]["Timestamp"], int)


def test_every_claim_emits_one_line_with_outcome_and_latency(api, capsys):
    capsys.readouterr()
    ok = api.claim("H-1", "S-1", 10)
    refused = api.claim("H-1", "S-1", 10)
    assert ok[0] == 200 and refused[0] == 409
    claims = [line for line in emf_lines(capsys) if "Claims" in line]
    assert [c["Outcome"] for c in claims] == ["200", "409"]
    for c in claims:
        assert directive(c)["Dimensions"] == [["Outcome"]]
        assert {m["Name"] for m in directive(c)["Metrics"]} == {"Claims", "ClaimLatency"}
        assert c["ClaimLatency"] >= 0 and c["retries"] == 0


def test_bad_claim_counts_as_error(api, capsys):
    capsys.readouterr()
    api.claim("H-1", "S-1", 0)
    (line,) = [line for line in emf_lines(capsys) if "Claims" in line]
    assert line["Outcome"] == "error" and line["status"] == 400


def test_cold_start_emitted_once_per_function(monkeypatch, capsys):
    monkeypatch.setattr(metrics, "_warm", set())
    capsys.readouterr()
    assert metrics.cold_start("api") is True
    assert metrics.cold_start("api") is False
    assert metrics.cold_start("broadcast") is True
    lines = emf_lines(capsys)
    assert [(line["Function"], line["ColdStarts"]) for line in lines] == [("api", 1), ("broadcast", 1)]


def test_transaction_metric_names_operation():
    line = metrics.transaction("claim", 2, 3)
    assert directive(line)["Dimensions"] == [["Operation"]]
    assert (line["Operation"], line["TransactionConflicts"], line["TransactionRetries"]) == ("claim", 2, 3)


def test_tracing_is_off_without_lambda():
    import tracing
    assert tracing.ENABLED is False
