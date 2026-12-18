"""Create (or reset) the demo Cognito users for a stage. Passwords go to scripts/.demo-users.json (gitignored).

usage: python scripts/seed_users.py dev|prod
"""

import json
import secrets
import string
import sys

import boto3

from stack import REGION, USERS_FILE, outputs

DEMO = [
    ("asha", "Asha Reddy", "coordinators"),
    ("ravi", "Ravi Kumar", "volunteers"),
    ("meena", "Meena Rao", "volunteers"),
    ("arjun", "Arjun Das", "volunteers"),
    ("farah", "Farah Khan", "volunteers"),
    ("vikram", "Vikram Singh", "volunteers"),
]


def password():
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(16))
        if any(c.islower() for c in pw) and any(c.isupper() for c in pw) and any(c.isdigit() for c in pw):
            return pw


def main(stage, rotate=False):
    pool = outputs(stage)["UserPoolId"]
    idp = boto3.client("cognito-idp", region_name=REGION)
    store = json.loads(USERS_FILE.read_text()) if USERS_FILE.exists() else {}
    known = store.get(stage, {})
    for username, name, group in DEMO:
        pw = (not rotate and known.get(username, {}).get("password")) or password()
        try:
            idp.admin_create_user(UserPoolId=pool, Username=username, MessageAction="SUPPRESS",
                                  UserAttributes=[{"Name": "name", "Value": name}])
        except idp.exceptions.UsernameExistsException:
            idp.admin_update_user_attributes(UserPoolId=pool, Username=username,
                                             UserAttributes=[{"Name": "name", "Value": name}])
        idp.admin_set_user_password(UserPoolId=pool, Username=username, Password=pw, Permanent=True)
        idp.admin_add_user_to_group(UserPoolId=pool, Username=username, GroupName=group)
        known[username] = {"password": pw, "name": name, "group": group}
        print(f"{username:8} {group:13} {name}")
    store[stage] = known
    USERS_FILE.write_text(json.dumps(store, indent=2))
    USERS_FILE.chmod(0o600)
    print(f"passwords saved to {USERS_FILE}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--rotate"]
    main(args[0] if args else "dev", rotate="--rotate" in sys.argv)
