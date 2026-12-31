"""Prepares a CPython source tree for SPyC. Run once, before building:

    python3 prepare.py /path/to/cpython

1. Adds the hook: two #include lines in Python/ceval.c, next to the eval loop's own macros.
2. Regenerates Python/generated_cases.c.h with #line directives, so that gdb steps through the readable
   Python/bytecodes.c wherever a line comes from it.
3. Writes spyc_cases.json: opcode names, stack effects and where each micro-op is.
"""

import json
import re
import shutil
import sys
from io import StringIO
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANCHOR = '#include "ceval_macros.h"\n'
HOOK = '#include "spyc_hook.h"\n#include "spyc_hook.c"\n'
MARK = re.compile(r'/\*@(\d+)\*/')


def add_hook(source: Path) -> None:
    for name in ('spyc_hook.h', 'spyc_hook.c'):
        shutil.copy(HERE / name, source / 'Python' / name)
    ceval = source / 'Python/ceval.c'
    text = ceval.read_text()
    if HOOK in text:
        return
    if text.count(ANCHOR) != 1:
        sys.exit(f'{ceval}: expected exactly one {ANCHOR.strip()!r}. Is this the supported CPython version?')
    ceval.write_text(text.replace(ANCHOR, ANCHOR + HOOK))


def map_lines(marked: str, generated: Path, bytecodes: Path) -> str:
    """Turn the marks into #line directives. A line without a mark is the generator's own."""
    out = []
    depth = 0
    in_macro = False
    for number, line in enumerate(marked.split('\n'), 1):
        mark = MARK.search(line)
        line = MARK.sub('', line)
        # A directive cannot stand inside a macro's arguments or a continued line.
        if depth == 0 and not in_macro:
            where = (mark[1], bytecodes) if mark else (number, generated)
            out.append(f'#line {where[0]} "{where[1]}"')
        out.append(line)
        code = re.sub(r'"(\\.|[^"\\])*"|//.*', '', line)
        depth = max(0, depth + code.count('(') - code.count(')'))
        in_macro = line.endswith('\\')
    return '\n'.join(out)


def generate_cases(source: Path) -> None:
    sys.path.insert(0, str(source / 'Tools/cases_generator'))
    import cwriter
    import tier1_generator
    from analyzer import Uop, analyze_files

    original = cwriter.CWriter.set_position

    def set_position(self, token):  # type: ignore[no-untyped-def]
        starts_line = self.last_token is None or self.last_token.line < token.line
        original(self, token)
        if starts_line:
            self.out.write(f'/*@{token.line}*/')

    bytecodes = source / 'Python/bytecodes.c'
    generated = source / 'Python/generated_cases.c.h'
    analysis = analyze_files([str(bytecodes)])
    cwriter.CWriter.set_position = set_position
    marked = StringIO()
    tier1_generator.generate_tier1([str(bytecodes)], analysis, marked, False)
    # gdb shows the generator's own lines from this copy, whose line numbers have no directives in between.
    readable = source / 'Python/generated_cases_plain.c.h'
    readable.write_text(MARK.sub('', marked.getvalue()))
    generated.write_text(map_lines(marked.getvalue(), readable, bytecodes))

    cases = {}
    for name, instruction in analysis.instructions.items():
        family = instruction.family.name if instruction.family else None
        parts = []
        for part in instruction.parts:
            if isinstance(part, Uop):
                tokens = list(part.body.tokens())
                parts.append([part.name, tokens[0].line, tokens[-1].line])
        # A specialized form that pushes a Python frame shows no result of its own, so the generic form is asked.
        taken, pushed = effect(analysis.instructions.get(family, instruction))
        cases[name] = {
            'inputs': taken,
            'outputs': pushed,
            'parts': parts,
        }
    (source / 'spyc_cases.json').write_text(json.dumps(cases))


def effect(instruction):  # type: ignore[no-untyped-def]
    """The values an instruction takes from the stack and leaves on it, deepest first, as [name, size]."""
    taken: list[list[str]] = []
    pushed: list[list[str]] = []
    for part in instruction.parts:
        stack = getattr(part, 'stack', None)
        if stack is None:
            continue
        for item in reversed(stack.inputs):
            size = str(item.size or 1)
            if pushed:
                pushed.pop()
            else:
                taken.insert(0, [item.name, size])
        pushed.extend([item.name, str(item.size or 1)] for item in stack.outputs)
    return taken, pushed


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    tree = Path(sys.argv[1]).resolve()
    add_hook(tree)
    generate_cases(tree)
    print(f'{tree} is ready to build')
