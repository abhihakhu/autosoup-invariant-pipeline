#!/usr/bin/env python3
"""Arm E: derive per-loop unwind bounds from fixed-size arrays indexed inside loops.

Usage: auto_bound.py <goto> <source.c> <function> [macro=value ...]
For each loop of <function> (from `goto-instrument --show-loops`), finds writes
`arr[var++]` / `arr[var]` in the loop body where `arr` is declared in the function
with a constant size N, and proposes bound N + 2 (N in-bounds iterations, one
overflowing iteration, one for the exit check). Prints a CBMC --unwindset string.
"""
import re
import subprocess
import sys


def loops(goto, func):
    out = subprocess.run(["goto-instrument", "--show-loops", goto],
                         capture_output=True, text=True).stdout
    for m in re.finditer(r"Loop (\S+):\n\s+file (\S+) line (\d+) function (\S+)", out):
        if m.group(4) == func:
            yield m.group(1), m.group(2), int(m.group(3))


def body_end(lines, start):
    """Index of the line closing the loop body that opens at or after `start`."""
    depth, seen = 0, False
    for i in range(start, len(lines)):
        for ch in lines[i]:
            if ch == "{":
                depth, seen = depth + 1, True
            elif ch == "}":
                depth -= 1
                if seen and depth == 0:
                    return i
    return len(lines) - 1


def main():
    goto, src, func = sys.argv[1:4]
    macros = dict(a.split("=", 1) for a in sys.argv[4:])
    lines = open(src, errors="replace").read().split("\n")
    # array declarations of the form `type name[SIZE]` anywhere in the file
    decl = {}
    for ln in lines:
        for name, size in re.findall(r"\b(\w+)\s*\[\s*(\w+)\s*\]\s*[;,=]", ln):
            size = macros.get(size, size)
            if size.isdigit():
                decl[name] = int(size)
    sets = []
    for lid, _, line in loops(goto, func):
        end = body_end(lines, line - 1)
        body = "\n".join(lines[line - 1:end + 1])
        sizes = [decl[a] for a, _ in re.findall(r"\b(\w+)\s*\[\s*(\w+)\s*\+\+\s*\]", body) if a in decl]
        if sizes:
            sets.append(f"{lid}:{max(sizes) + 2}")
            print(f"# {lid} line {line}: indexed arrays sizes {sizes}", file=sys.stderr)
    print(",".join(sets))


if __name__ == "__main__":
    main()
