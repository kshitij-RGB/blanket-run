"""EventBridge Scheduler: one-time `at()` schedule per claim lease, invoking ExpireClaimFunction."""

import json
import os
from datetime import UTC, datetime
from functools import cache

import boto3
from botocore.exceptions import ClientError


@cache
def client():
    return boto3.client("scheduler")


def _configured():
    return all(os.environ.get(k) for k in ("EXPIRE_FUNCTION_ARN", "SCHEDULER_ROLE_ARN", "SCHEDULE_GROUP"))


def schedule(claim_id, schedule_name, expires_at):
    """Best effort: if this fails the lease is still expired lazily by GET /board."""
    if not _configured():
        return False
    # +1 s so the schedule never fires before the lease is actually over.
    at = datetime.fromtimestamp(expires_at + 1, UTC).strftime("%Y-%m-%dT%H:%M:%S")
    try:
        client().create_schedule(
            Name=schedule_name,
            GroupName=os.environ["SCHEDULE_GROUP"],
            ScheduleExpression=f"at({at})",
            ScheduleExpressionTimezone="UTC",
            FlexibleTimeWindow={"Mode": "OFF"},
            ActionAfterCompletion="DELETE",
            Target={
                "Arn": os.environ["EXPIRE_FUNCTION_ARN"],
                "RoleArn": os.environ["SCHEDULER_ROLE_ARN"],
                "Input": json.dumps({"claim_id": claim_id}),
                "RetryPolicy": {"MaximumRetryAttempts": 3, "MaximumEventAgeInSeconds": 300},
            },
        )
        return True
    except ClientError as exc:
        print(json.dumps({"msg": "schedule create failed", "claim_id": claim_id, "error": str(exc)}))
        return False


def cancel(schedule_name):
    if not _configured() or not schedule_name:
        return
    try:
        client().delete_schedule(Name=schedule_name, GroupName=os.environ["SCHEDULE_GROUP"])
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ResourceNotFoundException":
            print(json.dumps({"msg": "schedule delete failed", "schedule": schedule_name, "error": str(exc)}))
