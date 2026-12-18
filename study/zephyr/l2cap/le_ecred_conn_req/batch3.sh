#!/bin/bash
# CVE-2021-3435 step 3: real net_buf models; full (NBF) vs stubbed callees (NBS); arms A,B,C; sink-only; 30 min each.
P=${AUTOSOUP_EXP:?set AUTOSOUP_EXP to the experiment workspace (see study/README.md)}; R=$P/exp/armrun.sh; T=1800
cd $P/exp/zephyr/l2cap/le_ecred_conn_req
props(){ tr ',' '\n' < "$1" | sed 's/^/--property /' | tr '\n' ' '; }
for v in NBS NBF; do
  $R ${v}_C.goto 3435_${v}_C l2cap_lc.c:1660,1671 $T --slice-formula $(props sink_${v}_C.txt) --unwind 2
  $R ${v}.goto   3435_${v}_A l2cap.c:1658,1669 $T --slice-formula $(props sink_${v}.txt) --unwind 2
  $R ${v}.goto   3435_${v}_B l2cap.c:1658,1669 $T --slice-formula $(props sink_${v}.txt) --unwind 2 --unwindset le_ecred_conn_req.9:7
done
echo BATCH_DONE
