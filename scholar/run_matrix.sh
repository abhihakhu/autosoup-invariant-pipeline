#!/bin/bash
# Submit the 6 CVEs x 3 configs (base, autobound, invariant) as separate jobs.
# Usage: scholar/run_matrix.sh [CVE ...]   (default: all six)
set -euo pipefail
cd "$(dirname "$0")/.."
CVES=("$@")
[ ${#CVES[@]} -gt 0 ] || mapfile -t CVES < <(python3 -c \
  "import json; [print(t['cve']) for t in json.load(open('experiments/invariant-experiment/matrix.json'))['targets']]")
for cve in "${CVES[@]}"; do
  for config in base autobound invariant; do
    sbatch --job-name="as-${cve#CVE-}-$config" --export=ALL,CVE="$cve",CONFIG="$config" scholar/run_one.sbatch
  done
done
