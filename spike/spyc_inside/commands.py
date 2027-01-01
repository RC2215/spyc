"""The commands the user types, and the screen after each of them."""

from __future__ import annotations

import ctypes
import linecache
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from itertools import islice

import gdb

from .dive import OUTSIDE, CCall, Diver, in_cpython, inside_cpython, lines_of, start_of
from .explain import explain_op
from .process import (
    EVAL,
    FINISH,
    INSTR,
    LINE,
    NEXT,
    RUN,
    Exited,
    Interrupted,
    Process,
    Stop,
    Uncaught,
    code_of,
    forget_run,
    value,
    with_callers,
)
from .reader import LOCAL, MOST_ROWS, Callee, Reader, clean_repr, hidden_in_stack, real_path, short_path
from .screen import Painter, Source, View, plain

TAIL = 1 << 16  # bytes of output that a screen reads
GENERATED = 'Python/generated_cases_plain.c.h'
BYTECODES = 'Python/bytecodes.c'
HOOK = '#include "spyc_hook'  # the lines that SPyC adds to CPython's source
ENDED = 'The script has ended. pr runs it from the start, q quits'
PROMPT = '(spyc) '
HELP = """\
SPyC shows your script at three depths. Every command moves the program and draws the screen again.

  Python    pn   pystep      run to the next line, into functions too
            po   pynext      run to the next line of this function
            pf   pyfinish    run until this function returns
            pb   pybreak     stop at a line: pb N, or pb FILE:N. Alone: list the breakpoints
            pd   pydelete    remove a breakpoint: pd N, or pd FILE:N
            pc   pycontinue  run to the next breakpoint, or to the end
            pr   pyrestart   run the script again from the start
  Bytecode  bn   bcstep      run to the next bytecode instruction
  C         cdv  cdive       go into the next C function that this instruction calls,
                             or into a Python function of a library.
                             At a CALL: straight to the function, past what prepares its arguments.
                             cdv all: stop in what prepares the arguments too.
                             cdv skip: from there, go on to the function
            cn   cstep       run to the next C line, without going into calls
            cr   creturn     finish the C functions, back to the instruction's own C code
  Other     output           everything the script printed
            view             draw the screen again
            vars             print all the variables, when the screen has room only for some
            link             print the address on GitHub of the function that you are in
            q                quit

Enter repeats the last command. Ctrl-C stops a script that runs too long, and then
"signal SIGINT" gives the Ctrl-C to the script itself.
Everything else you type is a gdb command: "bt" shows the full C stack, "p NAME" a C variable.
"help NAME" explains one of them, and "help gdb" lists them."""


class Session:
    """
    One run of a script and the level the user looks at.

    :param process: The program.
    :param reader: Reads the interpreter's state.
    :param painter: Draws the screen.
    :param clear: Whether to clear the terminal before each screen.
    """

    def __init__(self, process: Process, reader: Reader, painter: Painter, clear: bool) -> None:
        self.process = process
        self.reader = reader
        self.painter = painter
        self.clear = clear
        self.diver = Diver(process, reader.ranges)
        self.level = 'python'
        self.message = ''
        self.moved = False
        # Only on the first screen, and the blocks only where they can be drawn.
        blocks = painter.color and gdb.host_charset() == 'UTF-8'
        self.logo = ('blocks' if blocks else 'slashes') if clear else ''
        self.typed = 0  # lines, until the last command
        self.drawn: View | None = None  # since the last prompt
        self.at_prompt: View | None = None  # right above the prompt, while gdb waits there
        self.drawn_stop: Stop | None = None
        self.snapshot: dict = {}
        self.last_op: dict[int, tuple[str, int]] = {}
        self.raised: list[tuple[str, str, str]] = []  # the call stack of the exception that ends the script

    # Python level

    def start(self) -> None:
        self.level = 'python'
        self.process.start()

    def pystep(self) -> None:
        self._go(LINE, 'python')

    def pynext(self) -> None:
        self._go(NEXT, 'python')

    def pyfinish(self) -> None:
        name = self.reader.frame_code(self.process.at.frame).name
        if self._go(FINISH, 'python').breakpoint:
            return
        last = self.reader.base_of(self.reader.name_of(value('spyc_from_op'))).replace('INSTRUMENTED_', '')
        ends = {'RETURN_VALUE': 'has returned', 'YIELD_VALUE': 'has yielded a value'}
        self.message = f'{name} {ends.get(last, "has raised an exception, and the script goes on here")}'

    def pycontinue(self) -> None:
        self._go(RUN, 'python')

    def _go(self, mode: int, level: str) -> Stop:
        if mode == INSTR:
            self._remember()
        else:
            self.last_op.clear()
        self.process.go(mode)
        return self.arrived(level)

    def _follow_library(self, stop: Stop) -> None:
        """In a library function that the user reached, steps stop too."""
        code = self.reader.frame_code(stop.frame).address
        if not self.process.is_user_code(code):
            self.process.follow(code)

    def arrived(self, level: str) -> Stop:
        """The program stopped at the hook: read the stop and show this level."""
        stop = self.process.take()
        self.level = level
        if stop.breakpoint:
            self.message = f'Breakpoint at line {stop.line}'
            self._follow_library(stop)
        self._forget_left_functions(stop)
        return stop

    def _forget_left_functions(self, stop: Stop) -> None:
        """A library function that the user entered is followed only while it runs."""
        if self.process.extra:
            self.process.unfollow({code_of(frame) for frame in islice(with_callers(stop.frame), 200)})

    # Bytecode level

    def bcstep(self) -> None:
        if self.level == 'python' and self.process.at_hook():
            self.level = 'bytecode'
            return
        self._go(INSTR, 'bytecode')

    def _remember(self) -> None:
        """What ran last in each frame, to mark the values it pushed."""
        at = self.process.at
        self.last_op[at.frame] = self.reader.operation(at)

    # C level

    def cstep(self) -> None:
        call = self._begin_instruction() if self.process.at_hook() else self._call_ahead()
        if call is None:
            self._next_line_worth_seeing()
            return
        begins = gdb.Breakpoint(f'*{call.entry}', internal=True)
        begins.ignore_count = 1 << 30  # only counts
        try:
            self._next_line_worth_seeing()
            if self.process.running and not self.process.at_hook() and not begins.hit_count:
                self.diver.ahead = gdb.newest_frame().pc(), call
        finally:
            begins.delete()

    def _call_ahead(self) -> CCall | None:
        """The call that the current instruction is going to make, when cn stopped in its own code before it."""
        pc, call = self.diver.ahead
        return call if gdb.newest_frame().pc() == pc else None

    def _begin_instruction(self) -> CCall | None:
        self._remember()
        call = self.reader.c_call(self.process.at, *self.last_op[self.process.at.frame])
        self.diver.asked = call.addresses if call else set()
        self.process.arm()
        self.process.leave_hook()
        return call

    def _next_line_worth_seeing(self) -> None:
        self.level = 'c'
        for _ in range(400):
            self.process.next_c_line()
            if self.process.at_hook():
                self._instruction_ended()
                return
            frame = gdb.newest_frame()
            file = in_cpython(frame)
            if file == GENERATED or (file != BYTECODES and hidden_in_stack(frame)):
                continue
            return

    def _instruction_ended(self) -> None:
        before = self.process.at
        stop = self.arrived('bytecode')
        if stop.breakpoint:
            return
        if stop.entered and stop.frame != before.frame:
            self.message = self._entered(stop)
        else:
            self.message = f'{self.reader.name_of(before.op)} is done. This is the next instruction'

    def _entered(self, stop: Stop) -> str:
        return f'Entered {self.reader.frame_code(stop.frame).name}, which is written in Python'

    def cdive(self, how: str = '') -> None:
        """
        :param how: "all" stops at the functions that prepare the arguments of a call too. "skip" leaves them.
        """
        process = self.process
        name = self.reader.name_of(process.at.op)
        if how == 'skip':
            if found := self.reader.preparing():
                self._reach(*found)
                return
            at_call = process.at_hook() and self.reader.c_call(process.at, *self.reader.operation(process.at))
            if not at_call and not self._call_ahead():
                raise gdb.GdbError('No arguments are being prepared here. cdv goes into the next C function')
        begins = process.at_hook()
        call = self._begin_instruction() if begins else self._call_ahead()
        if call and how != 'all':
            self._reach(call, gdb.newest_frame(), process.at)
            return
        if not begins and self.diver.outside == gdb.newest_frame().pc():
            self.level = 'c'
            if call := self.diver.enter_kernel():
                self.message = f'The C library asks Linux for the system call {call}. "man 2 {call}" tells more'
            elif process.at_hook():
                self._instruction_ended()
            else:
                self.message = 'The C library answered without asking Linux'
            return
        before = process.at
        with process.any_python():
            landing = self.diver.dive()
            if landing is None:
                stop = process.take()
                self._follow_library(stop)
        if landing is None:
            self.level = 'bytecode'
            if stop.entered and stop.frame != before.frame:
                self.message = self._entered(stop)
            else:
                self.message = f'{name} calls no other C function worth a stop. This is the next instruction'
                self._forget_left_functions(stop)
            return
        self.level = 'c'
        if call and start_of(gdb.newest_frame()) == call.goal:
            self.message = f'There is nothing to stop at before {call.name}(). cdv and cdv all do the same here'
        if landing.kind == OUTSIDE:
            self.message = (
                f'{landing.name}() is not part of CPython: it is in a C library. '
                'cdv shows if it asks Linux for something'
            )

    def _reach(self, call: CCall, loop: gdb.Frame, at: Stop) -> None:
        """Go to the function that does the work of a call, past the functions that prepare its arguments."""
        if not self.diver.reach(call, loop, at.frame):
            self.process.at = at
            self.level = 'c'
            return
        stop = self.arrived('bytecode')
        if stop.breakpoint:
            return
        if self.reader.base_of(self.reader.name_of(stop.op)) == 'PUSH_EXC_INFO':
            self.message = (
                f'{call.name}() did not begin: preparing its arguments raised an exception. cdv all shows where'
            )
        else:
            self.message = f'{call.name}() ended without its own code. This is the next instruction'

    def creturn(self) -> None:
        frame = gdb.newest_frame()
        if self.process.at_hook() or frame.name() == EVAL:
            raise gdb.GdbError("You are already in the instruction's own code. bn goes to the next instruction")
        while frame is not None and frame.name() != EVAL:
            frame = frame.older()
        if frame is None:
            raise gdb.GdbError('No Python code is waiting for this C code')
        self.process.arm()
        if self.process.run_to(frame):
            self._next_line_worth_seeing()
        else:
            self._instruction_ended()

    # Other

    def pybreak(self, argument: str) -> None:
        breaks = self.process.breaks
        if not argument:
            print('\n'.join(f'{short_path(path)}:{line}' for path, line in breaks) or 'No breakpoints')
            return
        path, line = self._place(argument, 'pb')
        lines = lines_with_code(path)
        if line not in lines:
            later = next((n for n in lines if n > line), None)
            raise gdb.GdbError(
                f'Line {line} has no code that runs' + (f'. The next one that has is {later}' if later else '')
            )
        if (path, line) not in breaks:
            self.process.add_break(path, line)
        print(f'SPyC will stop at line {line} of {short_path(path)}')

    def pydelete(self, argument: str) -> None:
        path, line = self._place(argument, 'pd')
        if (path, line) not in self.process.breaks:
            raise gdb.GdbError(f'No breakpoint at line {line} of {short_path(path)}. pb lists them')
        self.process.remove_break(path, line)
        print(f'SPyC will not stop at line {line} of {short_path(path)}')

    def _place(self, argument: str, command: str) -> tuple[str, int]:
        """The real path and the line that the user means by "LINE" or "FILE:LINE"."""
        file, _, line = argument.rpartition(':')
        if not line.isdecimal():
            raise gdb.GdbError(f'Usage: {command} LINE, or {command} FILE:LINE')
        here = real_path(self.reader.frame_code(self.process.at.frame).file)
        path = os.path.realpath(os.path.join(os.path.dirname(here), file) if file else here)
        if not os.path.isfile(path):
            raise gdb.GdbError(f'No such file: {path}')
        return path, int(line)

    def interrupted(self) -> None:
        """
        A signal stopped the program.

        After Ctrl-C, go on to the next instruction of the script if it comes soon. Else, and after a crash, show where
        the program is.
        """
        if self.process.signal == 'SIGINT':
            self.process.arm()
            pid = gdb.selected_inferior().pid
            timer = subprocess.Popen(['sh', '-c', f'sleep 0.5; kill -INT {pid} 2>&-'], start_new_session=True)
            try:
                self.process.resume()
                self.arrived('python')
                self.message = 'Stopped'
                return
            except Interrupted:
                pass
            finally:
                timer.kill()
        name = self.process.signal
        self.process.take_from_c()
        self.level = 'c'
        if not name:
            self.message = 'Stopped at a breakpoint of gdb'
        elif name == 'SIGINT':
            self.message = 'Stopped inside C code. pn goes on to the next Python line'
        else:
            self.message = f'The program crashed here with the signal {name}. pc lets it end'

    def uncaught(self, error: int) -> None:
        """An exception is about to end the script: show the line that raised it, while its variables still exist."""
        raised = []
        mine = None
        for stop in self.process.traceback(error):
            if len(raised) < MOST_ROWS:
                raised.append(self.reader.python_row(stop.frame, stop.instr))
            elif mine:
                break
            if not mine and self.process.is_user_code(code_of(stop.frame)):
                mine = stop
        if mine is None:  # the script did not start, because of a syntax error
            self.process.resume()
            return
        self.process.at = mine
        self.raised = raised
        self.level = 'python'
        self.message = f'Nothing caught {self.reader.object_text(error, LOCAL)[1]}, raised here. pc lets the script end'

    # Drawing

    def show(self) -> None:
        self.drawn = self.view()
        self.drawn.logo, self.logo = self.logo, ''
        self.draw(self.drawn)
        self.message = ''
        self.moved = False

    def draw(self, view: View) -> None:
        if self.clear:
            sys.stdout.write('\033[H\033[2J\033[3J')
            size = terminal_size()
            # The last columns stay empty: the classic Windows console scrolls sideways when the cursor gets there.
            self.painter.width, self.painter.height = max(20, size.columns - 2), size.lines
        print(self.painter.draw(view), flush=True)

    def left_prompt(self, event=None) -> None:
        self.at_prompt = None

    def reached_prompt(self) -> None:
        self.at_prompt, self.drawn = self.drawn, None

    def fit(self) -> None:
        """The terminal has another size: draw the screen again, unless a command runs or has printed below it."""
        if self.at_prompt:
            self.draw(self.at_prompt)
            redisplay_prompt()

    def printed(self, tail: int = 0) -> list[str]:
        """What the script printed, or only the end of it."""
        with open(self.process.output, 'rb') as file:
            if tail:
                file.seek(max(0, os.path.getsize(self.process.output) - tail))
            text = plain(file.read().decode(errors='replace'))
        return text.rstrip('\n').split('\n') if text else []

    def view(self) -> View:
        process = self.process
        if not process.running:
            end = 'The script has ended'
            if process.exit_signal:
                end = f'The script was killed by the signal {process.exit_signal}'
            elif process.exit_code:
                end += f' with exit status {process.exit_code}'
            return View('end', output=self.printed(TAIL)[-40:], message=f'{end}. pr runs it from the start, q quits')
        at = process.at
        if at != self.drawn_stop:
            self.snapshot = self.read_stop(at)
            self.drawn_stop = at
        view = View(self.level, **self.snapshot, output=self.printed(TAIL)[-8:], message=self.message)
        view.stack = self.raised or self.reader.call_stack(at)
        if found := self.reader.preparing():
            view.skip = f'the C code of {found[0].name}()'
        if self.level == 'c':
            call = self._call_ahead()
            view.dive = self.dive_hint(None, call) if call else 'the next C function'
            self.add_c(view)
        return view

    def read_stop(self, at: Stop) -> dict:
        reader = self.reader
        code = reader.frame_code(at.frame)
        index = reader.index_of(at)
        line = at.line if at.line > 0 else reader.nearest_line(code, index)
        path = short_path(code.file)
        title = f'{code.name}()' if code.is_function else code.name
        ops = reader.ops_of_line(at)
        now = next((op for op in ops if op.index == index), None)
        name, argument = reader.operation(at)
        shown = [
            (op.index == index, op.name, op.argument, f'specialized from {op.family}' if op.family else '')
            for op in ops
        ]
        callee = []
        if found := reader.callee(at, name, argument):
            callee.append(
                f'   Calls {found.name}, written in {found.language}' + (f': {found.where}' if found.where else '')
            )
            if found.doc:
                callee.append(f'   "{found.doc}"')
        lines = file_lines(real_path(code.file))
        return {
            'python': Source('Python', title, f'{path}:{line}', lines, line) if lines else None,
            'locals': reader.locals(at),
            'ops': shown,
            'explain': explain_op(name, now.family if now else None),
            'callee': callee,
            'dive': self.dive_hint(found, reader.c_call(at, name, argument)),
            'values': self.values(at, name, argument),
        }

    @staticmethod
    def dive_hint(found: Callee | None, call: CCall | None) -> str:
        """Where cdv goes from an instruction."""
        if call:
            prepares = ' · cdv all into what prepares its arguments too' if call.prepares() else ''
            return f'the C code of {call.name}(){prepares}'
        if not found:
            return 'its C functions'
        return f'{found.name}, written in Python' if found.is_python_function else 'what it calls'

    def values(self, at: Stop, name: str, argument: int) -> list[tuple[str, str, str, str, str]]:
        """Top first: mark, name, type, text, note."""
        slots = self.reader.raw_stack(at)
        used, _ = self.reader.effect(name, argument)
        pushed = self.reader.effect(*self.last_op[at.frame])[1] if at.frame in self.last_op else []
        rows = []
        for depth, bits in enumerate(reversed(slots)):
            kind, text, note = self.reader.slot_text(bits)
            label = used[-1 - depth] if depth < len(used) else ''
            mark = 'used' if depth < len(used) else 'new' if depth < len(pushed) else ''
            rows.append((mark, label or (pushed[-1 - depth] if depth < len(pushed) else ''), kind, text, note))
        return rows

    def check_running(self) -> None:
        if not self.process.running:
            raise gdb.GdbError(ENDED)

    def vars(self) -> None:
        """Print the windows of the variables without a limit on their rows."""
        self.check_running()
        view = View(self.level, locals=list(self.reader.variables(self.process.at)))
        if self.level == 'c':
            self.add_c(view)
        windows = ('Locals', view.locals), ('C locals', view.c_locals)
        rows = [row for title, pairs in windows for row in self.painter.variables(title, pairs, len(pairs))]
        print('\n'.join(rows) or 'No variables here')

    def link(self) -> None:
        """Print the address of the source of the function that the screen shows."""
        self.check_running()
        if self.level == 'c' and (frame := shown_c_frame()):
            file, line = in_cpython(frame), frame.function().line
            if file == BYTECODES:
                now = frame.find_sal().line
                part = self._part_at(now)
                line = part[1] if part else now
        else:
            code = self.reader.frame_code(self.process.at.frame)
            file, line = library_file(code.file), max(1, code.first_line)
            if not file:
                raise gdb.GdbError(
                    f'{short_path(code.file)} is not part of CPython. link works in C code and in the functions of '
                    "Python's library"
                )
        print(github_address(file, line))

    def _part_at(self, line: int) -> tuple[str, int, int, int] | None:
        """
        The part of the instruction that has this line of bytecodes.c: its name, the line of its name, and the first
        and last lines of its body.
        """
        parts = self.reader.cases.get(self.reader.name_of(self.process.at.op), {}).get('parts', [])
        for name, first, last in parts:
            if first <= line <= last:
                lines = file_lines(f'{os.environ["SPYC_SOURCE"]}/{BYTECODES}')
                # The body starts at its brace, which can be on a line below the name.
                named = next(i for i in range(first, 0, -1) if re.search(r'\b(op|inst)\(', lines[i - 1]))
                return name, named, first, last
        return None

    def add_c(self, view: View) -> None:
        frame = shown_c_frame()
        if frame is None:
            return
        sal = frame.find_sal()
        file = in_cpython(frame)
        place = f'{file}:{sal.line}'
        lines = file_lines(sal.symtab.fullname())
        if file == BYTECODES:
            name = self.reader.name_of(self.process.at.op)
            part = self._part_at(sal.line)
            title = f'{part[0]}, part of {name}' if part else name
            first, last = (part[2], part[3] + 1) if part else (sal.line - 8, sal.line + 8)
            view.c = Source('C', title, place, lines, sal.line, max(1, first - 1), last)
            if part:
                view.c_locals = instruction_locals(frame, lines[part[1] - 1 : sal.line], self.reader)
            return
        function = frame.function()
        block = gdb.block_for_pc(frame.pc())
        while block.function is None:
            block = block.superblock
        last = max((line for _, line in lines_of(sal.symtab, block.start, block.end)), default=sal.line)
        view.c = Source('C', f'{function.name}()', place, lines, sal.line, function.line - 1 or 1, last)

        def declared_above(symbol: gdb.Symbol) -> bool:
            """Below the current line, variables hold leftovers."""
            return symbol.is_argument or 0 < symbol.line < sal.line

        view.c_locals = c_locals(frame, declared_above, self.reader, {})


def terminal_size() -> os.terminal_size:
    """Asked from the terminal. shutil prefers the variables COLUMNS and LINES, which gdb sets once, at its start."""
    try:
        return os.get_terminal_size(1)
    except OSError:
        return os.terminal_size((80, 24))


def lines_typed() -> int:
    """Grows with each line that the user types. Enter that repeats a command is not one of them. 0 is unknown."""
    try:
        readline = ctypes.CDLL(None)  # the one that gdb itself uses
        return sum(ctypes.c_int.in_dll(readline, name).value for name in ('history_base', 'history_length'))
    except ValueError:
        return 0


def redisplay_prompt() -> None:
    """The prompt and what the user has typed so far, below a screen that was drawn while gdb waited for a command."""
    try:
        readline = ctypes.CDLL(None)  # the one that gdb itself uses
        readline.rl_resize_terminal()
        readline.rl_forced_update_display()
    except AttributeError:
        print(PROMPT, end='', flush=True)


def follow_size(session: Session) -> None:
    """Runs beside gdb. A signal handler would take the place of the one that gdb's own prompt needs."""
    size = terminal_size()
    while True:
        time.sleep(0.1)
        if (now := terminal_size()) != size:
            size = now
            gdb.post_event(session.fit)


def shown_c_frame() -> gdb.Frame | None:
    """The newest C function of CPython. Inside a C library, it is the one that called it."""
    frame = gdb.newest_frame()
    while frame is not None and not in_cpython(frame):
        frame = frame.older()
    return frame


def library_file(path: str) -> str:
    """The path in the CPython tree of a file of Python's library, or an empty string for any other file."""
    root = os.path.realpath(f'{os.environ["SPYC_SOURCE"]}/Lib') + '/'
    path = os.path.realpath(real_path(path))
    if not path.startswith(root) or path.startswith((f'{root}site-packages/', f'{root}_sysconfigdata')):
        return ''
    return f'Lib/{path[len(root) :]}'


def github_address(file: str, line: int) -> str:
    """The address of a line of a file of CPython, in the version that runs here."""
    source = os.environ['SPYC_SOURCE']
    version = re.search(r'PY_VERSION\s+"(.+?)"', '\n'.join(file_lines(f'{source}/Include/patchlevel.h')))[1]
    line -= sum(HOOK in text for text in file_lines(f'{source}/{file}')[:line])
    file = file.replace(GENERATED, 'Python/generated_cases.c.h')  # the same lines
    return f'https://github.com/python/cpython/blob/v{version}/{file}#L{line}'


def file_lines(path: str) -> list[str]:
    return [line.rstrip('\n') for line in linecache.getlines(path)]


def c_locals(
    frame: gdb.Frame, wanted: Callable[[gdb.Symbol], bool], reader: Reader, counts: dict[str, int]
) -> list[tuple[str, str]]:
    """
    The wanted variables, those of the innermost block first.

    :param counts: For the variables that point to stack slots, how many there are.
    """
    found: dict[str, str] = {}
    block = frame.block()
    while block is not None:
        for symbol in block:
            if (symbol.is_argument or symbol.is_variable) and symbol.name not in found and wanted(symbol):
                try:
                    value = symbol.value(frame)
                    if value.type.name == '_PyStackRef':
                        text = reader.slot_text(int(value['bits']))[1]
                    elif symbol.name in counts:
                        text = reader.slots_text(value, counts[symbol.name])
                    else:
                        text = value.format_string(max_elements=24, max_depth=1, symbols=False)
                except (gdb.error, RuntimeError, UnicodeDecodeError):
                    continue
                found[symbol.name] = ' '.join(clean_repr(text).split())
        if block.function:
            break
        block = block.superblock
    return list(found.items())


def instruction_locals(frame: gdb.Frame, code: list[str], reader: Reader) -> list[tuple[str, str]]:
    """
    The variables of an instruction's own C code that have a value.

    :param code: The lines of bytecodes.c from the start of this part of the instruction to the current line.
    """
    argument = int(frame.read_var('oparg'))
    # "op(NAME, (left, args[oparg] -- res))": what is left of the dashes is taken from the value stack at the start.
    header, _, body = '\n'.join(code[:-1]).partition('{')
    taken = set(re.findall(r'\w+', header.partition('--')[0]))
    counts = {name: reader.count(size, argument) for name, size in re.findall(r'(\w+)\[([^]]+)\]', header)}

    written = set(re.findall(r'&(\w+)|\b(\w+)\s*=(?!=)', body))
    # Slots that the code fills have a pointer from the start, and other functions can fill them.
    ready = taken.union(*written, counts.keys() & set(re.findall(r'\w+', body)))
    uses_argument = bool(re.search(r'\boparg\b', '\n'.join(code)))

    def wanted(symbol: gdb.Symbol) -> bool:
        if symbol.name == 'oparg':
            return uses_argument
        # The eval loop has hundreds of variables: the name comes first, because asking for the file takes longer.
        return symbol.name in ready and inside_cpython(symbol.symtab) in (BYTECODES, GENERATED)

    return c_locals(frame, wanted, reader, counts)


def lines_with_code(path: str) -> list[int]:
    program = (
        'import sys\n'
        'def walk(code):\n'
        '    yield from (line for _, _, line in code.co_lines() if line)\n'
        '    for item in code.co_consts:\n'
        '        if hasattr(item, "co_lines"): yield from walk(item)\n'
        'print(*sorted(set(walk(compile(open(sys.argv[1], "rb").read(), sys.argv[1], "exec")))))'
    )
    run = subprocess.run(
        [gdb.objfiles()[0].filename, '-I', '-c', program, path], capture_output=True, text=True, check=False
    )
    return [int(word) for word in run.stdout.split()]


class Command(gdb.Command):
    """
    A SPyC command.

    :param name: What the user types.
    :param action: The session's method.
    :param session: The session.
    :param argument: Whether it takes an argument and does not move the program.
    :param words: The words that it can take, each with the word for Enter that repeats the command.
    """

    def __init__(
        self, name: str, action, session: Session, argument: bool = False, words: dict[str, str] | None = None
    ) -> None:
        super().__init__(name, gdb.COMMAND_RUNNING)
        self.name = name
        self.action = action
        self.session = session
        self.argument = argument
        self.words = words or {}

    def invoke(self, argument: str, from_tty: bool) -> None:
        session = self.session
        typed = lines_typed()
        repeated = from_tty and 0 < typed == session.typed
        session.typed = typed
        if repeated:
            argument = self.words.get(argument, argument)
        if self.argument:
            self.dont_repeat()
        elif argument and argument not in self.words:
            takes = ' or '.join(self.words)
            raise gdb.GdbError(f'{self.name} takes ' + (f'only {takes}' if takes else 'no arguments'))
        session.check_running()
        if self.argument:
            self.action(argument)
            return
        move(session, partial(self.action, argument) if argument else self.action)


def move(session: Session, action) -> None:
    session.raised = []
    with suppress(Exited):
        try:
            try:
                action()
            except Interrupted:
                session.interrupted()
        except Uncaught as end:
            session.uncaught(*end.args)
    try:
        session.show()
    except Exception as error:  # noqa: BLE001 - the program has moved: say so instead of losing the session
        raise gdb.GdbError(
            f'SPyC could not draw this place ({type(error).__name__}: {error}). The steps still work'
        ) from error


class Plain(gdb.Command):
    """A command that does not move the program."""

    def __init__(self, name: str, action) -> None:
        super().__init__(name, gdb.COMMAND_SUPPORT)
        self.action = action

    def invoke(self, argument: str, from_tty: bool) -> None:
        self.action()
        self.dont_repeat()


class Help(gdb.Command):
    """Takes the place of gdb's own help."""

    def __init__(self) -> None:
        super().__init__('help', gdb.COMMAND_SUPPORT)

    def invoke(self, argument: str, from_tty: bool) -> None:
        if not argument or argument == 'spyc':
            print(HELP)
        elif own := re.search(rf'^.{{12}}(\S+ +)?{re.escape(argument)}  .*(\n {{29}}.*)*', HELP, re.MULTILINE):
            print(own[0])
        else:
            # Replacing the command deletes the original, so another gdb answers.
            topic = '' if argument == 'gdb' else argument
            subprocess.run(['gdb', '-nx', '-q', '-batch', '-ex', f'help {topic}'], check=False)
        self.dont_repeat()


def register(session: Session) -> None:
    steps = {
        ('pystep', 'pn'): session.pystep,
        ('pynext', 'po'): session.pynext,
        ('pyfinish', 'pf'): session.pyfinish,
        ('pycontinue', 'pc'): session.pycontinue,
        ('bcstep', 'bn'): session.bcstep,
        ('cstep', 'cn'): session.cstep,
        ('creturn', 'cr'): session.creturn,
    }
    for names, action in steps.items():
        for name in names:
            Command(name, action, session)
    for name in ('cdive', 'cdv'):
        Command(name, session.cdive, session, words={'all': 'all', 'skip': ''})
    for name in ('pybreak', 'pb'):
        Command(name, session.pybreak, session, argument=True)
    for name in ('pydelete', 'pd'):
        Command(name, session.pydelete, session, argument=True)
    Plain('view', session.show)
    Plain('vars', session.vars)
    Plain('link', session.link)
    Plain('output', lambda: print('\n'.join(session.printed())))
    for name in ('pyrestart', 'pr'):
        Plain(name, lambda: pyrestart(session))
    Help()

    def after_gdb_command(event) -> None:
        session.moved = True

    def settle() -> None:
        if command := session.process.goes_on_with():
            session.process.resume(command)
        if session.process.at_hook():
            session.arrived('bytecode')
        else:
            session.level = 'c'

    def redraw() -> None:
        # One of gdb's own commands moved the program: the screen must not show the old place.
        if session.moved and session.process.running:
            move(session, settle)
        session.reached_prompt()

    gdb.events.cont.connect(session.left_prompt)
    gdb.events.stop.connect(after_gdb_command)
    gdb.events.before_prompt.connect(redraw)
    if session.clear:
        gdb.Thread(target=follow_size, args=(session,), daemon=True).start()


def pyrestart(session: Session) -> None:
    if session.process.running:
        gdb.execute('kill', to_string=True)
    session.process.reset()
    session.last_op.clear()
    session.drawn_stop = None
    forget_run()
    session.reader.codes.clear()
    session.diver.forget()
    linecache.checkcache()  # the files may have been edited
    breaks = session.process.breaks
    lines = {file: lines_with_code(file) for file in {file for file, _ in breaks}}
    gone = [(file, line) for file, line in breaks if line not in lines[file]]
    for place in gone:
        session.process.remove_break(*place)
    if gone:
        places = ', '.join(f'{short_path(file)}:{line}' for file, line in gone)
        session.message = f'Removed breakpoints, because no code runs there any more: {places}'
    move(session, session.start)
