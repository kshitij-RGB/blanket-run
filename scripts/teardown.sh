#!/usr/bin/env bash
# Delete Blanket Run stacks (tables, user pool, API, functions, schedules, log groups).
# usage: scripts/teardown.sh dev|prod|all
set -euo pipefail
case "${1:-}" in
  dev)  stacks=(blanket-run-dev) ;;
  prod) stacks=(blanket-run) ;;
  all)  stacks=(blanket-run-dev blanket-run) ;;
  *)    echo "usage: $0 dev|prod|all" >&2; exit 1 ;;
esac
for s in "${stacks[@]}"; do
  read -rp "Delete stack $s in ap-south-1 (all data is lost)? [y/N] " ok
  [[ "$ok" == y ]] && sam delete --stack-name "$s" --region ap-south-1 --no-prompts
done
rm -f "$(dirname "$0")/.demo-users.json"
