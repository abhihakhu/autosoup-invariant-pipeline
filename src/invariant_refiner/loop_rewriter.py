"""
Loop rewriter for the invariant refiner.

Given a C source file, the line of a loop (as reported by CBMC's viewer-loop.json),
an invariant and an assigns list, produces a copy of the file in one of two modes:

  contracts: annotate the loop with __CPROVER_assigns / __CPROVER_loop_invariant
             (to be applied by goto-instrument --apply-loop-contracts).
  rewrite:   replace the loop with its one-step inductive abstraction:
                 assert(INV)                      -- invariant holds on entry
                 havoc(assigns); assume(INV);     -- arbitrary iteration
                 if (COND) { BODY; assert(INV); assume(0); }   -- preserved
             so CBMC explores a single symbolic iteration instead of unwinding.

All edits stay on the lines they replace and the copy starts with a #line directive
naming the original file, so CBMC properties keep their original file and line.
"""

import re
from dataclasses import dataclass
from typing import Optional


@dataclass
class Token:
    text: str
    start: int  # offset in source
    end: int


_TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<comment>/\*.*?\*/|//[^\n]*)
  | (?P<pp>\#(?:\\\n|[^\n])*)
  | (?P<str>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')
  | (?P<word>[A-Za-z_]\w*)
  | (?P<num>\.?\d[\w.]*)
  | (?P<punct>->|\+\+|--|<<=|>>=|<<|>>|<=|>=|==|!=|&&|\|\||[-+*/%&|^]=|.)
    """,
    re.VERBOSE | re.DOTALL | re.MULTILINE,
)

LOOP_KEYWORDS = ("while", "for", "do")


def tokenize(src: str) -> list[Token]:
    """Tokens of C source, skipping whitespace, comments and preprocessor lines."""
    toks = []
    for m in _TOKEN_RE.finditer(src):
        kind = m.lastgroup
        if kind == "pp" and src[src.rfind("\n", 0, m.start()) + 1:m.start()].strip():
            raise ValueError(f"stray '#' at offset {m.start()}")
        if kind in ("ws", "comment", "pp"):
            continue
        toks.append(Token(m.group(), m.start(), m.end()))
    return toks


def line_of(src: str, offset: int) -> int:
    return src.count("\n", 0, offset) + 1


def match_close(toks: list[Token], i: int) -> int:
    """Index of the token closing the bracket at toks[i]."""
    pairs = {"(": ")", "{": "}", "[": "]"}
    open_, close = toks[i].text, pairs[toks[i].text]
    depth = 0
    for j in range(i, len(toks)):
        if toks[j].text == open_:
            depth += 1
        elif toks[j].text == close:
            depth -= 1
            if depth == 0:
                return j
    raise ValueError(f"unbalanced {open_} at offset {toks[i].start}")


def statement_end(toks: list[Token], i: int) -> int:
    """Index of the last token of the statement starting at toks[i]."""
    t = toks[i].text
    if t == "{":
        return match_close(toks, i)
    if t in ("while", "for", "switch") or t == "if":
        j = match_close(toks, i + 1)
        end = statement_end(toks, j + 1)
        if t == "if" and end + 1 < len(toks) and toks[end + 1].text == "else":
            end = statement_end(toks, end + 2)
        return end
    if t == "do":
        body_end = statement_end(toks, i + 1)
        # do BODY while ( C ) ;
        j = match_close(toks, body_end + 2)
        return j + 1
    depth = 0
    for j in range(i, len(toks)):
        if toks[j].text in "([{":
            depth += 1
        elif toks[j].text in ")]}":
            depth -= 1
        elif toks[j].text == ";" and depth == 0:
            return j
    raise ValueError("statement without terminating ';'")


@dataclass
class Loop:
    kind: str           # while | for | do
    kw: int             # token index of the keyword
    head_open: int      # '(' of the header (for 'do': '(' after the trailing while)
    head_close: int
    body_start: int
    body_end: int


def find_loop(src: str, toks: list[Token], line: int) -> Loop:
    """The loop whose keyword is on `line` (or, failing that, the nearest one above it)."""
    candidates = []
    for i, t in enumerate(toks):
        if t.text not in LOOP_KEYWORDS:
            continue
        ln = line_of(src, t.start)
        if ln > line:
            break
        candidates.append((ln, i))
    # Prefer an exact line match; a 'while' that closes a do-loop is not a loop head.
    for ln, i in reversed(candidates):
        loop = _loop_at(toks, i)
        if loop and ln == line:
            return loop
    for ln, i in reversed(candidates):
        loop = _loop_at(toks, i)
        if loop:
            return loop
    raise ValueError(f"no loop found at line {line}")


def _loop_at(toks: list[Token], i: int) -> Optional[Loop]:
    kw = toks[i].text
    if kw == "do":
        body_end = statement_end(toks, i + 1)
        if toks[body_end + 1].text != "while":
            return None
        ho = body_end + 2
        return Loop("do", i, ho, match_close(toks, ho), i + 1, body_end)
    if i + 1 >= len(toks) or toks[i + 1].text != "(":
        return None
    # A 'while' directly after a '}' that closes a do-body is the tail of a do-loop.
    hc = match_close(toks, i + 1)
    if kw == "while" and hc + 1 < len(toks) and toks[hc + 1].text == ";":
        return None
    return Loop(kw, i, i + 1, hc, hc + 1, statement_end(toks, hc + 1))


def _split_for_header(src: str, toks: list[Token], loop: Loop) -> tuple[str, str, str]:
    """(init, cond, step) source text of a for-header."""
    depth, parts, last = 0, [], toks[loop.head_open].end
    for j in range(loop.head_open + 1, loop.head_close):
        t = toks[j].text
        if t in "([{":
            depth += 1
        elif t in ")]}":
            depth -= 1
        elif t == ";" and depth == 0:
            parts.append(src[last:toks[j].start])
            last = toks[j].end
    parts.append(src[last:toks[loop.head_close].start])
    init, cond, step = (p.strip() for p in parts)
    return init, cond or "1", step


def _flatten(text: str) -> str:
    """Collapse to one line so inserted code does not shift line numbers."""
    return " ".join(text.split())


def havoc_stmt(target: str, n: int) -> str:
    """Statement havocking one assigns-list entry."""
    m = re.fullmatch(r"\s*__CPROVER_object_whole\s*\((.*)\)\s*", target, re.DOTALL)
    if m:
        return f"__CPROVER_havoc_object({m.group(1).strip()});"
    m = re.fullmatch(r"\s*__CPROVER_object_from\s*\((.*)\)\s*", target, re.DOTALL)
    if m:
        return f"__CPROVER_havoc_object({m.group(1).strip()});"
    return f"{{ __typeof__({target}) __inv_h{n}; {target} = __inv_h{n}; }}"


def _redirect_jumps(src: str, toks: list[Token], loop: Loop, cont: str, brk: str) -> list[tuple[int, int, str]]:
    """Edits turning this loop's own continue/break into gotos (nested loops/switches untouched)."""
    edits = []
    loops, switches = 0, 0
    stack = []  # (kind, end_index) of nested constructs
    first = loop.body_start
    last = loop.body_end if loop.kind != "do" else loop.body_end
    j = first
    while j <= last:
        while stack and j > stack[-1][1]:
            kind, _ = stack.pop()
            if kind == "loop":
                loops -= 1
            else:
                switches -= 1
        t = toks[j].text
        if t in LOOP_KEYWORDS and j != loop.kw:
            sub = _loop_at(toks, j)
            if sub:
                stack.append(("loop", sub.body_end if sub.kind != "do" else sub.head_close + 1))
                loops += 1
        elif t == "switch":
            stack.append(("switch", statement_end(toks, j)))
            switches += 1
        elif t == "continue" and loops == 0:
            edits.append((toks[j].start, toks[j].end, f"goto {cont}"))
        elif t == "break" and loops == 0 and switches == 0:
            edits.append((toks[j].start, toks[j].end, f"goto {brk}"))
        j += 1
    return edits


def apply_edits(src: str, edits: list[tuple[int, int, str]]) -> str:
    for start, end, text in sorted(edits, reverse=True):
        src = src[:start] + text + src[end:]
    return src


def annotate_contract(src: str, line: int, invariant: str, assigns: list[str],
                      decreases: Optional[str] = None) -> str:
    """Insert CBMC loop-contract clauses after the loop header at `line`."""
    toks = tokenize(src)
    loop = find_loop(src, toks, line)
    clauses = ""
    if assigns:
        clauses += f" __CPROVER_assigns({_flatten(', '.join(assigns))})"
    clauses += f" __CPROVER_loop_invariant({_flatten(invariant)})"
    if decreases:
        clauses += f" __CPROVER_decreases({_flatten(decreases)})"
    pos = toks[loop.head_close].end
    if loop.kind == "do":
        # do BODY while (C) CLAUSES ;
        return src[:pos] + clauses + src[pos:]
    return src[:pos] + clauses + src[pos:]


def rewrite_loop(src: str, line: int, invariant: str, assigns: list[str], tag: str = "0") -> str:
    """Replace the loop at `line` by its one-step inductive abstraction."""
    toks = tokenize(src)
    loop = find_loop(src, toks, line)
    inv = _flatten(invariant)
    cont, brk = f"__inv_cont_{tag}", f"__inv_brk_{tag}"
    havoc = " ".join(havoc_stmt(a, k) for k, a in enumerate(assigns))
    edits = _redirect_jumps(src, toks, loop, cont, brk)

    body_s, body_e = toks[loop.body_start], toks[loop.body_end]
    kw = toks[loop.kw]
    pre = (f'__CPROVER_assert({inv}, "loop invariant holds on entry ({tag})"); '
           f"{havoc} __CPROVER_assume({inv});")
    post_assert = f'__CPROVER_assert({inv}, "loop invariant preserved ({tag})"); __CPROVER_assume(0);'

    if loop.kind in ("while", "for"):
        if loop.kind == "while":
            init, cond, step = "", _flatten(src[toks[loop.head_open].end:toks[loop.head_close].start]), ""
        else:
            init, cond, step = (_flatten(p) for p in _split_for_header(src, toks, loop))
        # header: 'while (C)' -> '{ INIT; PRE if (C)'
        head = "{ " + (init + "; " if init else "") + pre + f" if ({cond})"
        edits.append((kw.start, toks[loop.head_close].end, head))
        # body: '{ ... }' -> '{ ... cont: ; STEP; POST }'  then ' brk: ; }'
        tail = f" {cont}: ; " + (step + "; " if step else "") + post_assert
        if body_s.text == "{":
            edits.append((body_e.start, body_e.end, tail + " } " + f"{brk}: ; }}"))
        else:
            edits.append((body_s.start, body_s.start, "{ "))
            edits.append((body_e.end, body_e.end, tail + " } " + f"{brk}: ; }}"))
    else:  # do BODY while (C);
        cond = _flatten(src[toks[loop.head_open].end:toks[loop.head_close].start])
        edits.append((kw.start, kw.end, "{ " + pre + " "))
        tail = f" {cont}: ; if ({cond}) {{ {post_assert} }} {brk}: ; }}"
        # replace 'while ( C ) ;' after the body
        semi = loop.head_close + 1
        edits.append((toks[loop.body_end + 1].start, toks[semi].end, tail))
    return apply_edits(src, edits)


def make_copy(src: str, original_path: str) -> str:
    """Prefix so CBMC attributes every line of the copy to the original file."""
    return f'#line 1 "{original_path}"\n' + src


def loop_span(src: str, line: int) -> tuple[int, int]:
    """(first, last) source line of the loop at `line`, including its body."""
    toks = tokenize(src)
    loop = find_loop(src, toks, line)
    last = loop.head_close + 1 if loop.kind == "do" else loop.body_end
    return line_of(src, toks[loop.kw].start), line_of(src, toks[last].start)
