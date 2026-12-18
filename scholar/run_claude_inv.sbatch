#!/bin/bash
# Claude-proposed loop invariants (tests/llm_invariant.py) on an existing harness, on a
# Scholar x86 node. This is the same InvariantRefiner stage as the Mac runs on 2026-12-06,
# with more memory: the CVE-2023-24821 baseline used up 8 GB RAM + 12 GB swap on the Mac.
#
# The API key is read from your environment and is never written to disk. In the login shell:
#   read -rs ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY
#   sbatch --export=ALL,CVE=CVE-2023-24821,HARNESS=$WORK/harnesses/_rbuf_add scholar/run_claude_inv.sbatch
#
# Variables (pass with --export=ALL,...):
#   CVE       required; looks up OS / function / file in matrix.json
#   HARNESS   required; a harness dir whose `make` already builds (Makefile + *_harness.c),
#             with Makefile.include and general-stubs.c in its parent dir (the layout the
#             pipeline writes). It is copied, never modified in place.
#   ROOT      source tree the harness builds against (default $WORK/os/<OS>). Point it at a
#             patched copy for the false-alarm check on fixed code.
#   MODE      rewrite (default) | contracts
#   MODEL     default claude-opus-5-5
#   BUDGET    verification time budget for the stage in seconds (default 5400)
#   AUTOSOUP_MAKE_JOBS / AUTOSOUP_MAKE_TIMEOUT   parallelism and limit of each full make (1 / 7200s)
#   TAG       run label (default vuln); outputs go to $WORK/runs/$CVE/claude-$TAG
#SBATCH --job-name=autosoup-claude-inv
#SBATCH --account=scholar
#SBATCH --partition=cpu
#SBATCH --cpus-per-task=4
#SBATCH --mem=240G
#SBATCH --time=04:00:00
#SBATCH --output=%x-%j.log

set -euo pipefail
: "${CVE:?set CVE}" "${HARNESS:?set HARNESS (a harness dir that builds)}"
: "${ANTHROPIC_API_KEY:?export ANTHROPIC_API_KEY in the submitting shell and use --export=ALL}"
WORK=${WORK:-$HOME/scratch/autosoup}
PIPE=${PIPE:-$WORK/pipeline}
SIF=${SIF:-$PIPE/tools.sif}
MODE=${MODE:-rewrite}
MODEL=${MODEL:-claude-opus-5-5}
BUDGET=${BUDGET:-5400}
# The harness Makefile runs cbmc, coverage and MC/DC coverage in parallel by default; at -j3
# CVE-2023-24821 peaked at 134 GB and was OOM-killed (job 500387). One at a time, longer limit:
export AUTOSOUP_MAKE_JOBS=${AUTOSOUP_MAKE_JOBS:-1}
export AUTOSOUP_MAKE_TIMEOUT=${AUTOSOUP_MAKE_TIMEOUT:-7200}
TAG=${TAG:-vuln}

read -r OS FUNC FILE < <(python3 - "$PIPE/experiments/invariant-experiment/matrix.json" "$CVE" <<'EOF'
import json, sys
t = next(t for t in json.load(open(sys.argv[1]))["targets"] if t["cve"] == sys.argv[2])
print(t["os"], t["function"], t["file"])
EOF
)
export ROOT=${ROOT:-$WORK/os/$OS}   # the harness Makefiles use ROOT ?= ...; make takes it from here
[ -f "$ROOT/$FILE" ] || { echo "Missing $ROOT/$FILE"; exit 1; }
export MAKE_INCLUDE_PATH=${MAKE_INCLUDE_PATH:-$(realpath "$HARNESS/..")}
[ -f "$MAKE_INCLUDE_PATH/Makefile.include" ] || { echo "No Makefile.include in $MAKE_INCLUDE_PATH"; exit 1; }
[ -f "$SIF" ] || { echo "Missing $SIF (see README: apptainer build)"; exit 1; }

OUT=$WORK/runs/$CVE/claude-$TAG
H=$OUT/harness
rm -rf "$OUT"; mkdir -p "$OUT"
rsync -a --exclude build --exclude 'build_backup.*' --exclude invariant "$HARNESS/" "$H/"
# macOS-only workaround from the Mac runs; glibc doesn't need it
sed -i 's/ -D_SYS__ENDIAN_H_//' "$H/Makefile"

# The stage runs commands on the host (LocalContainer); route the CBMC tools into the container.
BIN=$OUT/bin; mkdir -p "$BIN"
BINDS="$(realpath "$WORK"),$(realpath "$ROOT"),$(realpath "$OUT"),$MAKE_INCLUDE_PATH"
for tool in cbmc goto-cc goto-instrument goto-instrument-contracts goto-analyzer cbmc-viewer; do
  printf '#!/bin/bash\nexec apptainer exec --bind %s %s %s "$@"\n' "$BINDS" "$SIF" "$tool" > "$BIN/$tool"
  chmod +x "$BIN/$tool"
done
export PATH=$BIN:$WORK/venv/bin:$PATH

# Use the venv interpreter by full path; packages are installed from the login node, not here
PY=$WORK/venv/bin/python
echo "python: $PY -> $(readlink -f "$PY")"; "$PY" -V
"$PY" -c 'import anthropic, litellm, pydantic; print("anthropic", anthropic.__version__)' || {
  echo "Packages missing for $PY. On the login node: $PY -m pip install anthropic litellm pydantic"; exit 1; }

cd "$PIPE"
echo "$(date) start $CVE tag=$TAG mode=$MODE model=$MODEL root=$ROOT harness=$HARNESS include=$MAKE_INCLUDE_PATH"
cbmc --version
start=$(date +%s)
"$PY" tests/llm_invariant.py "$H" "$ROOT" "$ROOT/$FILE" "$FUNC" "$MODE" "$MODEL" --budget "$BUDGET" \
  2>&1 | tee "$OUT/stage.log" || echo "llm_invariant.py exited with $?"
echo "$(date) done in $(( $(date +%s) - start ))s"

# Summary: proposals, candidates, confirmed
"$PY" - "$H" <<'EOF'
import json, os, sys
h = sys.argv[1]
calls = os.path.join(h, "llm_calls.jsonl")
if os.path.exists(calls):
    for line in open(calls):
        r = json.loads(line)
        if r.get("event") == "answer":
            print("tool calls:", r["tool_calls"], "usage:", r["usage"])
            for p in r.get("proposals") or []:
                print("proposal:", json.dumps(p))
res = os.path.join(h, "invariant", "rewrite", "result.json")
if os.path.exists(res):
    r = json.load(open(res))
    print("candidates:", len(r.get("candidates", [])), "confirmed:", len(r.get("confirmed", [])),
          "verify_seconds:", r.get("verify_seconds"))
    for c in r.get("confirmed", []):
        print("confirmed:", json.dumps(c))
else:
    print("no result.json at", res)
EOF
