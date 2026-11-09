#!/bin/bash
# One AutoSOUP pipeline run (one CVE x one config) on a Scholar x86 node, talking to the
# vLLM server started by serve_vllm.sbatch.
#
#   sbatch --export=ALL,CVE=CVE-2021-3435,CONFIG=invariant scholar/run_one.sbatch
#   (or use run_matrix.sh to submit all 18)
#SBATCH --job-name=autosoup-run
#SBATCH --account=scholar
#SBATCH --partition=CHANGE_ME   # an x86 partition (not spark-*); see: sinfo -s
#SBATCH --cpus-per-task=4
#SBATCH --mem=64G
#SBATCH --time=12:00:00
#SBATCH --output=%x-%j.log

set -euo pipefail
: "${CVE:?set CVE}" "${CONFIG:?set CONFIG (base|autobound|invariant)}"
WORK=${WORK:-$HOME/scratch/autosoup}
PIPE=${PIPE:-$WORK/pipeline}
MODEL=${MODEL:-openai/gpt-oss-120b}
ENDPOINT_FILE=${ENDPOINT_FILE:-$HOME/autosoup-endpoint}

[ -s "$ENDPOINT_FILE" ] || { echo "No vLLM endpoint at $ENDPOINT_FILE; start serve_vllm.sbatch first"; exit 1; }
export HOSTED_VLLM_API_BASE=$(cat "$ENDPOINT_FILE")
export AUTOSOUP_MAX_INPUT_TOKENS=${AUTOSOUP_MAX_INPUT_TOKENS:-100000}
export AUTOSOUP_REASONING_EFFORT=${AUTOSOUP_REASONING_EFFORT:-medium}

# Target details from the matrix
read -r OS FUNC FILE SCOPE < <(python3 - "$PIPE/experiments/invariant-experiment/matrix.json" "$CVE" <<'EOF'
import json, sys
m = json.load(open(sys.argv[1]))
t = next(t for t in m["targets"] if t["cve"] == sys.argv[2])
print(t["os"], t["function"], t["file"], m["scope_bound"][t["scope"]])
EOF
)
FLAGS=$(python3 -c "import json,sys; print(' '.join(json.load(open(sys.argv[1]))['configs'][sys.argv[2]]))" \
        "$PIPE/experiments/invariant-experiment/matrix.json" "$CONFIG")

ROOT=$WORK/os/$OS
OUT=$WORK/runs/$CVE/$CONFIG
HARNESS=$ROOT/cbmc/inv-exp-$CONFIG/$FUNC
mkdir -p "$OUT" "$(dirname "$HARNESS")"
rm -rf "$HARNESS"

cd "$PIPE"
source "$WORK/venv/bin/activate"
echo "$(date) start $CVE $CONFIG model=$MODEL scope_bound=$SCOPE flags=$FLAGS endpoint=$HOSTED_VLLM_API_BASE"
start=$(date +%s)
python src/run.py all \
  --container_engine apptainer \
  --llm_model "hosted_vllm/$MODEL" \
  --target_function_name "$FUNC" \
  --root_dir "$ROOT" \
  --harness_path "$HARNESS" \
  --target_file_path "$ROOT/$FILE" \
  --scope_bound "$SCOPE" \
  --log_file "$OUT/autosoup.log" \
  --metrics_file "$OUT/metrics.jsonl" \
  $FLAGS || echo "run.py exited with $?"
echo "$(date) done in $(( $(date +%s) - start ))s"

# Keep the proof and reports with the run outputs
rsync -a --exclude 'build_backup.*' "$HARNESS/" "$OUT/harness/"
