"""
Invariant Refiner Agent

Propose-and-check loop invariants for loops that still have unwinding failures:
1. Run make and collect loops with unwind failures in the target file
2. Ask the LLM for an invariant and assigns list per loop
3. Apply them to a copy of the target file (contracts or one-step rewrite mode)
4. Run make; feed build errors / entry failures back to the LLM
5. Collect new failures inside the rewritten loop bodies as candidate alarms
6. Confirm each candidate on the original proof with targeted bounded checking
   (--property + --unwindset on that loop only), so every reported alarm has a
   concrete counterexample
The harness and Makefile are restored afterwards; results go to invariant/<mode>/.
"""

import json
import logging
import os
import re
import shutil
import time
import uuid
from typing import Optional

from commons.utils import Status
from makefile.output_models import InvariantRefinerResponse
from vuln_aware_refiner.vuln_aware_refiner import VulnAwareRefiner, AgentAction
from invariant_refiner import loop_rewriter

logger = logging.getLogger(__name__)

CONFIRM_BOUNDS = [4, 8, 16, 32, 64]


class InvariantRefiner(VulnAwareRefiner):
    """Agent that exposes deep-loop bugs with LLM-proposed loop invariants."""

    def __init__(self, args, project_container, mode: str = "rewrite"):
        super().__init__(args, project_container)
        self.agent_name = f"InvariantRefiner-{mode}"
        self.mode = mode
        self._max_attempts = 3
        self.time_budget = getattr(args, "invariant_time_budget", 1800)
        self.rel_target = os.path.relpath(self.target_file_path, self.root_dir) \
            if os.path.isabs(self.target_file_path) else self.target_file_path
        self.out_dir = os.path.join(self.harness_dir, "invariant", mode)
        self.copy_name = os.path.basename(self.rel_target).replace(".c", f".inv_{mode}.c")

    # ------------------------------------------------------------------ reports

    def _report_json(self, name: str) -> dict:
        path = os.path.join(self.harness_dir, "build/report/json", f"viewer-{name}.json")
        if not os.path.exists(path):
            return {}
        with open(path) as f:
            return json.load(f).get(f"viewer-{name}", {})

    def failed_properties(self) -> dict:
        """Failed property id -> {description, file, function, line}."""
        false = set(self._report_json("result").get("results", {}).get("false", []))
        props = self._report_json("property").get("properties", {})
        out = {}
        for pid in false:
            p = props.get(pid, {})
            loc = p.get("location", {})
            out[pid] = {
                "description": p.get("description", ""),
                "file": loc.get("file", ""),
                "function": loc.get("function", ""),
                "line": int(loc.get("line", 0) or 0),
            }
        return out

    @staticmethod
    def _key(p: dict) -> tuple:
        return (os.path.basename(p["file"]), p["line"], p["description"])

    # ------------------------------------------------------------- application

    def _target_loops(self, loop_details: dict) -> dict:
        """Loops located in the target file, keyed by loop id."""
        base = os.path.basename(self.rel_target)
        return {d["loop_id"]: d for d in loop_details.values()
                if os.path.basename(d.get("file", "")) == base}

    def apply_proposals(self, proposals, loops: dict) -> tuple[Optional[str], dict]:
        """Write the modified target copy and point the harness/Makefile at it.

        Returns (error message or None, loop id -> (first line, last line))."""
        src_path = os.path.join(self.root_dir, self.rel_target)
        with open(src_path) as f:
            src = f.read()
        spans = {}
        for p in sorted(proposals, key=lambda p: -int(loops[p.loop_id]["line"])):
            line = int(loops[p.loop_id]["line"])
            try:
                spans[p.loop_id] = loop_rewriter.loop_span(src, line)
                if self.mode == "contracts":
                    src = loop_rewriter.annotate_contract(src, line, p.invariant, p.assigns)
                else:
                    src = loop_rewriter.rewrite_loop(src, line, p.invariant, p.assigns,
                                                     tag=p.loop_id.replace(".", "_"))
            except ValueError as e:
                return f"Could not apply the invariant to loop {p.loop_id} (line {line}): {e}", {}
        with open(os.path.join(self.harness_dir, self.copy_name), "w") as f:
            f.write(loop_rewriter.make_copy(src, src_path))

        harness = self.get_harness()
        inc = f'#include "{self.rel_target}"'
        if inc not in harness:
            return f"Harness does not include {self.rel_target}", {}
        self.update_harness(harness.replace(inc, f'#include "{self.copy_name}"'))

        makefile = self.get_makefile()
        extra = f"H_INC += -I$(ROOT)/{os.path.dirname(self.rel_target)}\n"
        if self.mode == "contracts":
            extra += "H_LOOP_CONTRACTS = 1\n"
        makefile = re.sub(r"^(include .*Makefile\.include)", extra + r"\1", makefile, count=1, flags=re.M)
        self.update_makefile(makefile)
        return None, spans

    def set_preunwind(self, contract_loops: set) -> Optional[str]:
        """contracts mode: unwind every other loop at 2 before --apply-loop-contracts."""
        res = self.run_make(compile_only=True)
        if res.get("status") != Status.SUCCESS:
            return "compile failed:\n" + res.get("stderr", "")[-4000:]
        goto = f"build/{self.target_function}.goto"
        out = self.execute_command(f"goto-instrument --show-loops {goto}", self.harness_dir, 300)
        ids = re.findall(r"^Loop (\S+):", out.get("stdout", ""), re.M)
        others = [i for i in ids if i not in contract_loops]
        flags = f"--unwindset {','.join(i + ':2' for i in others)} --unwinding-assertions" if others else ""
        makefile = self.get_makefile()
        makefile = re.sub(r"^(include .*Makefile\.include)", f"H_PREUNWIND = {flags}\n" + r"\1",
                          makefile, count=1, flags=re.M)
        self.update_makefile(makefile)
        return None

    # ------------------------------------------------------------ confirmation

    def cbmc_flags(self) -> str:
        res = self.execute_command("make -s print-cbmcflags", self.harness_dir, 60)
        lines = res.get("stdout", "").strip().splitlines()
        return lines[-1] if res.get("status") == Status.SUCCESS and lines else ""

    def original_properties(self, goto: str, flags: str) -> dict:
        """(file basename, line, description) -> property id, for the original proof."""
        res = self.execute_command(
            f"cbmc {flags} --show-properties --json-ui {goto}", self.harness_dir, 600)
        out = {}
        try:
            for item in json.loads(res.get("stdout", "[]")):
                for p in item.get("properties", []) if isinstance(item, dict) else []:
                    loc = p.get("sourceLocation", {})
                    out[(os.path.basename(loc.get("file", "")), int(loc.get("line", 0)),
                         p.get("description", ""))] = p.get("name")
        except json.JSONDecodeError:
            logger.error("[ERROR] Could not parse --show-properties output")
        return out

    def confirm(self, candidates: dict, spans: dict, deadline: float) -> dict:
        """Confirm candidates with bounded checking of the original proof, per loop."""
        goto = os.path.join(self.out_dir, "original.goto")
        flags = self.cbmc_flags()
        if "--unwind" not in flags:
            # Never run the original proof without its unwinding limits; it would not terminate.
            logger.error(f"[ERROR] Could not read the proof's CBMC flags ({flags!r}); skipping confirmation.")
            return {pid: {**c, "confirmed": False, "error": "no_cbmc_flags"} for pid, c in candidates.items()}
        mapping = self.original_properties(goto, flags)
        by_loop = {}
        for c in candidates.values():
            pid = mapping.get(self._key(c))
            if pid:
                by_loop.setdefault(c["loop_id"], {})[pid] = c
        results = {}
        for loop_id, props in by_loop.items():
            pending = dict(props)
            for k in CONFIRM_BOUNDS:
                remaining = int(deadline - time.time())
                if not pending or remaining < 30:
                    break
                prop_flags = " ".join(f"--property {p}" for p in pending)
                cmd = (f"timeout {remaining} cbmc {flags} --unwinding-assertions --slice-formula "
                       f"{prop_flags} --unwindset {loop_id}:{k} --trace {goto}")
                start = time.time()
                res = self.execute_command(cmd, self.harness_dir, remaining + 30)
                elapsed = time.time() - start
                failed = set(re.findall(r"^\[(\S+)\] .*: FAILURE$", res.get("stdout", ""), re.M))
                if failed & set(pending):
                    # Keep the concrete counterexample(s) as evidence
                    with open(os.path.join(self.out_dir, f"confirm_{loop_id}_K{k}.txt"), "w") as f:
                        f.write(f"$ {cmd}\n\n{res.get('stdout', '')}")
                for pid in list(pending):
                    if pid in failed:
                        results[pid] = {**pending.pop(pid), "confirmed": True,
                                        "bound": k, "confirm_seconds": round(elapsed, 1)}
            for pid, c in pending.items():
                results[pid] = {**c, "confirmed": False}
        return results

    # -------------------------------------------------------------------- main

    def prepare_prompt_inv(self, loops: dict) -> tuple[str, str]:
        with open("prompts/invariant_refiner_system.prompt") as f:
            system_prompt = f.read()
        with open("prompts/invariant_refiner_user.prompt") as f:
            user_prompt = f.read()
        info = [{"loop_id": i, "file": d["file"], "function": d["function"], "line": d["line"]}
                for i, d in loops.items()]
        sources = [{"loop_id": i, "source": self.extract_loop_source_code(d["file"], int(d["line"]))}
                   for i, d in loops.items()]
        for k, v in {"{LOOPS}": json.dumps(info, indent=2),
                     "{LOOP_SOURCES}": json.dumps(sources, indent=2),
                     "{CURRENT_HARNESS}": self.get_harness(),
                     "{PROJECT_DIR}": self.root_dir,
                     "{HARNESS_DIR}": self.harness_dir,
                     "{TARGET_FILE}": self.rel_target}.items():
            user_prompt = user_prompt.replace(k, v)
        return system_prompt, user_prompt

    def check_run(self, make_results: dict, baseline: dict, spans: dict, loops: dict):
        """Classify a run. Returns (action, retry prompt, candidates, error tag)."""
        status = make_results.get("status", Status.ERROR)
        if status == Status.TIMEOUT:
            return AgentAction.SKIP, None, {}, "make_timeout"
        if status != Status.SUCCESS:
            prompt = ("Applying the invariants made the build fail.\n"
                      f"Stdout:\n{make_results.get('stdout', '')[-4000:]}\n"
                      f"Stderr:\n{make_results.get('stderr', '')[-4000:]}\n"
                      "Fix the invariant or assigns expressions (they must be valid C over "
                      "variables in scope at the loop head).")
            return AgentAction.RETRY, prompt, {}, "build_failed"

        failed = self.failed_properties()
        entry = [p for p in failed.values() if "holds on entry" in p["description"]
                 or "base case" in p["description"].lower()]
        if entry:
            prompt = ("CBMC found states where your invariant does not hold when the loop is first "
                      "reached, so it is too strong:\n"
                      + "\n".join(f"  line {p['line']}: {p['description']}" for p in entry)
                      + "\nWeaken the invariant so it holds on entry, without adding constraints "
                        "the code does not guarantee.")
            return AgentAction.RETRY, prompt, {}, "invariant_fails_on_entry"

        base_keys = {self._key(p) for p in baseline.values()}
        base = os.path.basename(self.rel_target)
        candidates = {}
        for pid, p in failed.items():
            if self._key(p) in base_keys or os.path.basename(p["file"]) != base:
                continue
            if "invariant" in p["description"] or "R_OK" in p["description"] \
                    or "W_OK" in p["description"] or "assignable" in p["description"]:
                continue
            for loop_id, (first, last) in spans.items():
                if first < p["line"] <= last:
                    candidates[pid] = {**p, "loop_id": loop_id}
        return AgentAction.SUCCESS, None, candidates, None

    def generate(self) -> bool:
        start = time.time()
        deadline = start + self.time_budget
        os.makedirs(self.out_dir, exist_ok=True)

        make_results = self.run_make()
        if make_results.get("status") != Status.SUCCESS:
            logger.error("[ERROR] Initial make failed or timed out; cannot run invariant stage.")
            self.log_agent_result({"invariant_status": "baseline_failed"})
            return False
        baseline = self.failed_properties()
        shutil.copy(os.path.join(self.harness_dir, "build", f"{self.target_function}.goto"),
                    os.path.join(self.out_dir, "original.goto"))

        loops = self._target_loops(self.get_loop_details(self.get_loops_with_unwind_failures()))
        if not loops:
            logger.info("[INFO] No loops with unwind failures in the target file.")
            self.log_agent_result({"invariant_status": "no_loops", "loops": 0})
            return True

        system_prompt, user_prompt = self.prepare_prompt_inv(loops)
        tag = uuid.uuid4().hex[:4].upper()
        self.create_backup(tag)
        conversation, attempts = [], 0
        result = {"mode": self.mode, "loops": list(loops), "attempts": 0,
                  "proposals": None, "candidates": {}, "confirmed": {}}
        candidates, spans = {}, {}

        while user_prompt and attempts < self._max_attempts and time.time() < deadline:
            attempts += 1
            task_id = f"invariant-{self.mode}-{len(loops)}-loops"
            response, chat_data = self.llm.chat_llm(
                system_prompt, user_prompt, InvariantRefinerResponse,
                llm_tools=self.get_tools(), call_function=self.handle_tool_calls,
                conversation_history=conversation)
            error_tag, retry = None, None
            if not response or not response.proposals:
                error_tag, retry = "no_proposals", "Return at least one proposal, one per loop listed."
            else:
                proposals = [p for p in response.proposals if p.loop_id in loops]
                unknown = [p.loop_id for p in response.proposals if p.loop_id not in loops]
                if unknown or not proposals:
                    error_tag = "unknown_loop_id"
                    retry = f"Unknown loop ids {unknown}. Use only these loop ids: {list(loops)}."
                else:
                    self.restore_backup(tag)
                    err, spans = self.apply_proposals(proposals, loops)
                    if not err and self.mode == "contracts":
                        err = self.set_preunwind(set(p.loop_id for p in proposals))
                    if err:
                        error_tag, retry = "apply_failed", err
                    else:
                        result["proposals"] = [p.model_dump() for p in proposals]
                        t0 = time.time()
                        run = self.run_make()
                        result["verify_seconds"] = round(time.time() - t0, 1)
                        action, retry, candidates, error_tag = self.check_run(run, baseline, spans, loops)
                        if action == AgentAction.SKIP:
                            retry = None
            self.log_task_attempt(task_id, attempts, chat_data, error=error_tag)
            user_prompt = retry
            if error_tag is None:
                self.log_task_result(task_id, True, attempts)

        result["attempts"] = attempts
        result["candidates"] = candidates
        if candidates:
            result["confirmed"] = self.confirm(candidates, spans, deadline)
        result["elapsed_seconds"] = round(time.time() - start, 1)

        # Keep the evidence, then restore the proof for later stages.
        for name in (self.copy_name, os.path.basename(self.harness_file_path), "Makefile"):
            path = os.path.join(self.harness_dir, name)
            if os.path.exists(path):
                shutil.copy(path, os.path.join(self.out_dir, name))
        report = os.path.join(self.harness_dir, "build", "report")
        if os.path.exists(report):
            # viewer-trace.json can be hundreds of MB; confirmed alarms keep their traces in confirm_*.txt
            shutil.copytree(report, os.path.join(self.out_dir, "report"), dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("viewer-trace.json"))
        self.restore_backup(tag)
        self.discard_backup(tag)
        copy_path = os.path.join(self.harness_dir, self.copy_name)
        if os.path.exists(copy_path):
            os.remove(copy_path)

        with open(os.path.join(self.out_dir, "result.json"), "w") as f:
            json.dump(result, f, indent=2, default=str)
        self.log_agent_result({
            "invariant_mode": self.mode,
            "num_loops": len(loops),
            "num_candidates": len(candidates),
            "num_confirmed": sum(1 for c in result["confirmed"].values() if c.get("confirmed")),
            "elapsed_seconds": result["elapsed_seconds"],
        })
        self.save_status(f"invariant_{self.mode}")
        return True
