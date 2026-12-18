"""CloudWatch Embedded Metric Format (EMF): one JSON log line that CloudWatch turns into custom metrics.

No SDK call, no extra latency: Lambda ships stdout to CloudWatch Logs, and CloudWatch extracts the
metrics named in the "_aws" block. Namespace is per stage (BlanketRun/dev, BlanketRun/prod) so the
two stacks never mix on the dashboard.
"""

import json
import os
import time

NAMESPACE = os.environ.get("METRICS_NAMESPACE", "BlanketRun/local")

_warm = set()  # functions that already served a request in this execution environment


def emit(metrics, dimensions=(), **props):
    """metrics: {name: (value, unit)}. dimensions: names in props used as one dimension set."""
    line = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [{
                "Namespace": NAMESPACE,
                "Dimensions": [list(dimensions)],
                "Metrics": [{"Name": name, "Unit": unit} for name, (_, unit) in metrics.items()],
            }],
        },
        **props,
        **{name: value for name, (value, _) in metrics.items()},
    }
    print(json.dumps(line))
    return line


def cold_start(function):
    """True (and a ColdStarts metric) only on the first request this execution environment serves."""
    if function in _warm:
        return False
    _warm.add(function)
    emit({"ColdStarts": (1, "Count")}, ["Function"], Function=function)
    return True


def outcome(status):
    return str(status) if status in (200, 409) else "error"


def claim(status, latency_ms, retries, cold):
    """One line per POST /claims: drives claims/min, 200 vs 409 and p95 latency on the dashboard."""
    return emit({"Claims": (1, "Count"), "ClaimLatency": (round(latency_ms, 1), "Milliseconds")},
                ["Outcome"], Outcome=outcome(status), status=status, retries=retries, cold_start=cold)


def transaction(op, conflicts, retries):
    """Emitted only when a TransactWriteItems needed retries: conflicts absorbed, per operation."""
    return emit({"TransactionConflicts": (conflicts, "Count"), "TransactionRetries": (retries, "Count")},
                ["Operation"], Operation=op)
