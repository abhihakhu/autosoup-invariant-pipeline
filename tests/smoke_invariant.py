"""
Smoke test of the InvariantRefiner / AutoBoundRefiner stages without Docker or an LLM.

Commands run on the host (needs cbmc, goto-cc, goto-instrument, make, cbmc-viewer on PATH),
and the LLM is replaced by a fixed proposal (the hand-written CVE-2021-3435 invariant), so
this checks the stage's mechanics only, not invariant generation.

Usage (from pipeline/):
  python tests/smoke_invariant.py <harness_dir> <root_dir> <target_file> <function> <stage> [mode]
  stage: invariant | auto-bound;  mode: rewrite | contracts
"""
import argparse
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, "src")

from commons.project_container import ProjectContainer  # noqa: E402
from makefile.output_models import InvariantRefinerResponse, LoopInvariantProposal  # noqa: E402


class LocalContainer(ProjectContainer):
    """Runs commands on the host, with a `timeout` shim for macOS."""

    def __init__(self):
        self.bin = tempfile.mkdtemp(prefix="smoke-bin-")
        shim = os.path.join(self.bin, "timeout")
        with open(shim, "w") as f:
            f.write('#!/bin/bash\nt=${1%s}; shift\nperl -e "alarm $t; exec @ARGV" "$@"\n'
                    'rc=$?; [ $rc -eq 142 ] && exit 124; exit $rc\n')
        os.chmod(shim, 0o755)

    def initialize(self):
        pass

    def terminate(self):
        pass

    def execute(self, command, workdir=None, timeout=30):
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"])
        try:
            r = subprocess.run(["bash", "-c", command], cwd=workdir, env=env,
                               capture_output=True, text=True, timeout=timeout)
            return {"timeout": False, "exit_code": r.returncode, "stdout": r.stdout, "stderr": r.stderr}
        except subprocess.TimeoutExpired as e:
            return {"timeout": True, "exit_code": 124,
                    "stdout": (e.stdout or b"").decode(errors="ignore") if isinstance(e.stdout, bytes) else (e.stdout or ""),
                    "stderr": ""}


class FixedLLM:
    """Stands in for the LLM: proposes the given invariant for every requested loop."""

    max_input_tokens = 32000

    def __init__(self, invariant, assigns, line):
        self.invariant, self.assigns, self.line = invariant, assigns, line
        self.loops = []
        self.calls = 0

    def chat_llm(self, system, user, output_format, llm_tools=None, call_function=None,
                 conversation_history=None):
        import json
        import re
        self.calls += 1
        if "## Loops" in user:  # first prompt lists the loops; retries do not
            self.loops = json.loads(re.search(r"## Loops\n\n(\[.*?\])\n\n## Loop Source", user, re.S).group(1))
        proposals = [LoopInvariantProposal(loop_id=l["loop_id"], invariant=self.invariant,
                                           assigns=self.assigns, rationale="fixed smoke-test proposal")
                     for l in self.loops if int(l["line"]) == self.line]
        return InvariantRefinerResponse(analysis="smoke test", proposals=proposals), {"model_name": "fixed"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("harness_dir")
    ap.add_argument("root_dir")
    ap.add_argument("target_file")
    ap.add_argument("function")
    ap.add_argument("stage", choices=["invariant", "auto-bound"])
    ap.add_argument("mode", nargs="?", default="rewrite")
    a = ap.parse_args()

    args = argparse.Namespace(
        root_dir=a.root_dir, harness_path=a.harness_dir, target_function_name=a.function,
        target_file_path=a.target_file, metrics_file=os.path.join(a.harness_dir, "smoke_metrics.jsonl"),
        llm_model="hosted_vllm/smoke", invariant_time_budget=1800)
    container = LocalContainer()

    if a.stage == "auto-bound":
        from invariant_refiner.auto_bound_refiner import AutoBoundRefiner
        agent = AutoBoundRefiner(args, container)
    else:
        from invariant_refiner.invariant_refiner import InvariantRefiner
        agent = InvariantRefiner(args, container, mode=a.mode)
        agent.llm = FixedLLM(
            "0 <= i && i <= BT_L2CAP_ECRED_CHAN_MAX_PER_REQ && __CPROVER_r_ok(buf->data, buf->len)",
            ["i", "scid", "ch", "result", "buf->len", "buf->data",
             "__CPROVER_object_whole(dcid)", "__CPROVER_object_whole(chan)"],
            line=1646)
    ok = agent.generate()
    print("generate() ->", ok)


if __name__ == "__main__":
    main()
