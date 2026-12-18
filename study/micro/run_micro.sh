#!/bin/bash
# Micro-benchmark arms for CVE-2021-3435. Usage: run_micro.sh [MAXLEN]
# Writes per-stage timings to micro_results.tsv.
P=${AUTOSOUP_EXP:?set AUTOSOUP_EXP to the experiment workspace (see study/README.md)}
GI=$P/cbmc-src/build/bin/goto-instrument
cd $P/exp/micro; mkdir -p logs
ML=${1:-64}; T=600
SL=$(grep -nE 'sink [12]|&chan\[i\]' ecred_micro.c | cut -d: -f1 | paste -sd'|' -)
CB="--32 --object-bits 16 --unwinding-assertions"

now(){ perl -MTime::HiRes=time -e 'printf "%.2f", time'; }
rec(){ # tag stage_times verdict log
  local log=$4
  local sink=$(grep -E "FAILURE" "$log" | grep -cE "line ($SL) ")
  local unw=$(grep -E "FAILURE" "$log" | grep -c "unwinding assertion")
  local inv=$(grep -E "FAILURE" "$log" | grep -c "loop invariant\|invariant")
  printf "%s\tML=%s\t%s\t%s\tsink_fails=%s\tunwind_fails=%s\tinv_fails=%s\n" "$1" "$ML" "$2" "$3" "$sink" "$unw" "$inv" | tee -a micro_results.tsv
}
verdict(){ grep -oE "VERIFICATION (SUCCESSFUL|FAILED)" "$1" | tail -1 || echo TIMEOUT; }
run(){ perl -e "alarm $T; exec @ARGV" "$@"; }

# Base goto (no contract)
goto-cc -DMAXLEN=$ML --function harness ecred_micro.c -o base.goto

# Arm A: AutoSOUP default bound 2
t0=$(now); run cbmc $CB --unwind 2 --trace base.goto > logs/A_$ML.out 2>&1; t1=$(now)
rec A "cbmc=$(echo "$t1-$t0"|bc)s" "$(verdict logs/A_$ML.out)" logs/A_$ML.out

# Arm B / E: loop bound from array size (5) + 2 = 7
t0=$(now); run cbmc $CB --unwind 7 --trace base.goto > logs/B_$ML.out 2>&1; t1=$(now)
rec B "cbmc=$(echo "$t1-$t0"|bc)s" "$(verdict logs/B_$ML.out)" logs/B_$ML.out

# Arm C: loop contracts, weak and tight invariants
for name in weak tight strong; do
  case $name in
    weak)  INV='i >= 0' ;;
    tight) INV='0 <= i && i <= 5' ;;
    strong) INV='0 <= i && i <= 5 && __CPROVER_r_ok(buf->data, buf->len)' ;;
  esac
  goto-cc -DMAXLEN=$ML "-DLOOP_CONTRACT=$INV" --function harness ecred_micro.c -o C_$name.goto
  t0=$(now); run $GI --apply-loop-contracts C_$name.goto C_${name}_lc.goto > logs/C_${name}_gi_$ML.out 2>&1; t1=$(now)
  run cbmc $CB --unwind 2 --trace C_${name}_lc.goto > logs/C_${name}_$ML.out 2>&1; t2=$(now)
  rec C_$name "contract=$(echo "$t1-$t0"|bc)s cbmc=$(echo "$t2-$t1"|bc)s" "$(verdict logs/C_${name}_$ML.out)" logs/C_${name}_$ML.out
done

# Arm D: ESBMC k-induction
t0=$(now); run esbmc --i386-linux --function harness -DMAXLEN=$ML -D__CPROVER_assume=__ESBMC_assume \
  '-D__CPROVER_assert(c,m)=__ESBMC_assert(c,m)' --k-induction --max-k-step 50 --multi-property ecred_micro.c > logs/D_$ML.out 2>&1; t1=$(now)
dv=$(grep -oE "VERIFICATION (SUCCESSFUL|FAILED|UNKNOWN)" logs/D_$ML.out | tail -1); dv=${dv:-TIMEOUT}
dsink=$(grep -A1 "^Violated property" logs/D_$ML.out | grep -oE "line [0-9]+" | grep -cE "line ($SL)$")
dk=$(grep -oE "k = [0-9]+" logs/D_$ML.out | tail -1)
printf "D\tML=%s\tesbmc=%ss\t%s\tsink_fails=%s\tlast_%s\n" "$ML" "$(echo "$t1-$t0"|bc)" "$dv" "$dsink" "$dk" | tee -a micro_results.tsv
