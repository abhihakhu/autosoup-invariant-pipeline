#!/bin/bash
# One-time probe of a Scholar Spark node for the vLLM setup. Run inside an interactive session:
#   sinteractive -A scholar --partition=spark-interactive --time=0-1:00:00 --nodes=1 --cpus-per-task=10 --gres=gpu:1
#   bash scholar/probe_spark.sh 2>&1 | tee spark_probe.txt
# Then, from an x86 session, run the port check it prints at the end.
module load modtree/spark 2>/dev/null
echo "== node";        hostname -f; uname -m; grep -m1 PRETTY_NAME /etc/os-release
echo "== gpu";         nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv 2>&1 | head -3
echo "== memory";      free -g | head -2
echo "== scratch";     echo "RCAC_SCRATCH=${RCAC_SCRATCH:-unset}"; df -h "${RCAC_SCRATCH:-$HOME}" | tail -1
echo "== apptainer";   command -v apptainer singularity; apptainer --version 2>&1
echo "== modules";     module avail 2>&1 | grep -iE "apptainer|singularity|vllm|ollama|cuda" | head
echo "== walltime";    sinfo -p spark-batch,spark-interactive -o "%P %l %D %t" 2>&1
echo "== container pull test (small image)"
apptainer pull --force /tmp/probe_$$.sif docker://nvcr.io/nvidia/cuda:12.6.3-base-ubuntu24.04 >/dev/null 2>&1 \
  && apptainer exec --nv /tmp/probe_$$.sif nvidia-smi -L 2>&1 | head -2 || echo "pull from nvcr.io FAILED"
rm -f /tmp/probe_$$.sif
echo "== internet (Hugging Face)"; curl -sS -o /dev/null -w "%{http_code}\n" --max-time 10 https://huggingface.co || true
echo "== port test: listening on $(hostname -f):8765 for 120 s"
echo "   From an x86 Scholar session run:  curl -s --max-time 5 http://$(hostname -f):8765/ && echo REACHABLE"
timeout 120 python3 -m http.server 8765 >/dev/null 2>&1
echo "== done"
