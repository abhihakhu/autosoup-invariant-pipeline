"""
Score each pipeline run for exposure of its CVE.

A run exposes the CVE if a memory-safety property (array bounds, pointer bounds/validity,
overflow) fails at one of the CVE's sink lines:
  - in the final proof's CBMC results (build/report/json), or
  - among the invariant stage's confirmed alarms (invariant/<mode>/result.json), which
    have a concrete counterexample from bounded checking of the original proof.
Unconfirmed invariant alarms at a sink are reported separately, not counted as exposure.

Usage: python evaluate.py <runs_dir> [matrix.json]  -> prints CSV
"""
import csv
import json
import os
import sys

MEMORY_CLASSES = ("array_bounds", "pointer_dereference", "pointer_arithmetic", "overflow",
                  "precondition_instance", "pointer_primitives")


def load(path, key=None):
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        data = json.load(f)
    return data.get(key, {}) if key else data


def at_sink(file, line, sinks):
    return f"{os.path.basename(file)}:{line}" in sinks


def final_proof_hits(harness, sinks):
    report = os.path.join(harness, "build/report/json")
    false = load(os.path.join(report, "viewer-result.json"), "viewer-result").get("results", {}).get("false", [])
    props = load(os.path.join(report, "viewer-property.json"), "viewer-property").get("properties", {})
    hits = []
    for pid in false:
        p = props.get(pid, {})
        loc = p.get("location", {})
        if any(c in pid for c in MEMORY_CLASSES) and at_sink(loc.get("file", ""), loc.get("line", 0), sinks):
            hits.append(pid)
    return hits


def invariant_hits(harness, sinks):
    out = {}
    for mode in ("rewrite", "contracts"):
        res = load(os.path.join(harness, "invariant", mode, "result.json"))
        if not res:
            continue
        confirmed, unconfirmed = [], []
        for pid, c in res.get("confirmed", {}).items():
            if at_sink(c.get("file", ""), c.get("line", 0), sinks):
                (confirmed if c.get("confirmed") else unconfirmed).append(
                    f"{pid}@K={c.get('bound')}" if c.get("confirmed") else pid)
        out[mode] = {"confirmed": confirmed, "unconfirmed": unconfirmed,
                     "candidates": len(res.get("candidates", {})),
                     "attempts": res.get("attempts"), "seconds": res.get("elapsed_seconds"),
                     "verify_seconds": res.get("verify_seconds")}
    return out


def main():
    runs = sys.argv[1]
    matrix = load(sys.argv[2] if len(sys.argv) > 2 else
                  os.path.join(os.path.dirname(__file__), "matrix.json"))
    w = csv.writer(sys.stdout)
    w.writerow(["cve", "config", "exposed", "final_proof_sink_failures", "auto_bound",
                "rewrite_confirmed", "rewrite_unconfirmed", "rewrite_seconds",
                "contracts_confirmed", "contracts_unconfirmed", "contracts_seconds"])
    for t in matrix["targets"]:
        for config in matrix["configs"]:
            harness = os.path.join(runs, t["cve"], config, "harness")
            if not os.path.isdir(harness):
                w.writerow([t["cve"], config, "NOT_RUN"] + [""] * 8)
                continue
            final = final_proof_hits(harness, t["sinks"])
            inv = invariant_hits(harness, t["sinks"])
            ab = load(os.path.join(harness, "invariant", "auto_bound.json"))
            exposed = bool(final) or any(v["confirmed"] for v in inv.values())
            row = [t["cve"], config, exposed, ";".join(final),
                   f"{ab.get('status', '')} {ab.get('bounds', '')}".strip()]
            for mode in ("rewrite", "contracts"):
                v = inv.get(mode, {})
                row += [";".join(v.get("confirmed", [])), ";".join(v.get("unconfirmed", [])),
                        v.get("seconds", "")]
            w.writerow(row)


if __name__ == "__main__":
    main()
