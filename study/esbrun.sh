#!/bin/bash
# esbrun.sh <tag> <sink_lines a,b> <timeout_s> -- <esbmc args...>
# ESBMC k-induction arm. Appends one line to results.tsv (same format as armrun.sh).
tag=$1; ls=$2; T=$3; shift 4
here=$(cd "$(dirname "$0")" && pwd); out="$here/logs/$tag.out"; mkdir -p "$here/logs"
s=$(date +%s)
perl -e "alarm $T; exec @ARGV" esbmc "$@" > "$out" 2>&1
dt=$(( $(date +%s)-s ))
st=$(grep -E '^VERIFICATION' "$out" | tail -1); [ -z "$st" ] && st="TIMEOUT"
vl=$(grep -A1 "^Violated property" "$out" | grep -oE "line [0-9]+" | sort -u | paste -sd, -)
sinkfail=$(grep -A1 "^Violated property" "$out" | grep -oE "line [0-9]+" | grep -cE "line (${ls//,/|})$")
printf "%s\t%s\t%ss\t%s\tviolated=%s\tsink_fails=%s\n" "$(date +%m-%d_%H:%M)" "$tag" "$dt" "$st" "${vl:-none}" "$sinkfail" >> "$here/results.tsv"
tail -1 "$here/results.tsv"
