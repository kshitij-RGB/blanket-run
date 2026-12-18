"""Write frontend/.env.local (gitignored) from a stack's outputs.

usage: python scripts/frontend_env.py dev|prod
"""

import sys

import boto3
from pathlib import Path

from stack import REGION, outputs

stage = sys.argv[1] if len(sys.argv) > 1 else "dev"
out = outputs(stage)
# The browser map key (GetTile only, referer-restricted). Not a secret, but kept out of git anyway.
map_key = ""
if out.get("MapKeyName"):
    map_key = boto3.client("location", region_name=REGION).describe_key(KeyName=out["MapKeyName"])["Key"]
env = Path(__file__).resolve().parents[1] / "frontend" / ".env.local"
env.write_text(
    f"VITE_API_URL={out['ApiUrl']}\n"
    f"VITE_AWS_REGION={out['Region']}\n"
    f"VITE_USER_POOL_ID={out['UserPoolId']}\n"
    f"VITE_USER_POOL_CLIENT_ID={out['UserPoolClientId']}\n"
    f"VITE_WS_URL={out.get('WebSocketUrl', '')}\n"
    f"VITE_LOCATION_KEY={map_key}\n"
)
print(f"wrote {env} for {stage}")
