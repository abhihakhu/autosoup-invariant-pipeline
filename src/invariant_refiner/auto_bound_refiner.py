"""
Auto Bound Refiner (arm E)

Programmatic counterpart of the VulnAwareRefiner, without an LLM: for each loop that
still has an unwinding failure, find fixed-size arrays indexed inside the loop body by
a variable the body modifies, take their sizes from the goto symbol table (so config
macros are already resolved), and set that loop's bound to max size + 2 (size
in-bounds iterations, one out-of-bounds iteration, one exit check).
"""

import json
import logging
import os
import re
import time
import uuid

from commons.utils import Status
from vuln_aware_refiner.vuln_aware_refiner import VulnAwareRefiner
from invariant_refiner import loop_rewriter

logger = logging.getLogger(__name__)


class AutoBoundRefiner(VulnAwareRefiner):

    def __init__(self, args, project_container):
        super().__init__(args, project_container)
        self.agent_name = "AutoBoundRefiner"

    def array_sizes(self, function: str) -> dict:
        """Array name -> element count, for locals of `function`, its params and globals."""
        goto = f"build/{self.target_function}.goto"
        res = self.execute_command(f"goto-instrument --show-symbol-table {goto}", self.harness_dir, 600)
        sizes = {}
        for sym, typ in re.findall(r"^Symbol\.+: (\S+)\n(?:.*\n)*?Type\.+: (.*)$",
                                   res.get("stdout", ""), re.M):
            m = re.search(r"\[(\d+)\]\s*$", typ)
            if not m:
                continue
            parts = sym.split("::")
            if len(parts) == 1 or parts[0] == function:
                sizes.setdefault(parts[-1], int(m.group(1)))
        return sizes

    @staticmethod
    def indexed_arrays(body: str) -> set:
        """Arrays indexed by a variable that the loop body modifies."""
        modified = set(re.findall(r"\b(\w+)\s*(?:\+\+|--|[-+*/]?=(?!=))", body)) \
            | set(re.findall(r"(?:\+\+|--)\s*(\w+)", body))
        out = set()
        for arr, idx in re.findall(r"\b(\w+)\s*\[([^\]]+)\]", body):
            if set(re.findall(r"[A-Za-z_]\w*", idx)) & modified:
                out.add(arr)
        return out

    def generate(self) -> bool:
        start = time.time()
        make_results = self.run_make()
        if make_results.get("status") != Status.SUCCESS:
            self.log_agent_result({"auto_bound_status": "baseline_failed"})
            return False
        initial_coverage = self.get_overall_coverage()
        loop_details = self.get_loop_details(self.get_loops_with_unwind_failures())
        bounds = {}
        for d in loop_details.values():
            path = os.path.join(self.root_dir, d["file"])
            if not os.path.exists(path):
                continue
            with open(path, errors="replace") as f:
                src = f.read()
            try:
                first, last = loop_rewriter.loop_span(src, int(d["line"]))
            except ValueError:
                continue
            body = "\n".join(src.split("\n")[first - 1:last])
            sizes = self.array_sizes(d["function"])
            hits = [sizes[a] for a in self.indexed_arrays(body) if a in sizes]
            if hits:
                bounds[d["loop_id"]] = max(hits) + 2

        result = {"bounds": bounds, "initial_coverage": initial_coverage}
        if not bounds:
            result["status"] = "no_bounds"
        else:
            tag = uuid.uuid4().hex[:4].upper()
            self.create_backup(tag)
            makefile = self.get_makefile()
            flag = "--unwindset " + ",".join(f"{k}:{v}" for k, v in bounds.items())
            makefile = re.sub(r"^(H_CBMCFLAGS\s*[+:]?=.*?)(\s*#.*)?$", r"\1 " + flag + r"\2",
                              makefile, count=1, flags=re.M)
            self.update_makefile(makefile)
            t0 = time.time()
            run = self.run_make()
            result["verify_seconds"] = round(time.time() - t0, 1)
            status = run.get("status")
            if status == Status.SUCCESS and \
                    self.get_overall_coverage().get("hit", 0) >= initial_coverage.get("hit", 0):
                result["status"] = "applied"
                self.discard_backup(tag)
            else:
                result["status"] = "timeout" if status == Status.TIMEOUT else "rejected"
                # Keep the evidence of a timed-out run like VulnAwareRefiner's make_timeout.
                self.restore_backup(tag)
                self.discard_backup(tag)
        result["elapsed_seconds"] = round(time.time() - start, 1)
        os.makedirs(os.path.join(self.harness_dir, "invariant"), exist_ok=True)
        with open(os.path.join(self.harness_dir, "invariant", "auto_bound.json"), "w") as f:
            json.dump(result, f, indent=2)
        self.log_agent_result(result)
        self.save_status("auto_bound")
        return True
