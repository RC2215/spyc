"""Drives the program: where it runs to, and what the hook in CPython reports."""

from __future__ import annotations

import os
import struct
from contextlib import contextmanager
from dataclasses import dataclass

import gdb

RUN, INSTR, LINE, NEXT, FINISH = range(5)
INTERNAL = ('spyc_stop', 'spyc_instruction')
OWNED_BY_INTERPRETER = 3  # FRAME_OWNED_BY_INTERPRETER in CPython
EVAL = '_PyEval_EvalFrameDefault'


class Exited(Exception):
    """The program has ended."""


class Interrupted(Exception):
    """The user pressed Ctrl-C, or the program got a signal, away from an instruction start."""


@dataclass(frozen=True)
class Stop:
    """One instruction the hook stopped at, before it runs."""

    frame: int
    instr: int
    stack_pointer: int
    op: int
    line: int
    breakpoint: int
    entered: bool
    seen: int


def value(expression: str) -> int:
    return int(gdb.parse_and_eval(expression))


def read(address: int, size: int) -> bytes:
    return bytes(gdb.selected_inferior().read_memory(address, size)) if size else b''


def u64(address: int) -> int:
    return struct.unpack('<Q', read(address, 8))[0]


class Process:
    """
    The debugged CPython, running the user's script.

    :param script: The script, as the user typed it.
    :param output: The file that receives everything the script prints.
    :param live: Called with True while the program runs and False when it stops.
    """

    def __init__(self, script: str, output: str, live) -> None:
        self.script = script
        self.output = output
        self.live = live
        self.exit_code: int | None = None
        self.at: Stop | None = None
        self.extra: list[int] = []
        self.breaks: list[tuple[str, int]] = []
        self._hook = None
        gdb.events.exited.connect(self._on_exit)

    def _on_exit(self, event) -> None:
        self.exit_code = getattr(event, 'exit_code', None)

    @property
    def running(self) -> bool:
        return gdb.selected_inferior().pid != 0

    def reset(self) -> None:
        """Forget the last run, before another one."""
        self.at = None
        self.extra = []
        self.exit_code = None

    def start(self) -> None:
        """Run to the first line of the script."""
        self.reset()
        os.truncate(self.output, 0)
        if '>>' not in (args := gdb.parameter('args')):
            gdb.execute(f"set args {args} >> '{self.output}' 2>&1")
        main = gdb.Breakpoint('main', internal=True)
        gdb.execute('run', to_string=True)
        main.delete()
        if not self.running:
            raise Exited
        typed = os.path.join(os.getcwd(), self.script)
        self._write('spyc_script', typed)
        self._write('spyc_root', os.path.dirname(os.path.realpath(typed)))
        if not self._hook:
            self._hook = gdb.Breakpoint('spyc_stop', internal=True)
        for slot, (file, line) in enumerate(self.breaks):
            self._write_break(slot, file, line)
        gdb.execute('set var spyc_armed = 1')
        self.go(LINE)

    def _write(self, variable: str, text: str) -> None:
        gdb.selected_inferior().write_memory(value(f'(long)&{variable}'), text.encode() + b'\0')

    # Python and bytecode steps

    @staticmethod
    def arm(mode: int = INSTR) -> None:
        """Choose what the hook stops at the next time the process runs."""
        gdb.execute(f'set var spyc_mode = {mode}')

    def go(self, mode: int) -> Stop:
        """Run until the hook stops in this mode."""
        self.arm(mode)
        if self.at:
            gdb.execute(f'set var spyc_from = (_PyInterpreterFrame *){self.at.frame}')
        self.resume()
        if not self.at_hook():
            raise Interrupted
        return self.take()

    def resume(self) -> str:
        """Let the program run until gdb stops it, and return what gdb said."""
        return self._move('continue')

    def _move(self, command: str) -> str:
        self.live(True)
        try:
            text = gdb.execute(command, to_string=True)
        finally:
            self.live(False)
        if not self.running:
            raise Exited
        return text

    @staticmethod
    def at_hook() -> bool:
        return gdb.newest_frame().name() == 'spyc_stop'

    def take(self) -> Stop:
        """Read the hook's report of the instruction the process stopped at."""
        at = gdb.parse_and_eval('spyc_at')
        fields = ('frame', 'instr', 'stack_pointer', 'op', 'line', 'breakpoint', 'entered', 'seen')
        self.at = Stop(*(int(at[name]) for name in fields))
        return self.at

    def take_from_c(self) -> None:
        """Away from the hook, find the script's frame and instruction from the interpreter's own state."""
        frame = value('(long)spyc_at.tstate->current_frame')
        while frame:
            here = gdb.parse_and_eval(f'(_PyInterpreterFrame *){frame}')
            code = int(here['f_executable']['bits']) & ~3
            if int(here['owner']) != OWNED_BY_INTERPRETER and value(
                f'spyc_is_user_file(((PyCodeObject *){code})->co_filename)'
            ):
                instr = int(here['instr_ptr'])
                self.at = Stop(frame, instr, int(here['stackpointer']), read(instr, 1)[0], 0, 0, False, 0)
                return
            frame = int(here['previous'])

    def follow(self, code: int) -> None:
        """Stop in this library function too, until the script goes on without it."""
        if code not in self.extra:
            self.extra.append(code)
            self._write_extra()

    def unfollow(self, keep: set[int]) -> None:
        if (kept := [code for code in self.extra if code in keep]) != self.extra:
            self.extra = kept
            self._write_extra()

    def _write_extra(self) -> None:
        codes = [*self.extra[-31:], 0]
        gdb.selected_inferior().write_memory(value('(long)&spyc_extra'), struct.pack(f'<{len(codes)}Q', *codes))

    @contextmanager
    def any_python(self):
        """Stop at the first instruction of any Python function, not only the user's."""
        gdb.execute('set var spyc_into = 1')
        try:
            yield
        finally:
            if self.running:
                gdb.execute('set var spyc_into = 0')

    def set_break(self, file: str, line: int) -> None:
        if len(self.breaks) == 32:
            raise gdb.GdbError('At most 32 breakpoints')
        self.breaks.append((file, line))
        self._write_break(len(self.breaks) - 1, file, line)

    @staticmethod
    def _write_break(slot: int, file: str, line: int) -> None:
        gdb.selected_inferior().write_memory(value(f'(long)&spyc_break_file[{slot}]'), file.encode() + b'\0')
        gdb.execute(f'set var spyc_break_line[{slot}] = {line}')
        gdb.execute(f'set var spyc_breaks = {slot + 1}')

    # C steps

    def leave_hook(self) -> None:
        """From the hook, return to the eval loop: the instruction's own C code starts here."""
        frame = gdb.newest_frame()
        while frame.name() in INTERNAL:
            frame = frame.older()
        self.run_to(frame)

    def run_to(self, frame: gdb.Frame) -> bool:
        """Finish the functions below this frame. False when the program stopped earlier, in the hook."""
        frame_pc = frame.pc()
        stop = gdb.Breakpoint(f'*{frame_pc}', internal=True)
        try:
            while True:
                self.resume()
                if self.at_hook():
                    return False
                if gdb.newest_frame() == frame:
                    return True
                if gdb.newest_frame().pc() != frame_pc:
                    raise Interrupted
        finally:
            stop.delete()

    def next_c_line(self) -> None:
        """One C line in the current function, running the functions it calls."""
        self._move('next')
