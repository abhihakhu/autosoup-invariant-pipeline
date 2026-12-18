#!/bin/bash
# CVE-2021-3435 / le_ecred_conn_req: arms A-D, sequential, 30-minute budget each.
P=${AUTOSOUP_EXP:?set AUTOSOUP_EXP to the experiment workspace (see study/README.md)}; G=$P/exp/zephyr/gen; Z=$P/os/zephyr
cd $P/exp/zephyr/l2cap/le_ecred_conn_req
R=$P/exp/armrun.sh; T=1800
# A2.goto/C.goto: 6 recursive L2CAP callbacks replaced by havoc models (breaks spurious fn-ptr recursion)
# A: AutoSOUP S1 choices (default bound 2, no custom bounds)
$R A2.goto 3435_A_s1 l2cap.c:1658,1669 $T --unwind 2
# B: raise only the ECRED loop to 6 iterations + 1
$R A2.goto 3435_B_s1 l2cap.c:1658,1669 $T --unwind 2 --unwindset le_ecred_conn_req.9:7
# C: loop contract on the ECRED loop; all other loops pre-unwound at 2 (same as A); built as C.goto
$R C.goto 3435_C_s1 l2cap_lc.c:1660,1671 $T --unwind 2
# D: ESBMC k-induction on the unmodified source
$P/exp/esbrun.sh 3435_D_s1 1658,1669 $T -- --i386-linux --function harness --k-induction --max-k-step 50 \
  -DCBMC '-D_Static_assert(...)=' --include-file $G/zephyr/autoconf.h -I$Z -I$G -I$Z/include -I$Z/include/zephyr \
  -I$Z/subsys/bluetooth -I$Z/subsys/bluetooth/host -I$Z/lib/libc/minimal/include le_ecred_conn_req_harness.c
echo BATCH_DONE
