"""Write frontend/.env.local (gitignored) from a stack's outputs.

usage: python scripts/frontend_env.py dev|prod
"""

import sys
from pathlib import Path

from stack import outputs

stage = sys.argv[1] if len(sys.argv) > 1 else "dev"
out = outputs(stage)
env = Path(__file__).resolve().parents[1] / "frontend" / ".env.local"
env.write_text(
    f"VITE_API_URL={out['ApiUrl']}\n"
    f"VITE_AWS_REGION={out['Region']}\n"
    f"VITE_USER_POOL_ID={out['UserPoolId']}\n"
    f"VITE_USER_POOL_CLIENT_ID={out['UserPoolClientId']}\n"
    f"VITE_WS_URL={out.get('WebSocketUrl', '')}\n"
)
print(f"wrote {env} for {stage}")
