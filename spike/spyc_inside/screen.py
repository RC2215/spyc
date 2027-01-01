"""
Draws one screen. Only text in, text out: no gdb here.

The marks are ASCII, because a console font can lack any other arrow. `>>` is in the logo's colors.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field, replace
from functools import cache
from itertools import groupby

# Colors by number and not by name (31, 1;33), because each terminal draws the names in colors of its own.
# The two of the logo are exact. A terminal that does not know exact colors stays with the near one before it.
YELLOW = '38;5;221m\033[38;2;253;207;68;1'
BLUE = '38;5;32m\033[38;2;53;121;185;1'
COLORS = {
    'title': BLUE,
    'line': '38;5;75',  # lighter, because a thin line looks darker than a letter
    'mark': BLUE,
    'now': YELLOW,
    'name': '1',
    'dim': '38;5;245',
    'used': '38;5;203',
    'new': '38;5;77',
    'message': '1;38;5;176',
    'error': '1;38;5;203',
}
NAME, SLOGAN = 'SPyC', 'More than Python, less than C.'
# Two dots of the logo make one half-block character. B is blue and Y is yellow.
DOTS = """\
..........BBBB..........
........BBBBBBBB........
......BBBBBBBBBBBB......
....BBBBBB....BBBBBB....
..BBBBBB........BBBBBB..
BBBBBB....BBBB....BBBBBB
BBBBBB..BBBBBBBB..BBBBBB
..BBBBBBBBBBBBBBBBBBBB..
....BBBBBB....BBBBBB....
YYYY..BB........BB..YYYY
YYYYYY............YYYYYY
..YYYYYY........YYYYYY..
....YYYYYY....YYYYYY....
......YYYYYYYYYYYY......
........YYYYYYYY........
..........YYYY..........""".split('\n')
SLASHES = (('mark', r'  /\  '), ('mark', r' //\\ '), ('now', r' \\// '), ('now', r'  \/  '))
MOST_LOCALS = 50  # the reader gives one more when there are others
KEYS = {
    'python': 'pn next line · po step over calls · pf finish function · bn bytecode (at CALL, cdv enters library and C functions)'
    ' · pb N break · pc continue',
    'bytecode': 'bn next instruction · cdv into {dive} · cn its C line by line · pn next Python line',
    'c': 'cn next C line · cdv into {dive} · cr back up to bytecode · bn next instruction · pn next Python line',
}


@dataclass
class Source:
    """
    Some lines of a file around the current one.

    :param language: Python or C.
    :param name: The function or instruction that the lines belong to.
    :param place: The file and the current line.
    :param lines: The whole file.
    :param now: The current line, 1-based.
    :param first: The first line that belongs to the pane.
    :param last: The last one.
    """

    language: str
    name: str
    place: str
    lines: list[str]
    now: int
    first: int = 1
    last: int = 0


@dataclass
class View:
    level: str
    logo: str = ''  # blocks or slashes
    python: Source | None = None
    locals: list[tuple[str, str]] = field(default_factory=list)
    ops: list[tuple[bool, str, str, str]] = field(default_factory=list)
    explain: str = ''
    callee: list[str] = field(default_factory=list)
    dive: str = ''  # where cdv goes
    skip: str = ''  # where cdv skip goes
    c: Source | None = None
    c_locals: list[tuple[str, str]] = field(default_factory=list)
    values: list[tuple[str, str, str, str, str]] = field(default_factory=list)
    stack: list[tuple[str, str, str]] = field(default_factory=list)
    output: list[str] = field(default_factory=list)
    message: str = ''


class Painter:
    """
    :param color: Whether to use colors.
    :param width: The terminal's width.
    :param height: The terminal's height, or 0 for no limit.
    """

    def __init__(self, color: bool, width: int, height: int = 0) -> None:
        self.color = color
        self.width = width
        self.height = height

    def paint(self, kind: str, text: str) -> str:
        return f'\033[{COLORS[kind]}m{text}\033[0m' if self.color and text else text

    def current(self, text: str) -> str:
        """The line or instruction that runs next."""
        return self.paint('mark', '>') + self.paint('now', f'>{text}')

    def cut(self, text: str, width: int | None = None) -> str:
        width = width or self.width
        text = text.expandtabs(4)
        return text if len(text) <= width else text[: max(1, width - 3)] + '...'

    def title(self, text: str, name: str = '', place: str = '') -> str:
        """The line above a window. The name of a function stands out in it."""
        before = f'{text} · ' if name else text
        text = self.cut(f'{before}{name} · {place}' if name else text, self.width - 4)
        start, end = len(before), len(before) + len(name)
        shown = self.paint('title', text[:start]) + self.paint('now', text[start:end]) + self.paint('title', text[end:])
        rest = '─' * max(0, self.width - len(text) - 4)
        return f'{self.paint("line", "──")} {shown} {self.paint("line", rest)}'

    def wrap(self, text: str) -> list[str]:
        return [self.paint('dim', line) for line in textwrap.wrap(text, self.width - 2)]

    def source(self, source: Source, rows: int) -> list[str]:
        last = min(source.last or len(source.lines), len(source.lines))
        first = max(source.first, min(source.now - rows // 2, last - rows + 1))
        out = [self.title(source.language, source.name, source.place)]
        for number in range(first, min(first + rows, last + 1)):
            text = self.cut(source.lines[number - 1], self.width - 9)
            if number == source.now:
                out.append(self.current(f'{number:5}  {text}'))
            else:
                out.append(f'  {number:5}  {self.highlight(text, source.language)}')
        return out

    @cache
    def highlight(self, text: str, language: str) -> str:
        if not self.color:
            return text
        try:
            from pygments import highlight
            from pygments.lexers import CLexer, PythonLexer
        except ImportError:
            return text
        lexer = (PythonLexer if language == 'Python' else CLexer)(stripnl=False, ensurenl=False)
        return highlight(text, lexer, code_colors()).rstrip('\n')

    def variables(self, title: str, pairs: list[tuple[str, str]], limit: int) -> list[str]:
        """A window with one variable in each line."""
        if not pairs or not limit:
            return []
        width = min(24, max(len(name) for name, _ in pairs[:limit]))
        rows = [self.cut(f'  {name:{width}} = {text}') for name, text in pairs]
        return [self.title(title), *self.first(rows, limit, len(pairs) > MOST_LOCALS, ': vars shows all')]

    def first(self, rows: list[str], limit: int, others: bool = False, hint: str = '') -> list[str]:
        """
        The first rows, and how many come after them.

        :param others: Whether the last row only says that there are more.
        :param hint: How to see them.
        """
        if len(rows) <= limit + 1:
            return rows
        more = f'{len(rows) - limit - 1}+' if others else len(rows) - limit
        return [*rows[:limit], self.paint('dim', f'  and {more} more{hint}')]

    def draw(self, view: View) -> str:
        """The screen at its full size, or with smaller windows until it fits the terminal, then with a smaller logo."""
        sizes = [
            (7, 12, 15, 6, 12),
            (5, 9, 11, 5, 8),
            (3, 7, 9, 4, 6),
            (3, 5, 7, 3, 4),
            (3, 5, 5, 2, 3),
            (1, 3, 5, 2, 2),
            (1, 1, 3, 1, 1),
        ]
        for size in sizes:
            lines = self.lines(view, *size)
            if not self.height or len(lines) <= self.height - 2:
                return '\n'.join(lines)
        if view.logo:
            return self.draw(replace(view, logo='slashes' if view.logo == 'blocks' else ''))
        return '\n'.join(lines)

    def logo(self, kind: str) -> list[str]:
        """The logo, with the name and the slogan beside its middle."""
        if kind == 'blocks':
            rows = [self.half_blocks(*pair) for pair in zip(DOTS[::2], DOTS[1::2], strict=True)]
        else:
            rows = [self.paint(*half) for half in SLASHES]
        middle = len(rows) // 2
        rows[middle - 1] += '   ' + self.paint('name', NAME)
        rows[middle] += '   ' + self.paint('dim', SLOGAN)
        return rows

    def half_blocks(self, upper: str, lower: str) -> str:
        """One row of characters for two rows of dots. No character here needs both colors."""
        out = ''
        for color, cells in groupby(zip(upper, lower, strict=True), max):  # a color is more than a dot
            text = ''.join(' ▄▀█'[2 * (up != '.') + (low != '.')] for up, low in cells)
            out += text if color == '.' else self.paint('mark' if color == 'B' else 'now', text)
        return out

    def lines(self, view: View, python_rows: int, op_rows: int, c_rows: int, short: int, variables: int) -> list[str]:
        out: list[str] = []
        if view.logo:
            out += self.logo(view.logo)
        if view.python:
            out += self.source(view.python, python_rows if view.level != 'c' else min(python_rows, 3))
            # Beside C code the C variables matter more, and on a small terminal there is no room for both.
            out += self.variables('Locals', view.locals, variables if view.level != 'c' else variables // 3)
        if view.ops and view.level != 'python':
            out += [self.title('Bytecode'), *self.bytecode(view, op_rows)]
        if view.c:
            out += self.source(view.c, c_rows)
            out += self.variables('C locals', view.c_locals, variables)
        if view.values and view.level != 'python':
            out += [self.title('Value stack, top first'), *self.value_rows(view.values, short + 2)]
        if view.stack:
            out.append(self.title('Call stack, newest first'))
            out += self.first([self.cut(f'  {kind:2}  {name:34} {place}') for kind, name, place in view.stack], short)
        if view.output:
            out += [self.title('Output'), *(self.cut(line) for line in view.output[-short:])]
        out.append('')
        if view.message:
            out += [self.paint('message', self.cut(view.message))]
        if view.level in KEYS:
            skip = f' · cdv skip to {view.skip}' if view.skip else ''
            out += self.wrap(KEYS[view.level].format(dive=view.dive) + skip + ' · Enter repeats · help · q quits')
        return out

    def bytecode(self, view: View, rows: int) -> list[str]:
        at = next(i for i, op in enumerate(view.ops) if op[0])
        # On a small terminal the room goes to the C code.
        brief = view.level == 'c' and rows < 7
        if view.level == 'c':
            rows = 1
        first = max(0, min(at - rows // 2, len(view.ops) - rows))
        out = []
        for current, name, argument, note in view.ops[first : first + rows]:
            text = self.cut(f' {name:28} {argument:24} {note}'.rstrip(), self.width - 2)
            out.append(self.current(text) if current else f'  {text}')
        if len(view.ops) > rows > 1:
            out.append(self.paint('dim', f'   {len(view.ops)} instructions in this line'))
        if brief:
            return out
        out += [self.cut(line) for line in view.callee]
        return out + self.wrap(view.explain)

    def value_rows(self, values: list[tuple[str, str, str, str, str]], limit: int) -> list[str]:
        out = []
        for mark, name, kind, text, note in values:
            sign = {'used': '<-', 'new': '+'}.get(mark, '')
            row = self.cut(f'{sign:2} {name:16} {kind:14} {text}' + (f'   ({note})' if note else ''))
            out.append(self.paint(mark, row) if mark else row)
        marks = {row[0] for row in values[:limit]}
        legend = [
            text for mark, text in (('used', '<- this instruction uses it'), ('new', '+ just pushed')) if mark in marks
        ]
        return self.first(out, limit) + ([self.paint('dim', '  ' + ' · '.join(legend))] if legend else [])


@cache
def code_colors():
    """The colors of source code. Each is one of the 256 that terminals share."""
    from pygments import token
    from pygments.formatters import Terminal256Formatter
    from pygments.style import Style

    class Code(Style):
        styles = {
            token.Comment: '#8a8a8a',
            token.Comment.Preproc: '#5fafff',
            token.Keyword: '#5fafff',
            token.Operator.Word: '#5fafff',
            token.Name.Builtin: '#5fafff',
            token.Name.Exception: '#5fafff',
            token.Name.Function: '#5fd75f',
            token.Name.Class: '#5fd75f',
            token.String: '#d7af5f',
            token.Number: '#5fafff',
        }

    return Terminal256Formatter(style=Code)


def plain(text: str) -> str:
    """Program output without terminal control sequences. Of text that a progress bar rewrites, only the last stays."""
    text = re.sub(r'\x1b(\[[0-9;?]*[ -/]*[@-~]|\][^\x07]*\x07|.)', '', text)
    return '\n'.join(line.rstrip('\r').rpartition('\r')[2] for line in text.split('\n'))
