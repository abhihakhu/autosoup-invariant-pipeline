# Running the invariant experiment on RCAC Scholar

The model runs on a DGX Spark node (aarch64); AutoSOUP and CBMC run in the x86 Apptainer
container on regular Scholar nodes and reach the model over the cluster network.

```
DGX Spark node                    x86 node (one job per CVE x config)
  serve_vllm.sbatch                 run_one.sbatch
  vLLM: openai/gpt-oss-120b  <----  run.py all --llm_model hosted_vllm/openai/gpt-oss-120b
  writes ~/autosoup-endpoint        apptainer tools.sif: CBMC 6.6.0 (+ patched goto-instrument-contracts)
```

## One-time setup (x86 login node)

```bash
WORK=$HOME/scratch/autosoup; mkdir -p $WORK/os && cd $WORK
# 1. This pipeline copy (rsync it from the Mac, or clone wherever you push it)
rsync -a <mac>:~/autosoup-invariant-exp/pipeline/ $WORK/pipeline/
# 2. The author's OS forks with the recreated CVEs
git clone --depth 1 -b recreated-cves-20            https://github.com/AmPaschal/zephyr     os/zephyr
git clone --depth 1 -b riot-vulnerabilities-recreated https://github.com/AmPaschal/RIOT     os/RIOT
git clone --depth 1 -b recreated-cves                https://github.com/AmPaschal/contiki-ng os/contiki-ng
# 3. Python 3.11 environment (AutoSOUP's container uses 3.11)
module load python/3.11   # or a conda env with 3.11
python3 -m venv $WORK/venv && $WORK/venv/bin/pip install -r pipeline/requirements.txt
# 4. Build the tools image once (needs --fakeroot; ~30 min, it builds goto-instrument-contracts)
cd pipeline && apptainer build --fakeroot tools.sif container/tools.def
```

## Each session

```bash
cd $WORK/pipeline
sbatch scholar/serve_vllm.sbatch                   # on the Spark partition; wait for ~/autosoup-endpoint
HOSTED_VLLM_API_BASE=$(cat ~/autosoup-endpoint) $WORK/venv/bin/python scholar/check_endpoint.py
scholar/run_matrix.sh CVE-2021-3435                # one CVE first; then scholar/run_matrix.sh for all six
$WORK/venv/bin/python experiments/invariant-experiment/evaluate.py $WORK/runs > results.csv
```

## To check before the full run

- Account and partition names in both `.sbatch` files, and the vLLM container tag.
- That x86 nodes can reach the Spark node's port (check_endpoint.py from an x86 node).
- Whether `apptainer build --fakeroot` is allowed; if not, build `tools.sif` elsewhere and copy it.
- How the paper's S1/S2 configs map to `--scope_bound` (matrix.json assumes 1 and 2).
- gpt-oss-120b's context limit and `AUTOSOUP_MAX_INPUT_TOKENS` (default here 100000).

## Claude-proposed invariants on an existing harness (`run_claude_inv.sbatch`)

Runs `tests/llm_invariant.py` (the InvariantRefiner stage with Claude in place of the vLLM model)
on a harness that already builds, with 240 GB and one CBMC job at a time (at -j3, CVE-2023-24821 used 134 GB and was OOM-killed). CBMC tools are run from `tools.sif` through
wrapper scripts. Outputs go to `$WORK/runs/<CVE>/claude-<TAG>/`.

```bash
# From the Mac: send the harness together with its parent dir (Makefile.include, general-stubs.c)
rsync -a ~/autosoup-invariant-exp/exp/pipeline_llm_riot/gnrc_sixlowpan_frag_rb <scholar>:$WORK/harnesses/
# On Scholar: the key lives only in this shell's environment
read -rs ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY
sbatch --export=ALL,CVE=CVE-2023-24821,HARNESS=$WORK/harnesses/gnrc_sixlowpan_frag_rb/_rbuf_add \
  scholar/run_claude_inv.sbatch
# False-alarm check on patched code: ROOT=<patched tree>,TAG=fixed
```

The script removes the macOS-only `-D_SYS__ENDIAN_H_` from the copied Makefile.
