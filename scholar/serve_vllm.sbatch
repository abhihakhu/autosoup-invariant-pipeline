#!/bin/bash
# Serve gpt-oss-120b with vLLM on an RCAC Scholar DGX Spark node (aarch64, 128 GB unified memory).
# Writes the endpoint URL to $ENDPOINT_FILE so the x86 AutoSOUP jobs can find it.
#
# Submit from the Scholar front end (Spark nodes have no front end of their own):
#   sbatch scholar/serve_vllm.sbatch
# spark-batch gives the job the whole node, so the model has all 128 GB of unified memory.
#SBATCH --job-name=autosoup-vllm
#SBATCH --account=scholar
#SBATCH --partition=spark-batch
#SBATCH --nodes=1
#SBATCH --cpus-per-task=20
#SBATCH --gres=gpu:1
#SBATCH --time=04:00:00
#SBATCH --output=%x-%j.log

set -euo pipefail
# Spark nodes may lack /etc/profile.d/modules.sh; do not let a missing module command abort the job
{ type module >/dev/null 2>&1 && module load modtree/spark; } || echo "module load modtree/spark unavailable; continuing"
MODEL=${MODEL:-openai/gpt-oss-120b}
PORT=${PORT:-8000}
MAX_LEN=${MAX_LEN:-131072}
# NVIDIA's vLLM container has arm64 builds for DGX Spark; pin the tag you pull.
VLLM_IMAGE=${VLLM_IMAGE:-docker://nvcr.io/nvidia/vllm:CHANGE_ME_TAG}
SIF=${SIF:-${RCAC_SCRATCH:-$HOME/scratch}/containers/vllm.sif}
ENDPOINT_FILE=${ENDPOINT_FILE:-$HOME/autosoup-endpoint}
export HF_HOME=${HF_HOME:-${RCAC_SCRATCH:-$HOME/scratch}/hf}
export APPTAINER_CACHEDIR=${RCAC_SCRATCH:-$HOME/scratch}/apptainer-cache   # home is too small for images
# setup_spark.sh has already downloaded the weights; do not re-download inside the job
export HF_HUB_OFFLINE=${HF_HUB_OFFLINE:-1}

[ -f "$SIF" ] || { echo "No container at $SIF; run scholar/setup_spark.sh first"; exit 1; }

# Loading 61 GiB straight from NFS stalls for minutes per shard (vLLM's unified-memory reservation
# leaves little page cache). Stage the weights onto the node's local NVMe /tmp once; later jobs on
# the same node reuse the copy. STAGE_LOCAL=0 loads from scratch as before.
if [ "${STAGE_LOCAL:-1}" = 1 ]; then
  LOCAL_HF=${LOCAL_HF:-/tmp/$USER-hf}
  REPO=hub/models--${MODEL//\//--}
  # The hub cache's snapshot files are symlinks into blobs/ (or elsewhere on scratch), so copy
  # refs/ and snapshots/ with links dereferenced (-L) and skip blobs/; real files in snapshots/
  # are a valid cache layout. Remove any symlinks left by an earlier non-dereferencing copy.
  mkdir -p "$LOCAL_HF/$REPO"
  find "$LOCAL_HF/$REPO" -type l -delete
  echo "$(date +%T) staging $HF_HOME/$REPO -> $LOCAL_HF/$REPO"
  for d in refs snapshots; do
    if command -v rsync >/dev/null; then rsync -aL "$HF_HOME/$REPO/$d/" "$LOCAL_HF/$REPO/$d/"
    else mkdir -p "$LOCAL_HF/$REPO/$d" && cp -rLn "$HF_HOME/$REPO/$d/." "$LOCAL_HF/$REPO/$d/"; fi
  done
  KB=$(du -sk "$LOCAL_HF/$REPO" | cut -f1)
  echo "$(date +%T) staged $((KB / 1048576)) GiB"
  if [ "$KB" -lt $((50 * 1048576)) ]; then
    echo "staged copy is under 50 GiB; loading from $HF_HOME instead"
  else
    export HF_HOME=$LOCAL_HF
  fi
fi

echo "http://$(hostname -f):$PORT/v1" > "$ENDPOINT_FILE"
echo "Endpoint: $(cat "$ENDPOINT_FILE")"
trap 'rm -f "$ENDPOINT_FILE"' EXIT

# --enable-auto-tool-choice / --tool-call-parser: AutoSOUP's agents call shell and cscope tools.
apptainer exec --nv --bind "$HF_HOME" --env HF_HOME="$HF_HOME",HF_HUB_OFFLINE="$HF_HUB_OFFLINE" "$SIF" \
  vllm serve "$MODEL" \
    --host 0.0.0.0 --port "$PORT" \
    --max-model-len "$MAX_LEN" \
    --gpu-memory-utilization "${GPU_UTIL:-0.80}" \
    --enable-auto-tool-choice --tool-call-parser openai \
    --served-model-name "$MODEL"
