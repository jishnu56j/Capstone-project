#!/usr/bin/env bash
set -euo pipefail

namespace=${1:?namespace required}
image=${2:?digest-qualified image required}
[[ "$image" =~ ^[a-z0-9./-]+@sha256:[a-f0-9]{64}$ ]]
mode=${3:-release}
[[ "$mode" == release || "$mode" == staging-drill ]]
k=(kubectl --request-timeout=5s -n "$namespace")
watch=(kubectl -n "$namespace" rollout status deployment/reference)
started=$SECONDS

previous=$("${k[@]}" get deployment reference --ignore-not-found -o name)
if [[ -z "$previous" ]]; then
  [[ "$mode" == release ]] || { echo "A healthy baseline is required for the drill" >&2; exit 1; }
  sed "s|IMAGE_REFERENCE|$image|" deploy/app.yml | "${k[@]}" apply -f -
  "${watch[@]}" --timeout=120s
  exit
fi

# A completed baseline is required before attempting a replacement.
"${watch[@]}" --timeout=10s
revision=$("${k[@]}" get deployment reference -o jsonpath='{.metadata.annotations.deployment\.kubernetes\.io/revision}')
if [[ "$mode" == staging-drill ]]; then
  "${k[@]}" set env deployment/reference READINESS_FAIL=1
else
  "${k[@]}" set image deployment/reference "service=$image"
fi

remaining=$((45 - (SECONDS - started)))
if ((remaining > 0)) && "${watch[@]}" --timeout="$((remaining < 36 ? remaining : 36))s"; then
  if [[ "$mode" == staging-drill ]]; then
    "${k[@]}" rollout undo deployment/reference --to-revision="$revision"
    echo "Drill did not trigger readiness failure" >&2
    exit 1
  fi
  echo "Release healthy after $((SECONDS - started)) seconds"
  exit
fi

echo "Release failed. Restoring revision $revision"
"${k[@]}" rollout undo deployment/reference --to-revision="$revision"
remaining=$((60 - (SECONDS - started)))
if ((remaining <= 0)); then
  echo "Rollback exceeded the 60-second target before verification" >&2
  exit 1
fi
"${watch[@]}" --timeout="${remaining}s"
echo "Rollback verified after $((SECONDS - started)) seconds"
[[ "$mode" == staging-drill ]] && exit 0
exit 1
