"""Drives the program: where it runs to, and what the hook in CPython reports."""

from __future__ import annotations

import inspect
import os
import signal
import struct
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache

import gdb

RUN, INSTR, LINE, NEXT, FINISH = range(5)
INTERNAL = ('spyc_stop', 'spyc_instruction')
OWNED_BY_INTERPRETER = 3  # FRAME_OWNED_BY_INTERPRETER in CPython
EVAL = '_PyEval_EvalFrameDefault'
PRINT_ERROR = '_PyErr_PrintEx'  # where an exception that nobody caught ends up
LONGEST_PATH = 4095  # PATH_MAX in the hook, without the zero at the end
MASK = ~3  # a stack reference keeps marks in the low bits of the address


class Exited(Exception):
    """The program has ended."""


class Interrupted(Exception):
    """The user pressed Ctrl-C, or the program crashed: Process.signal tells which."""


class Uncaught(Exception):
    """An exception ended the script: its address is the argument. Its traceback still holds the frames."""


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


def code_of(frame: int) -> int:
    """The code object that a frame runs, or 0 when the function has returned."""
    return u64(frame) & MASK


caches = []


def per_run(function):
    """A cache of what depends on addresses, which change when the script starts again."""
    caches.append(cached := cache(function))
    return cached


def forget_run() -> None:
    for cached in caches:
        cached.cache_clear()


def with_callers(frame: int) -> Iterator[int]:
    """A Python frame, and the frames that called it, newest first."""
    while frame:
        yield frame
        frame = value(f'(long)((_PyInterpreterFrame *){frame})->previous')


def begun_in(frame: int) -> Stop:
    """The instruction that a frame has begun, away from the hook."""
    here = gdb.parse_and_eval(f'(_PyInterpreterFrame *){frame}')
    instr = int(here['instr_ptr'])
    return Stop(frame, instr, int(here['stackpointer']), read(instr, 1)[0], 0, 0, False, 0)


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
        self.exit_signal = ''
        self.signal = ''  # what stopped the program in its last move, if it was a signal
        self.at: Stop | None = None
        self.extra: list[int] = []
        self.breaks: list[tuple[str, int]] = []
        self._hook = None
        self._print_error = None
        self._printing_error = False
        self._arguments = gdb.selected_inferior().arguments
        gdb.events.exited.connect(self._on_exit)
        gdb.events.stop.connect(self._on_stop)

    def _on_exit(self, event) -> None:
        self.exit_code = getattr(event, 'exit_code', None)
        self.exit_signal = '' if self.exit_code is not None else signal.Signals(value('$_exitsignal')).name

    def _on_stop(self, event) -> None:
        self.signal = event.stop_signal if isinstance(event, gdb.SignalEvent) else ''
        self._printing_error = isinstance(event, gdb.BreakpointEvent) and self._print_error in event.breakpoints

    @property
    def exit_status(self) -> int:
        """As a shell gives it: a signal is 128 and its number."""
        return 128 + signal.Signals[self.exit_signal] if self.exit_signal else self.exit_code or 0

    @property
    def running(self) -> bool:
        return gdb.selected_inferior().pid != 0

    def reset(self) -> None:
        """Forget the last run, before another one."""
        self.at = None
        self.extra = []
        self.exit_code = None
        self.exit_signal = ''

    def start(self) -> None:
        """Run to the first line of the script."""
        self.reset()
        os.truncate(self.output, 0)
        # Not with "set args": a command ends at the end of a line, and an argument can have more than one.
        gdb.selected_inferior().arguments = f"{self._arguments} >> '{self.output}' 2>&1"
        main = gdb.Breakpoint('main', internal=True)
        gdb.execute('run', to_string=True)
        main.delete()
        if not self.running:
            raise Exited
        self._write('spyc_root', os.path.dirname(os.path.realpath(self.script)).rstrip('/'))
        self._write('spyc_library', os.path.realpath(f'{os.environ["SPYC_SOURCE"]}/Lib'))
        if not self._hook:
            self._hook = gdb.Breakpoint('spyc_stop', internal=True)
            self._print_error = gdb.Breakpoint(PRINT_ERROR, internal=True)
        self._write_breaks()
        gdb.execute('set var spyc_armed = 1')
        self.go(LINE)

    def _write(self, variable: str, text: str) -> None:
        gdb.selected_inferior().write_memory(value(f'(long)&{variable}'), os.fsencode(text) + b'\0')

    # Python and bytecode steps

    @staticmethod
    def arm(mode: int = INSTR) -> None:
        """Choose what the hook stops at the next time the process runs."""
        gdb.execute(f'set var spyc_mode = {mode}')

    def go(self, mode: int) -> Stop:
        """Run until the hook stops in this mode."""
        self.arm_from(mode)
        self.resume()
        if not self.at_hook():
            raise Interrupted
        return self.take()

    def arm_from(self, mode: int) -> None:
        """Choose what the hook stops at, for a mode that depends on where the program is now."""
        self.arm(mode)
        if mode in (NEXT, FINISH):
            code = code_of(self.at.frame)
            waits = code and value(f'((PyCodeObject *){code})->co_flags') & inspect.CO_COROUTINE
            gdb.execute(f'set var spyc_from = (_PyInterpreterFrame *){self.at.frame}')
            gdb.execute(f'set var spyc_from_op = {self.at.op}')
            gdb.execute(f'set var spyc_from_waits = {waits}')

    def resume(self, command: str = 'continue') -> None:
        """Let the program run until gdb stops it."""
        while command:
            self._move(command)
            command = self.goes_on_with()

    def goes_on_with(self) -> str:
        """The command that goes on from a stop that is not for the user, or an empty one."""
        if self.signal == 'SIGINT' and self._sent_by_itself():
            return 'signal SIGINT'
        if self.signal:
            raise Interrupted
        if not self._printing_error:
            return ''
        if error := self._uncaught():
            raise Uncaught(error)
        return 'continue'

    def _move(self, command: str) -> None:
        self.signal = ''
        self._printing_error = False
        self.live(True)
        try:
            gdb.execute(command, to_string=True)
        finally:
            self.live(False)
        if not self.running:
            raise Exited

    def _sent_by_itself(self) -> bool:
        """Whether the script sent itself this signal. Ctrl-C comes from the terminal, and is for SPyC."""
        sent = gdb.parse_and_eval('$_siginfo')
        return int(sent['si_code']) <= 0 and int(sent['_sifields']['_kill']['si_pid']) == gdb.selected_inferior().pid

    @staticmethod
    def _uncaught() -> int:
        """The exception that is about to end the script with a traceback, or 0: sys.exit() raises one too."""
        error = gdb.parse_and_eval('tstate->current_exception')
        # Below the script there is one frame, of the interpreter itself.
        if not int(error) or value('(long)tstate->current_frame->previous'):
            return 0
        kind = error['ob_type']
        while int(kind):
            if int(kind) == value('(long)PyExc_SystemExit'):
                return 0
            kind = kind['tp_base']
        return int(error)

    @staticmethod
    def traceback(error: int) -> Iterator[Stop]:
        """Where an exception was raised and its callers, newest first."""
        entry = gdb.parse_and_eval(f'(PyTracebackObject *)((PyBaseExceptionObject *){error})->traceback')
        entries = []
        while int(entry):
            entries.append(entry)
            entry = entry['tb_next']
        for entry in reversed(entries):
            frame = int(entry['tb_frame']['f_frame'])
            code = gdb.parse_and_eval(f'(PyCodeObject *){code_of(frame)}')
            instr = int(code['co_code_adaptive'].address) + int(entry['tb_lasti'])
            yield Stop(frame, instr, 0, read(instr, 1)[0], int(entry['tb_lineno']), 0, False, 0)

    @staticmethod
    def at_hook() -> bool:
        return gdb.newest_frame().name() in INTERNAL

    def take(self) -> Stop:
        """Read the hook's report of the instruction the process stopped at."""
        at = gdb.parse_and_eval('spyc_at')
        fields = ('frame', 'instr', 'stack_pointer', 'op', 'line', 'breakpoint', 'entered', 'seen')
        self.at = Stop(*(int(at[name]) for name in fields))
        return self.at

    def take_from_c(self) -> None:
        """Away from the hook, find the script's frame and instruction from the interpreter's own state."""
        for frame in with_callers(value('(long)spyc_at.tstate->current_frame')):
            owner = value(f'((_PyInterpreterFrame *){frame})->owner')
            if owner != OWNED_BY_INTERPRETER and self.is_user_code(code_of(frame)):
                self.at = begun_in(frame)
                return

    @staticmethod
    def is_user_code(code: int) -> bool:
        return bool(value(f'spyc_is_user_file(((PyCodeObject *){code})->co_filename)'))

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

    def add_break(self, file: str, line: int) -> None:
        if len(self.breaks) == 32:
            raise gdb.GdbError('At most 32 breakpoints. pd removes one')
        if len(os.fsencode(file)) > LONGEST_PATH:
            raise gdb.GdbError('The path of this file is too long')
        self.breaks.append((file, line))
        self._write_breaks()

    def remove_break(self, file: str, line: int) -> None:
        self.breaks.remove((file, line))
        if self.running:  # else start() writes them
            self._write_breaks()

    def _write_breaks(self) -> None:
        for slot, (file, line) in enumerate(self.breaks):
            self._write(f'spyc_break_file[{slot}]', file)
            gdb.execute(f'set var spyc_break_line[{slot}] = {line}')
        gdb.execute(f'set var spyc_breaks = {len(self.breaks)}')
        gdb.execute('set var spyc_breaks_version = spyc_breaks_version + 1')

    # C steps

    def leave_hook(self) -> None:
        """From the hook, return to the eval loop: the instruction's own C code starts here."""
        frame = gdb.newest_frame()
        while frame.name() in INTERNAL:
            frame = frame.older()
        self.run_to(frame)

    def run_to(self, frame: gdb.Frame, command: str = 'continue') -> bool:
        """Finish the functions below this frame. False when the program stopped earlier, in the hook."""
        frame_pc = frame.pc()
        stop = gdb.Breakpoint(f'*{frame_pc}', internal=True)
        try:
            while True:
                self.resume(command)
                command = 'continue'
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
        frame = gdb.newest_frame()
        self._move('next')
        if command := self.goes_on_with():
            self.run_to(frame, command)
