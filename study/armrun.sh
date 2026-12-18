#!/bin/bash
# armrun.sh <goto> <tag> <sink_file:line[,line...]> <timeout_s> [cbmc flags...]
# Appends one line to results.tsv next to this script. Uses CBMC default checks (as AutoSOUP does).
g=$1; tag=$2; sink=$3; T=$4; shift 4
here=$(cd "$(dirname "$0")" && pwd); out="$here/logs/$tag.out"; mkdir -p "$here/logs"
s=$(date +%s)
perl -e "alarm $T; exec @ARGV" cbmc --object-bits 16 --32 --nondet-static --unwinding-assertions "$@" "$g" > "$out" 2>&1; rc=$?
dt=$(( $(date +%s)-s ))
st=$(grep -E '^VERIFICATION' "$out" | head -1); [ -z "$st" ] && { [ $rc -eq 137 ] && st="OOM_KILLED" || st="TIMEOUT(rc=$rc)"; }
f=$(basename "${sink%%:*}"); ls=${sink##*:}
sinkfail=$(grep -E "FAILURE$" "$out" | grep -cE "line (${ls//,/|}) ")
printf "%s\t%s\t%ss\t%s\tfails=%s\tunwind_fails=%s\tsink_fails=%s\n" "$(date +%m-%d_%H:%M)" "$tag" "$dt" "$st" "$(grep -c 'FAILURE$' "$out")" "$(grep 'unwinding assertion' "$out" | grep -c 'FAILURE$')" "$sinkfail" >> "$here/results.tsv"
tail -1 "$here/results.tsv"
