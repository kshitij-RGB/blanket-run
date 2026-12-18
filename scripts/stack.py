"""Shared helpers for scripts: stack outputs, demo users, Cognito sign-in."""

import json
from pathlib import Path

import boto3

REGION = "ap-south-1"
USERS_FILE = Path(__file__).with_name(".demo-users.json")  # gitignored: contains passwords
STACKS = {"dev": "blanket-run-dev", "prod": "blanket-run"}


def outputs(stage):
    cfn = boto3.client("cloudformation", region_name=REGION)
    stack = cfn.describe_stacks(StackName=STACKS[stage])["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}


def users(stage):
    return json.loads(USERS_FILE.read_text())[stage]


def id_token(out, username, password):
    idp = boto3.client("cognito-idp", region_name=REGION)
    resp = idp.initiate_auth(
        ClientId=out["UserPoolClientId"],
        AuthFlow="USER_PASSWORD_AUTH",
        AuthParameters={"USERNAME": username, "PASSWORD": password},
    )
    return resp["AuthenticationResult"]["IdToken"]
