"""
Check that the vLLM endpoint supports what AutoSOUP needs before launching runs:
plain chat, tool calls, and structured (pydantic) output, through LiteLLM as AutoSOUP calls it.

Usage: HOSTED_VLLM_API_BASE=$(cat ~/autosoup-endpoint) python scholar/check_endpoint.py [model]
"""
import json
import os
import sys

import litellm
from pydantic import BaseModel

MODEL = "hosted_vllm/" + (sys.argv[1] if len(sys.argv) > 1 else "openai/gpt-oss-120b")


class Answer(BaseModel):
    invariant: str
    assigns: list[str]


def call(**kw):
    return litellm.completion(model=MODEL, drop_params=True,
                              reasoning_effort=os.getenv("AUTOSOUP_REASONING_EFFORT", "low"), **kw)


def wait_until_ready(base, timeout_s=1800):
    """The endpoint file is written when the job starts; vLLM answers only after the weights load."""
    import time
    import urllib.request
    deadline = time.time() + timeout_s
    while True:
        try:
            with urllib.request.urlopen(base.rstrip("/") + "/models", timeout=5) as resp:
                print("server ready:", json.loads(resp.read())["data"][0]["id"])
                return
        except Exception as e:
            if time.time() > deadline:
                sys.exit(f"vLLM at {base} not ready after {timeout_s}s ({e}); check the serve job log")
            print(f"waiting for vLLM ({type(e).__name__}) ...", flush=True)
            time.sleep(30)


def main():
    base = os.environ.get("HOSTED_VLLM_API_BASE", "").strip()
    if not base:
        sys.exit("HOSTED_VLLM_API_BASE is empty: ~/autosoup-endpoint does not exist yet. "
                 "Is serve_vllm.sbatch running? (squeue -u $USER)")
    print("endpoint:", base)
    wait_until_ready(base)
    r = call(messages=[{"role": "user", "content": "Reply with the single word: ready"}])
    print("1. chat:", r.choices[0].message.content.strip()[:80])

    tools = [{"type": "function", "function": {
        "name": "run_bash_command", "description": "Run a shell command",
        "parameters": {"type": "object", "properties": {"cmd": {"type": "string"}},
                       "required": ["cmd"]}}}]
    r = call(messages=[{"role": "user", "content": "List the files in /tmp using the tool."}],
             tools=tools, tool_choice="auto")
    calls = r.choices[0].message.tool_calls or []
    print("2. tool call:", [(c.function.name, c.function.arguments) for c in calls] or "NONE")

    r = call(messages=[{"role": "user", "content":
                        "For `while (n >= 2) { x = pull(buf); d[i++] = x; n -= 2; }` give a loop "
                        "invariant and the assigns list."}],
             response_format=Answer)
    parsed = Answer.model_validate(json.loads(r.choices[0].message.content))
    print("3. structured output:", parsed)
    ok = bool(calls)
    print("OK" if ok else "Tool calling did not work; check --tool-call-parser.")


if __name__ == "__main__":
    main()
