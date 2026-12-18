#!/usr/bin/env bash
# Configure the Amplify Hosting app "blanket-run" (created once in the Amplify console via the GitHub App):
# set the prod stack's API + Cognito values as env vars, make sure branch main auto-builds, start a release.
# usage: scripts/amplify_setup.sh
set -euo pipefail
REGION=ap-south-1
out() { aws cloudformation describe-stacks --region $REGION --stack-name blanket-run \
          --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
APP_ID=$(aws amplify list-apps --region $REGION --query "apps[?name=='blanket-run'].appId | [0]" --output text)
[[ "$APP_ID" == "None" || -z "$APP_ID" ]] && { echo "No Amplify app named blanket-run yet: create it in the console first." >&2; exit 1; }

MAP_KEY=$(aws location describe-key --region $REGION --key-name "$(out MapKeyName)" --query Key --output text)
ENV="AMPLIFY_MONOREPO_APP_ROOT=frontend,VITE_API_URL=$(out ApiUrl),VITE_AWS_REGION=$REGION,VITE_USER_POOL_ID=$(out UserPoolId),VITE_USER_POOL_CLIENT_ID=$(out UserPoolClientId),VITE_WS_URL=$(out WebSocketUrl),VITE_LOCATION_KEY=$MAP_KEY"
aws amplify update-app --region $REGION --app-id "$APP_ID" --environment-variables "$ENV" >/dev/null
aws amplify update-branch --region $REGION --app-id "$APP_ID" --branch-name main --enable-auto-build --stage PRODUCTION >/dev/null
aws amplify tag-resource --region $REGION --resource-arn "$(aws amplify get-app --region $REGION --app-id "$APP_ID" --query app.appArn --output text)" \
  --tags project=blanket-run,stage=prod
echo "env vars set on $APP_ID"
aws amplify start-job --region $REGION --app-id "$APP_ID" --branch-name main --job-type RELEASE \
  --query 'jobSummary.jobId' --output text | sed 's/^/started build job /'
echo "URL: https://main.$(aws amplify get-app --region $REGION --app-id "$APP_ID" --query app.defaultDomain --output text)"
