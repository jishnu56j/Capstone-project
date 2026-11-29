#!/usr/bin/env bash
set -euo pipefail
archive=$(realpath "${1:?Docker image archive required}")
mkdir -p evidence .trivy-cache
trivy=(docker run --rm
  -v "$archive:/image.tar:ro"
  -v "$PWD/evidence:/evidence"
  -v "$PWD/.trivy-cache:/root/.cache/trivy"
  -v "$PWD/security:/policy:ro"
  ghcr.io/aquasecurity/trivy:0.76.2)
cyclonedx=(docker run --rm -v "$PWD/evidence:/evidence" cyclonedx/cyclonedx-cli:0.33.0)
"${trivy[@]}" --config /policy/trivy.yaml image --no-progress --input /image.tar \
  --format json --output /evidence/vulnerabilities.json
"${trivy[@]}" image --input /image.tar --format cyclonedx --output /evidence/inventory.json
if jq -e '.specVersion == "1.5"' evidence/inventory.json >/dev/null; then
  cp evidence/inventory.json evidence/sbom.cdx.json
else
  "${cyclonedx[@]}" convert --input-file /evidence/inventory.json \
    --output-file /evidence/sbom.cdx.json --output-version v1_5
fi
jq -e '.bomFormat == "CycloneDX" and .specVersion == "1.5" and (.components | length > 0)' \
  evidence/sbom.cdx.json >/dev/null
"${cyclonedx[@]}" validate --input-file /evidence/sbom.cdx.json \
  --input-format json --input-version v1_5 --fail-on-errors
