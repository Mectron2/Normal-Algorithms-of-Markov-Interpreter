from __future__ import annotations

import re
import sys
import argparse
from collections import deque
from dataclasses import dataclass
from typing import List, Set, Tuple

DEFINE_RE = re.compile(r"^#define\s+([^,\s]+(?:\s*,\s*[^,\s]+)*)$")
INPUT_RE  = re.compile(r"^#input\s+(\S+)$")
RULE_RE   = re.compile(r"^\s*([^>\r\n]+?)\s*->(\.)?\s*([^>\r\n]+?)\s*$")

@dataclass
class Rule:
    lhs: str
    rhs: str
    terminal: bool
    index: int
    line_no: int

    def __str__(self) -> str:
        return f"Rule {self.index} (line {self.line_no}): {self.lhs} ->{'.' if self.terminal else ''} {self.rhs}"
    
class Breakpoint:
    pass

def err(msg: str) -> None:
    print(f"[ERROR]: {msg}", file=sys.stderr)

def debug_pause(enabled: bool, force=False) -> None:
    if enabled or force:
        try:
            input("— Press [ENTER] to continue…")
        except KeyboardInterrupt:
            print()
            sys.exit(1)

def parse_rule(line: str, rule_index: int, line_no: int) -> Tuple[str, str, bool] | None:
    m = RULE_RE.match(line)
    if not m and line != "breakpoint":
        err(f"Invalid rule format {line!r} at rule {rule_index} (line {line_no})")
        return None
    if line == "breakpoint":
        return Breakpoint()
    old_sym, dot, new_sym = m.group(1), m.group(2), m.group(3)
    return old_sym, new_sym, (dot == ".")

def format_rule(lhs: str, rhs: str, terminal: bool) -> str:
    return f"{lhs} ->{'.' if terminal else ''} {rhs}"

def check_word_over_alphabet(word: str, alphabet: Set[str], *, line_no: int | None = None) -> bool:
    if "" in alphabet:
        if line_no is not None:
            err(f"Alphabet cannot contain the empty string at line {line_no}")
        else:
            err("Alphabet cannot contain the empty string")
        return False
    
    by_first = {}
    for s in alphabet:
        by_first.setdefault(s[0], []).append(s)

    i, n = 0, len(word)
    while i < n:
        cands = [s for s in by_first.get(word[i], []) if word.startswith(s, i)]
        if not cands:
            pos_info = f" at position {i}" if n else ""
            err(f"Input contains symbols not in alphabet{pos_info}")
            return False
        if len(cands) > 1:
            err(f"Ambiguous symbol at position {i} in word {word!r}: {cands}")
            return False
        i += len(cands[0])

    return True

def apply_once(text: str, lhs: str, rhs: str) -> Tuple[str, bool]:
    if rhs == 'lambda':
        rhs = ''
    if lhs == 'lambda':
        return rhs + text, True

    i = text.find(lhs)
    if i == -1:
        return text, False
    return text[:i] + rhs + text[i+len(lhs):], True

def load_and_run(path: str, verbose: bool = False, debug: bool = False, trace_depth: int = 5) -> int:
    try:
        with open(path, 'r', encoding='utf-8') as f:
            lines = [ln.rstrip('\n') for ln in f]
    except OSError as e:
        err(f"Cannot open file {path!r}: {e}")
        return 1

    if len(lines) < 3:
        err("File is too short (expect #define, #input, and rules section)")
        return 1

    line1 = lines[0].strip()
    m = DEFINE_RE.match(line1)
    if not m:
        err(f"Unexpected token on line 1 -> {lines[0]!r}. Expected: #define <symbols>")
        return 1
    alphabet = [s.strip() for s in m.group(1).split(',')] + ['lambda']
    alphabet_set = set(alphabet)

    line2 = lines[1].strip()
    m = INPUT_RE.match(line2)
    if not m:
        err(f"Unexpected token on line 2 -> {lines[1]!r}. Expected: #input <word>")
        return 1
    w = m.group(1)

    if not check_word_over_alphabet(w, alphabet_set, line_no=2):
        return 1

    split_idx = None
    for i, ln in enumerate(lines):
        if ln.strip() == '--- START ---':
            split_idx = i + 1
            break
    if split_idx is None:
        err("Rules separator '--- START ---' not found")
        return 1

    rules: List[Rule] = []
    terminal_seen_at: Rule | None = None
    for i, raw in enumerate(lines[split_idx:], start=split_idx + 1):
        line = raw.strip()
        if not line or line.startswith('//'):
            continue

        idx = len(rules) + 1
        parsed = parse_rule(line, idx, i)
        if not parsed:
            return 1
        
        if isinstance(parsed, Breakpoint):
            if verbose or debug:
                print(f"[rule {idx} line {i}] breakpoint")
            rules.append(parsed)
            continue

        lhs, rhs, terminal = parsed

        if not check_word_over_alphabet(lhs, alphabet_set, line_no=i):
            err(f"LHS uses undefined symbol(s): {lhs!r} at rule {idx} (line {i})")
            return 1
        if not check_word_over_alphabet(rhs, alphabet_set, line_no=i):
            err(f"RHS uses undefined symbol(s): {rhs!r} at rule {idx} (line {i})")
            return 1

        r = Rule(lhs, rhs, terminal, idx, i)
        rules.append(r)

        if terminal:
            if terminal_seen_at is not None:
                err(f"Only one rule may be terminal; got another at rule {idx} (line {i}). "
                    f"First terminal was rule {terminal_seen_at.index} (line {terminal_seen_at.line_no}).")
                return 1
            terminal_seen_at = r

        if verbose:
            print(f"[rule {idx} line {i}] {format_rule(lhs, rhs, terminal)}")

    if not rules:
        err("No rules found after '--- START ---'")
        return 1

    if terminal_seen_at is not None and terminal_seen_at.index != len(rules):
        last = rules[-1]
        err(f"Regular rules cannot follow a terminal rule. "
            f"Terminal is rule {terminal_seen_at.index} (line {terminal_seen_at.line_no}), "
            f"but last is rule {last.index} (line {last.line_no}) -> {format_rule(last.lhs, last.rhs, last.terminal)}")
        return 1

    if verbose:
        print("Defined symbols:", alphabet)
        print("Input:", w)

    halt = False
    step = 0
    stack = deque(maxlen=trace_depth if trace_depth > 0 else None)
    while True:
        applied = False
        for r in rules:
            if isinstance(r, Breakpoint):
                print(f"[BREAKPOINT] at step {step}, word={w!r}")
                print("—" * 29 + " STACKTRACE " + "—" * 29)
                for call in list(stack)[::-1]:
                    print(f"(Step {call[0]}, {call[1]}, {call[2]})")
                if trace_depth and len(stack) == trace_depth:
                    print(f"... (stack truncated to last {trace_depth} entries)")

                debug_pause(debug, True)
                continue

            new_w, ok = apply_once(w, r.lhs, r.rhs)
            if not ok:
                continue
            step += 1
            w = new_w
            applied = True
            stack.append((step, r, w))
            if verbose or debug:
                print("—" * 70)
                print(f"[step {step}] rule {r.index} (line {r.line_no}): {format_rule(r.lhs, r.rhs, r.terminal)}  =>  {w}")
                print("—" * 29 + " STACKTRACE " + "—" * 29)
                for call in list(stack)[::-1]:
                    print(f"(Step {call[0]}, {call[1]}, {call[2]})")
                if trace_depth and len(stack) == trace_depth:
                    print(f"... (stack truncated to last {trace_depth} entries)")

            if debug:
                debug_pause(True)
            if r.terminal:
                halt = True
            break
        if halt or not applied:
            break

    print(w)
    return 0

def build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Normal Algorithms of Markov interpreter."
    )
    p.add_argument("file", metavar="FILE", help="Path to the .mrk file")
    p.add_argument("--verbose", action="store_true", help="Verbose output (alphabet, input, rules, steps)")
    p.add_argument("--debug",   action="store_true", help="Step-by-step mode (like --verbose, but with pauses)")
    p.add_argument("--trace-depth", type=int, default=5, help="Maximum depth of the stack trace. 0 for infinite. Default is 5.")
    return p

def main(argv: List[str] | None = None) -> None:
    ap = build_argparser()
    args = ap.parse_args(argv)
    rc = load_and_run(args.file, verbose=(args.verbose or args.debug), debug=args.debug, trace_depth=args.trace_depth)
    if rc != 0:
        print(f"[EXIT CODE]: {rc}")
    sys.exit(rc)

if __name__ == "__main__":
    main()
