# AutoSOUP + LLM loop invariants

This repository extends [AutoSOUP](docs/AUTOSOUP_README.md) (Safety-oriented Unit Proofs, arXiv:2605.10712) with a
**loop-invariant stage**, and tests the paper's future-work claim (§6.1) that loop invariants can expose
vulnerabilities that bounded loop unwinding misses.

AutoSOUP uses LLM agents to write unit proofs (harness, stubs, Makefile) so that the bounded model checker
[CBMC](https://github.com/diffblue/cbmc) can search C functions in Zephyr, RIOT and Contiki-NG for memory-safety
bugs. It exposes 50 of 62 recreated CVEs. Six of the misses come from loop unwinding bounds or resource limits.
These six are this project's targets.

![Research workflow](docs/figures/workflow.png)

## What this repository adds

| Path | What it is |
|---|---|
| [`src/invariant_refiner/invariant_refiner.py`](src/invariant_refiner/invariant_refiner.py) | The `InvariantRefiner` agent. It finds loops that still fail to unwind, asks the LLM for an invariant and an assigns list per loop, applies them, collects candidate alarms, and confirms each candidate on the original proof with bounded checking (`--property`, `--unwindset`, bounds 4–64). |
| [`src/invariant_refiner/loop_rewriter.py`](src/invariant_refiner/loop_rewriter.py) | The source-level **one-step loop rewrite**: `assert(INV); havoc(assigns); assume(INV); if (C) { BODY; assert(INV); assume(0); }`. Line numbers are kept, so CBMC property names match the original code. It also has a `contracts` mode (`__CPROVER_loop_invariant`). |
| [`src/invariant_refiner/auto_bound_refiner.py`](src/invariant_refiner/auto_bound_refiner.py) | A baseline that infers per-loop unwind bounds automatically. |
| [`prompts/invariant_refiner_*.prompt`](prompts/) | Prompts for the invariant stage. |
| `src/run.py` | New options: `--invariant_mode {off,rewrite,contracts,both}`, `--invariant_time_budget`, `--auto_bounds`; and `invariant` / `auto-bound` modes. |
| [`tests/smoke_invariant.py`](tests/smoke_invariant.py) | Runs the stage on the host with a fixed stand-in for the LLM (no Docker and no API key needed). |
| [`tests/llm_invariant.py`](tests/llm_invariant.py) | Runs the stage with Claude (Anthropic API) proposing the invariants. Its code-search tools are limited to read-only commands. |
| [`scholar/`](scholar/) | Slurm and Apptainer scripts for Purdue RCAC Scholar. CBMC runs on x86 CPU nodes, and vLLM serves gpt-oss-120b on a DGX Spark node. See [scholar/README.md](scholar/README.md). |
| [`container/`](container/) | Tools image (CBMC 6.6). It includes a one-line patch to `goto-instrument` for loop contracts on instructions with nil source locations. |
| [`experiments/invariant-experiment/`](experiments/invariant-experiment/) | `matrix.json` (the six target CVEs, their source trees and configurations) and `evaluate.py`. |
| [`study/`](study/) | The hand-built study on CVE-2021-3435: harnesses, a micro-benchmark, scripts for arms A–E, and source patches. See [study/README.md](study/README.md). |
| [`data/`](data/) | Raw results behind every number below. |

## Results so far (CVE-2021-3435, Zephyr Bluetooth L2CAP)

![Time to verdict](docs/figures/speed.png)

- **Exposure.** On the full-size harness, AutoSOUP's bound (2) times out. The bound that exposes the overflow (7)
  needs 1510 s of the 1800 s budget, which matches AutoSOUP's own 1517 s CBMC step and explains the miss. CBMC's
  built-in loop contracts time out with the same invariant. **The one-step rewrite exposes the CVE in 69–98 s,
  15–22× faster.**
- **LLM invariants.** Claude Opus 5.5 proposed a working invariant in one attempt (9 read-only tool calls, about
  $0.50). The pipeline confirmed the CVE on the original code in 470 s of verification
  ([data/pipeline/claude_vulnerable](data/pipeline/claude_vulnerable/)).
- **Soundness.** Loose invariants, including the LLM's as proposed (its `& 0xFF` mask), also flag the *patched*
  code. A tighter invariant, or the LLM's without the mask, separates the vulnerable code from the fixed code.

  ![Soundness](docs/figures/soundness.png)
- **Scaling.** The other five CVEs are blocked by memory so far. CVE-2023-24821's *baseline* proof needed 107–134 GB.
  gpt-oss-120b has not yet loaded on the DGX Spark node.

  ![Resources](docs/figures/resources.png)

| Status | CVE |
|---|---|
| Exposed with hand-written and LLM invariants | CVE-2021-3435 (Zephyr) |
| Harness built; baseline needs >128 GB; build step failing on Scholar | CVE-2023-24821 (RIOT) |
| Not started | CVE-2023-6749 (Zephyr), CVE-2023-24820, CVE-2023-24823 (RIOT), CVE-2023-50926 (Contiki-NG) |

## Running it

Requirements: Python ≥ 3.10 (`pip install -r requirements.txt`). On the host you also need CBMC (`cbmc`, `goto-cc`,
`goto-instrument`) and `cbmc-viewer`, or the Apptainer/Docker tools image in [`container/`](container/). The recreated
CVEs come from the AutoSOUP authors' forks:

```bash
git clone --depth 1 -b recreated-cves-20               https://github.com/AmPaschal/zephyr     os/zephyr
git clone --depth 1 -b riot-vulnerabilities-recreated  https://github.com/AmPaschal/RIOT       os/RIOT
git clone --depth 1 -b recreated-cves                  https://github.com/AmPaschal/contiki-ng os/contiki-ng
```

**Invariant stage with a stand-in LLM (mechanics only):**
```bash
python tests/smoke_invariant.py <harness_dir> <root_dir> <root_dir>/subsys/bluetooth/host/l2cap.c le_ecred_conn_req invariant rewrite
```

**Invariant stage with Claude proposing invariants:**
```bash
export ANTHROPIC_API_KEY=...        # read from the environment only, never written to disk
python tests/llm_invariant.py <harness_dir> <root_dir> <target_file> <function> rewrite claude-opus-5-5 --budget 1800
```
Outputs go to `<harness_dir>/invariant/rewrite/result.json` (candidates and confirmed alarms) and
`<harness_dir>/llm_calls.jsonl` (proposals, tool calls, token usage).

**Full pipeline** (AutoSOUP stages + invariant stage, Docker or Apptainer):
```bash
python src/run.py all --target_function_name <fn> --root_dir <root> --harness_path <dir> \
  --target_file_path <file> --invariant_mode rewrite --llm_model <model>
```

**On RCAC Scholar:** see [scholar/README.md](scholar/README.md) (`serve_vllm.sbatch`, `run_matrix.sh`,
`run_claude_inv.sbatch`).

Environment variables: `AUTOSOUP_MAKE_JOBS` and `AUTOSOUP_MAKE_TIMEOUT` set the parallelism and time limit of each
`make` (defaults 3 and 1800 s). `AUTOSOUP_MAX_INPUT_TOKENS` sets the LLM context cap. `HOSTED_VLLM_API_BASE` sets
the vLLM endpoint.

## Known limitations

- Only one CVE has been completed.
- The rewriter havocs pointers too freely: `buf->data` can become an invalid pointer, so an `r_ok(...)` clause can be
  assumed but not re-proved. It should havoc pointers within their original object.
- It is untested whether confirmation filters out false alarms from a loose invariant on patched code. In the run
  on patched code, the model proposed a tight invariant, so no false alarm arose.
- `tests/llm_invariant.py`'s read-only command filter splits on `|` even inside quoted `grep` patterns, so it refuses
  some harmless commands.
- The patched `l2cap.c` used for the soundness check is our approximation of the upstream fix. The pipeline found
  out-of-bounds reads through an early-exit path in it (see `data/pipeline/claude_patched`).

## Credits

The AutoSOUP pipeline, prompts and evaluation data are by the AutoSOUP authors (arXiv:2605.10712). The original
README is kept in [docs/AUTOSOUP_README.md](docs/AUTOSOUP_README.md). The invariant stage, loop rewriter, LLM
adapter, Scholar scripts and the study in `study/` were added for this project by Abhi Hakhu, Ayush Singh, Lohit Jagarlamudi and Vickram Chennupati,
Duality Lab, Purdue University. Experiments used Purdue RCAC's Scholar cluster, including its DGX Spark nodes.
