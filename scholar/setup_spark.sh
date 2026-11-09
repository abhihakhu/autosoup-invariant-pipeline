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

SIF=$S/containers/vllm.sif
if [ -s "$SIF" ]; then
  echo "== $SIF already exists; skipping pull (delete it to re-pull)"
else
  echo "== pulling nvcr.io/nvidia/vllm:$TAG (several GB)"
  apptainer pull "$SIF" "docker://nvcr.io/nvidia/vllm:$TAG"
fi

# The node's system python has no pip; the vLLM image ships huggingface_hub.
echo "== downloading openai/gpt-oss-120b (~65 GB; skipping the duplicate original/ and metal/ copies)"
apptainer exec --bind "$HF_HOME" --env HF_HOME="$HF_HOME" "$SIF" python3 -c "
from huggingface_hub import snapshot_download
print(snapshot_download('openai/gpt-oss-120b', ignore_patterns=['original/*', 'metal/*']))"

echo "== versions"
apptainer exec --nv "$SIF" python3 -c "import vllm, torch; print('vllm', vllm.__version__, 'torch', torch.__version__, 'cuda', torch.version.cuda, 'gpu', torch.cuda.get_device_name(0))"
du -sh "$SIF" "$HF_HOME"
echo "== setup done"
