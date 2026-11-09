#!/bin/bash
# Serve gpt-oss-120b with vLLM on an RCAC Scholar DGX Spark node (aarch64, 128 GB unified memory).
# Writes the endpoint URL to $ENDPOINT_FILE so the x86 AutoSOUP jobs can find it.
#
# Fill in the #SBATCH account/partition for your Scholar allocation, then: sbatch serve_vllm.sbatch
#SBATCH --job-name=autosoup-vllm
#SBATCH --account=CHANGE_ME
#SBATCH --partition=CHANGE_ME
#SBATCH --gres=gpu:1
#SBATCH --time=24:00:00
#SBATCH --output=%x-%j.log

set -euo pipefail
MODEL=${MODEL:-openai/gpt-oss-120b}
PORT=${PORT:-8000}
MAX_LEN=${MAX_LEN:-131072}
# NVIDIA's vLLM container has arm64 builds for DGX Spark; pin the tag you pull.
VLLM_IMAGE=${VLLM_IMAGE:-docker://nvcr.io/nvidia/vllm:CHANGE_ME_TAG}
SIF=${SIF:-$HOME/containers/vllm.sif}
ENDPOINT_FILE=${ENDPOINT_FILE:-$HOME/autosoup-endpoint}
export HF_HOME=${HF_HOME:-$HOME/scratch/hf}

[ -f "$SIF" ] || { mkdir -p "$(dirname "$SIF")"; apptainer pull "$SIF" "$VLLM_IMAGE"; }

echo "http://$(hostname -f):$PORT/v1" > "$ENDPOINT_FILE"
echo "Endpoint: $(cat "$ENDPOINT_FILE")"
trap 'rm -f "$ENDPOINT_FILE"' EXIT

# --enable-auto-tool-choice / --tool-call-parser: AutoSOUP's agents call shell and cscope tools.
apptainer exec --nv --bind "$HF_HOME" "$SIF" \
  vllm serve "$MODEL" \
    --host 0.0.0.0 --port "$PORT" \
    --max-model-len "$MAX_LEN" \
    --enable-auto-tool-choice --tool-call-parser openai \
    --served-model-name "$MODEL"
