#!/bin/bash
# Builds full-size goto variants with real net_buf (buf_simple.c) for CVE-2021-3435.
#   NBF.goto / NBF_C.goto : all l2cap callees kept (arms A,B / C)
#   NBS.goto / NBS_C.goto : le_ecred_conn_req's heavy callees havoc'd (arms A,B / C)
P=${AUTOSOUP_EXP:?set AUTOSOUP_EXP}; GI=$P/cbmc-src/build/bin/goto-instrument
cd $P/exp/zephyr/l2cap/le_ecred_conn_req; set -e
REC='le_ecred_reconf_rsp|l2cap_rx_process|l2cap_rtx_timeout|l2cap_recv|l2cap_chan_sdu_sent|l2cap_chan_del'
HEAVY="$REC|bt_l2cap_server_lookup_psm|l2cap_check_security|l2cap_chan_accept|l2cap_create_le_sig_pdu|l2cap_send_sig"
havoc(){ goto-instrument --remove-function-body-regex "$2" $1 t1.goto >/dev/null
         goto-instrument --generate-function-body "$2" --generate-function-body-options 'havoc,params:.*' t1.goto $3 >/dev/null; rm t1.goto; }
contract(){ # in out : unwind every loop except the ecred loop at 2, then apply contract
  local id=$(goto-instrument --show-loops $1 2>/dev/null | grep -B1 "l2cap_lc.c line 1646 " | grep -oE "le_ecred_conn_req\.[0-9]+")
  local us=$(goto-instrument --show-loops $1 2>/dev/null | grep -oE "^Loop [^:]+" | cut -c6- | grep -vx "$id" | sed 's/$/:2/' | paste -sd, -)
  goto-instrument --unwindset "$us" --unwinding-assertions $1 t2.goto >/dev/null
  $GI --apply-loop-contracts t2.goto $2 > $2.gi.txt 2>&1; rm t2.goto; echo "$2 contract loop=$id"; }
../../buildgoto.sh harness_nb.c NB0.goto; ../../buildgoto.sh harness_nb_lc.c NBL0.goto
havoc NB0.goto  "$REC"   NBF.goto;  havoc NB0.goto  "$HEAVY" NBS.goto
havoc NBL0.goto "$REC"   NBFL.goto; havoc NBL0.goto "$HEAVY" NBSL.goto
for v in NBF NBS; do t0=$(date +%s); contract ${v}L.goto ${v}_C.goto; echo "  apply time $(( $(date +%s)-t0 ))s"; done
goto-instrument --show-loops NBS.goto 2>/dev/null | grep -c "^Loop" | sed 's/^/NBS loops: /'
goto-instrument --show-loops NBF.goto 2>/dev/null | grep -c "^Loop" | sed 's/^/NBF loops: /'
