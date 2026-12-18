# Hand-built study: CVE-2021-3435

This study came before the pipeline work. It compared ways of handling the vulnerable loop in Zephyr's
`le_ecred_conn_req` (`subsys/bluetooth/host/l2cap.c`, lines 1646–1671) on hand-written CBMC proofs:

| Arm | Method |
|---|---|
| A | AutoSOUP's bound (`--unwind 2`) |
| B | Raised bound for this loop (`--unwindset le_ecred_conn_req.9:7`) |
| C | CBMC loop contracts (`goto-instrument --apply-loop-contracts`) with weak, tight and strong invariants |
| D | ESBMC k-induction |
| E | Automatic bound inference ([tools/auto_bound.py](tools/auto_bound.py)) |
| RW | One-step source rewrite (the method later built into the pipeline) |

Results are in [`../data/handbuilt/results.tsv`](../data/handbuilt/results.tsv) and
[`micro_results.tsv`](../data/handbuilt/micro_results.tsv). Tags such as `3435_RWF_vuln_llminv` mean:
`RWS`/`RWF` = rewrite on the build with stubbed or full callees; `NBS`/`NBF` = the same builds without the rewrite;
`vuln`/`fixed` = vulnerable or patched code; `llminv`, `llmnomask`, `tight` = the invariant used.

## Layout

The scripts expect this workspace layout, with `AUTOSOUP_EXP` pointing at its root:

```
$AUTOSOUP_EXP/
  os/zephyr/        AmPaschal/zephyr, branch recreated-cves-20
  cbmc-src/         CBMC source built with container/cbmc-loop-contracts-nil-location.patch (arm C only)
  exp/              this directory (e.g. a symlink to study/)
```

```bash
export AUTOSOUP_EXP=$HOME/autosoup-exp
mkdir -p $AUTOSOUP_EXP/os && ln -s "$PWD" $AUTOSOUP_EXP/exp
git clone --depth 1 -b recreated-cves-20 https://github.com/AmPaschal/zephyr $AUTOSOUP_EXP/os/zephyr
```

## Contents

- `micro/ecred_micro.c` and `micro/run_micro.sh`: a 105-line model of the loop, used to run arms A–D in seconds.
- `zephyr/buildgoto.sh`: builds a goto binary the way AutoSOUP's `Makefile.include` does.
- `zephyr/l2cap/`: the Makefile include and stubs.
- `zephyr/l2cap/le_ecred_conn_req/`:
  - `harness_*.c`: one harness per variant.
  - `build_variants.sh`: builds the full and stubbed-callee goto variants.
  - `batch*.sh`: runs the arms.
  - `sink*.txt`: the CBMC property names at the vulnerable lines.
- `patches/`: the modified copies of `l2cap.c` that the harnesses `#include`, stored as patches against the Zephyr
  fork. Recreate them before building:

  ```bash
  cd zephyr/l2cap/le_ecred_conn_req
  for p in patches/*.patch; do
    patch -s -o "$(basename "${p%.patch}").c" "$AUTOSOUP_EXP/os/zephyr/subsys/bluetooth/host/l2cap.c" < "$p"
  done
  ```

  `l2cap_lc.c` adds a loop contract. `l2cap_rw*.c` hold the one-step rewrite with each invariant. `*_fix*` also
  contain our approximation of the upstream fix, a length check placed on an existing line so that line numbers
  don't change.
- `armrun.sh` / `esbrun.sh`: run CBMC or ESBMC with a time limit and append one line to `results.tsv`.

The rewrite variants (`RW*`) were built with `zephyr/buildgoto.sh harness_rw*.c <out>.goto`, followed by the same
`havoc` step for the recursive L2CAP callbacks as in `build_variants.sh`. Without that step, CBMC does not
terminate. That step was run by hand and is not scripted.
