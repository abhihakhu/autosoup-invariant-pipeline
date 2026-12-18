"""
Run the InvariantRefiner stage locally with a real Claude model proposing the invariants.

Same harness and mechanics as smoke_invariant.py, but FixedLLM is replaced by ClaudeLLM,
which calls the Anthropic API. The model may use the stage's search tools, restricted
here to read-only commands because they run on the host, not in a container.

Needs ANTHROPIC_API_KEY in the environment (never written to disk).

Usage (from pipeline/):
  python tests/llm_invariant.py <harness_dir> <root_dir> <target_file> <function> [mode] [model]
"""
import argparse
import json
import os
import re
import shlex
import sys
import time

import anthropic

sys.path.insert(0, "src")
sys.path.insert(0, os.path.dirname(__file__))

from smoke_invariant import LocalContainer  # noqa: E402

READ_ONLY = {"grep", "egrep", "rg", "cat", "sed", "head", "tail", "find", "ls", "wc",
             "cscope", "awk", "sort", "uniq", "cut", "nl", "file"}


def is_read_only(cmd):
    """Allow pipelines of read-only tools only; no redirection, chaining or substitution."""
    if re.search(r"[;&`>]|\$\(|<\(", cmd):
        return False
    for stage in cmd.split("|"):
        try:
            words = shlex.split(stage)
        except ValueError:
            return False
        if not words or os.path.basename(words[0]) not in READ_ONLY:
            return False
        if words[0] == "sed" and any(w == "-i" or w.startswith("-i") for w in words[1:]):
            return False
        if words[0] == "find" and any(w in ("-exec", "-execdir", "-delete", "-ok") for w in words):
            return False
        if words[0] == "awk" and re.search(r"system|>|\|", " ".join(words[1:])):
            return False
    return True


def to_anthropic_tool(t):
    return {"name": t["name"], "description": t.get("description", ""),
            "input_schema": t["parameters"], "strict": True}


class ClaudeLLM:
    max_input_tokens = 200000

    def __init__(self, model, log_path):
        self.client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
        self.model = model
        self.log_path = log_path

    def _log(self, rec):
        with open(self.log_path, "a") as f:
            f.write(json.dumps(rec) + "\n")

    def chat_llm(self, system, user, output_format, llm_tools=None, call_function=None,
                 conversation_history=None):
        history = conversation_history if conversation_history is not None else []
        history.append({"role": "user", "content": user})
        tools = [to_anthropic_tool(t) for t in (llm_tools or [])]
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
        tool_calls = 0
        for _ in range(40):
            resp = self.client.beta.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=history,
                tools=tools,
                output_format=output_format,
                thinking={"type": "adaptive"},
                output_config={"effort": "high"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            for k in usage:
                usage[k] += getattr(resp.usage, k, 0) or 0
            history.append({"role": "assistant", "content": resp.content})
            if resp.stop_reason == "refusal":
                self._log({"event": "refusal", "details": str(resp.stop_details)})
                return None, {"model_name": self.model, "refusal": True, "token_usage": usage}
            uses = [b for b in resp.content if b.type == "tool_use"]
            if resp.stop_reason == "tool_use" and uses:
                results = []
                for b in uses:
                    tool_calls += 1
                    cmd = b.input.get("cmd") or b.input.get("command") or ""
                    if b.name in ("run_bash_command", "run_cscope_command") and not is_read_only(cmd):
                        out, err = "Refused: only read-only search commands are allowed here.", True
                    else:
                        try:
                            out, err = str(call_function(b.name, json.dumps(b.input)))[:20000], False
                        except Exception as e:  # report the failure to the model, keep going
                            out, err = f"Tool error: {e}", True
                    self._log({"event": "tool", "name": b.name, "cmd": cmd, "refused": err and out.startswith("Refused")})
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": out, "is_error": err})
                history.append({"role": "user", "content": results})
                continue
            parsed = resp.parsed_output
            self._log({"event": "answer", "model": resp.model, "stop_reason": resp.stop_reason,
                       "tool_calls": tool_calls, "usage": usage,
                       "proposals": [p.model_dump() for p in parsed.proposals] if parsed else None,
                       "analysis": parsed.analysis if parsed else None})
            return parsed, {"model_name": resp.model, "function_call_count": tool_calls, "token_usage": usage}
        return None, {"model_name": self.model, "error": "too many tool turns", "token_usage": usage}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("harness_dir")
    ap.add_argument("root_dir")
    ap.add_argument("target_file")
    ap.add_argument("function")
    ap.add_argument("mode", nargs="?", default="rewrite")
    ap.add_argument("model", nargs="?", default="claude-opus-5-5")
    ap.add_argument("--budget", type=int, default=1800)
    a = ap.parse_args()

    args = argparse.Namespace(
        root_dir=a.root_dir, harness_path=a.harness_dir, target_function_name=a.function,
        target_file_path=a.target_file, metrics_file=os.path.join(a.harness_dir, "llm_metrics.jsonl"),
        llm_model="hosted_vllm/unused", invariant_time_budget=a.budget)
    from invariant_refiner.invariant_refiner import InvariantRefiner
    agent = InvariantRefiner(args, LocalContainer(), mode=a.mode)
    agent.llm = ClaudeLLM(a.model, os.path.join(a.harness_dir, "llm_calls.jsonl"))
    t0 = time.time()
    ok = agent.generate()
    print("generate() ->", ok, f"in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
