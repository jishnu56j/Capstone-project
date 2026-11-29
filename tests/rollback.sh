#!/usr/bin/env bash
set -euo pipefail
work=$(mktemp -d)
trap 'rm -f "$work/kubectl" "$work/log"; rmdir "$work"' EXIT
export CALLS="$work/log"
export PATH="$work:$PATH"
cat > "$work/kubectl" <<'EOF'
#!/usr/bin/env bash
set -eu
if [[ "$1" == --request-timeout=* ]]; then shift; fi
shift 2
echo "$*" >> "$CALLS"
case "$*" in
  'get deployment reference --ignore-not-found -o name')
    if [[ "$SCENARIO" != first ]]; then echo deployment.apps/reference; fi ;;
  get*jsonpath*) echo 7 ;;
  'apply -f -') grep -q '@sha256:' ;;
  'rollout status deployment/reference --timeout=36s')
    [[ "$SCENARIO" == healthy ]] ;;
esac
EOF
chmod +x "$work/kubectl"

image="123456789012.dkr.ecr.ap-south-1.amazonaws.com/app@sha256:$(printf '%064d' 0)"
export SCENARIO=first
bash deploy/rollback-check.sh pipeline "$image"
grep -q '^apply -f -$' "$CALLS"

: > "$CALLS"
SCENARIO=healthy
bash deploy/rollback-check.sh pipeline "$image"
grep -q '^set image ' "$CALLS"
if grep -q '^rollout undo ' "$CALLS"; then exit 1; fi

: > "$CALLS"
SCENARIO=unhealthy
if bash deploy/rollback-check.sh pipeline "$image"; then exit 1; fi
grep -q '^rollout undo deployment/reference --to-revision=7$' "$CALLS"
grep -q '^rollout status deployment/reference --timeout=[0-9][0-9]*s$' "$CALLS"

: > "$CALLS"
bash deploy/rollback-check.sh pipeline "$image" staging-drill
grep -q '^set env deployment/reference READINESS_FAIL=1$' "$CALLS"
grep -q '^rollout undo deployment/reference --to-revision=7$' "$CALLS"
echo "Four rollback controller scenarios passed (mock kubectl)"
