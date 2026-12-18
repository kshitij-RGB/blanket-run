"""AWS X-Ray: record every AWS SDK call (DynamoDB, Scheduler, WebSocket management) as a subsegment.

Lambda active tracing already records each invocation (with cold-start Initialization). Patching
botocore adds the downstream calls, so a trace shows e.g. TransactWriteItems -> CreateSchedule.
The SDK comes from the XRaySdkLayer; unit tests run without it, so tracing is simply off there.
"""

import os

try:
    from aws_xray_sdk.core import patch, xray_recorder
except ImportError:  # local runs and unit tests: no layer
    patch = None

ENABLED = bool(patch) and bool(os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))

if ENABLED:
    # Calls made outside a traced context (worker threads) are skipped instead of logging errors.
    xray_recorder.configure(context_missing="IGNORE_ERROR")
    patch(["botocore"])
