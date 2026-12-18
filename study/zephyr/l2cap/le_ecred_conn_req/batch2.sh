#!/bin/bash
# CVE-2021-3435 / le_ecred_conn_req, sink-only properties (8 GB machine): arms A-D, sequential, 30 min each.
P=${AUTOSOUP_EXP:?set AUTOSOUP_EXP to the experiment workspace (see study/README.md)}; G=$P/exp/zephyr/gen; Z=$P/os/zephyr
cd $P/exp/zephyr/l2cap/le_ecred_conn_req
R=$P/exp/armrun.sh; T=1800
props(){ tr ',' '\n' < "$1" | sed 's/^/--property /' | tr '\n' ' '; }
PA=$(props sinkprops_A2.txt); PC=$(props sinkprops_C2.txt)
$R A2.goto 3435_A_sink l2cap.c:1658,1669 $T --slice-formula $PA --unwind 2
$R A2.goto 3435_B_sink l2cap.c:1658,1669 $T --slice-formula $PA --unwind 2 --unwindset le_ecred_conn_req.9:7
$R C.goto 3435_C_sink l2cap_lc.c:1660,1671 $T --slice-formula $PC --unwind 2
$P/exp/esbrun.sh 3435_D_multi 1658,1669 $T -- --i386-linux --function harness --k-induction --max-k-step 50 --multi-property \
  -DCBMC '-D__CPROVER_assume=__ESBMC_assume' '-D_Static_assert(...)=' --include-file $G/zephyr/autoconf.h -I$Z -I$G -I$Z/include -I$Z/include/zephyr \
  -I$Z/subsys/bluetooth -I$Z/subsys/bluetooth/host -I$Z/lib/libc/minimal/include le_ecred_conn_req_harness.c
echo BATCH_DONE
