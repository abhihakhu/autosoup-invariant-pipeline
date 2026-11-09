#!/bin/bash
# One-time Spark-side setup: pull the vLLM container and download gpt-oss-120b into scratch.
# Run on a Spark node (aarch64, so the arm64 image is pulled):
#   sinteractive -A scholar --partition=spark-batch --time=0-3:00:00 --nodes=1 --cpus-per-task=20 --gres=gpu:1
#   bash ~/scratch/autosoup/pipeline/scholar/setup_spark.sh <vllm-tag>     e.g. 25.11-py3
set -euo pipefail
TAG=${1:?usage: setup_spark.sh <nvcr.io/nvidia/vllm tag>}
S=${RCAC_SCRATCH:-$HOME/scratch}
export APPTAINER_CACHEDIR=$S/apptainer-cache APPTAINER_TMPDIR=$S/apptainer-tmp HF_HOME=$S/hf
mkdir -p "$APPTAINER_CACHEDIR" "$APPTAINER_TMPDIR" "$HF_HOME" "$S/containers"
[ "$(uname -m)" = aarch64 ] || { echo "Run this on a Spark node (aarch64), not $(uname -m)"; exit 1; }

echo "== pulling nvcr.io/nvidia/vllm:$TAG (several GB)"
apptainer pull --force "$S/containers/vllm.sif" "docker://nvcr.io/nvidia/vllm:$TAG" &
pull=$!

echo "== downloading openai/gpt-oss-120b (~65 GB; skipping the duplicate original/ and metal/ copies)"
python3 -m pip install --user -q -U "huggingface_hub[cli]"
export PATH=$HOME/.local/bin:$PATH
hf download openai/gpt-oss-120b --exclude "original/*" "metal/*"

wait $pull
echo "== versions"
apptainer exec --nv "$S/containers/vllm.sif" python3 -c "import vllm, torch; print('vllm', vllm.__version__, 'torch', torch.__version__, 'cuda', torch.version.cuda, 'gpu', torch.cuda.get_device_name(0))"
du -sh "$S/containers/vllm.sif" "$HF_HOME"
echo "== setup done"
