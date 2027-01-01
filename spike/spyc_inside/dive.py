"""
Finds the next C function worth seeing.

The calls a function can make are in its machine code. So instead of stepping one machine instruction at a time,
SPyC puts a breakpoint on each call of the current function and lets the process run. At each one it knows, before
the call happens, where it goes, and decides: land on it, look inside it for something better, or let it run.
"""

from __future__ import annotations

import linecache
import os
import re
from dataclasses import dataclass
from functools import cache

import gdb

from .process import EVAL, FINISH, INTERNAL, Interrupted, Process, Stop, per_run, with_callers

LAND, INSIDE, SKIP, OUTSIDE = range(4)

# Only pass the call on: look inside them.
PASS_ON = re.compile(
    r"""_?PyObject_(Vectorcall|VectorcallTstate|VectorcallDictTstate|MakeTpCall|Call|CallNoArgs|CallOneArg|FastCallDictTstate|
            CallMethodOneArg|Call_Prepend)
      | _?PyObject_VectorcallMethod | _PyVectorcall_Call | PyVectorcall_Call | PyCFunction_Call | PyObject_CallFunctionObjArgs
      | (cfunction|method|object|type|wrap|wrapper|slot|vectorcall)_(vectorcall|call|enter_call|descriptor)\w*
      | cfunction_\w+ | method_vectorcall\w* | type_call | type_vectorcall | vectorcall_(maybe|method|unbound)
      | call_method | object_vacall | _PyFunction_Vectorcall | _PyEval_Vector
      | \w+_StackRef(Steal|Borrow|Snew)? | \w+_StackRefSteal\w* | _PyEval_EvalFrame(Default)?""",
    re.VERBOSE,
)
# Memory, reference counts, the GIL, thread state and checks: the same in every call.
# A name belongs here only if no builtin does its work in it. So `PyThread_` is not enough: a thread is started by
# PyThread_start_joinable_thread. Keep each pattern as narrow as that.
BACKGROUND = re.compile(
    r"""PyEval_(Save|Restore|Acquire|Release)Thread | _PyEval_(AcquireLock|ReleaseLock)
      | (drop|take|create)_gil\w* | _?PyThreadState_\w+ | tstate_\w+ | current_fast_\w+ | _?PyGILState_\w+
      | PyThread_(get_thread_ident(_ex)?|tss_\w+|acquire_lock\w*|release_lock|allocate_lock|free_lock|ParseTimeoutArg)
      | _?PyMem_\w+ | _?PyObject_(Malloc|Calloc|Realloc|Free|New|NewVar|Init|InitVar|ClearWeakRefs) | _?PyObject_GC_\w+
      | _Py_(Dealloc|NewReference|NewReferenceNoTotal|MergeZeroLocalRefcount|SetImmortal|ForgetReference)
      | _?Py_(DecRef|IncRef) | _Py_(Enter|Leave|Check|Reached)Recursi\w+
      | _Py_CheckFunctionResult | _Py_HandlePending | check_periodics\w* | cfunction_check_kwargs | method_check_args
      | _?PyErr_(Occurred|Clear|GetRaisedException|SetRaisedException|CheckSignals\w*) | _PyObjectArray_\w+
      | _?PyMutex_(Lock|LockFast|LockFlags|Unlock|IsLocked) | _?PyCriticalSection\w*
      | _PyRecursiveMutex_(Lock|Unlock|IsLockedByCurrentThread) | _Py_FatalError\w* | _?PyUnicode_New
      | _PyType_AllocNoTrack | _?PyType_GenericAlloc | _?PyArg_\w+ | _PyStack_\w+ | PyDTrace\w*
      | gc_(alloc|list_\w+|(get|set|reset)_refs|decref|(is|clear)_collecting)
      | _PyFrame_(?!GetLocals$)\w+ | _PyEval_FrameClearAndPop | _Py_EnsureFuncTstateNotNULL
      | _PyLong_(ExactDealloc|DigitCount) | \w+_dealloc | PyCode_Addr2Line | _PyEvalFramePushAndInit\w*
      | _Py_Specialize_\w+ | _?PyFreeList\w* | maybe_freelist\w* | _Py_atomic\w*""",
    re.VERBOSE,
)
# C library functions that only move memory or support C itself.
LIBRARY_BACKGROUND = re.compile(
    r'_*(w?mem(cpy|move|set|cmp)|(str|wcs)(n?len|n?cmp|n?cpy|n?cat|r?chr|dup|c?spn|pbrk|str|tok(_r)?)'
    r'|malloc|calloc|realloc|free|pthread_(mutex|cond|condattr|attr|key)_\w+|pthread_(self|[gs]etspecific|getattr_np)'
    r'|(h_)?errno_location|ctype_\w+|v?sn?printf|assert_fail|setjmp|sigsetjmp|longjmp|tls_get_addr)(_chk)?|__stack_chk_fail'
)
CALL = re.compile(r'callq?\s+(.*)')
MAX_STOPS = 3000


@dataclass(frozen=True)
class Landing:
    """
    :param kind: LAND for a function of CPython, OUTSIDE for one of another library.
    :param name: The function.
    """

    kind: int
    name: str


@dataclass(frozen=True)
class CCall:
    """
    A call of a function that is written in C.

    :param name: Its name in Python.
    :param entry: The address of the C function that Python calls.
    :param goal: The address of the function that does the work. Often the entry only prepares the arguments for it.
    :param given: How many arguments the call gives, or None when it gives some by name or from a sequence.
    """

    name: str
    entry: int
    goal: int
    given: int | None = None

    @property
    def addresses(self) -> set[int]:
        return {self.entry, self.goal}

    def prepares(self) -> bool:
        """Whether its arguments can need functions that are worth a stop, as far as its machine code tells."""
        calls = [(address, static_target(operand)) for address, operand in calls_in(self.entry)]
        ends = next((address for address, target in calls if target == self.goal), 0)
        return any(address < ends and may_land(target) and self._is_given(address) for address, target in calls)

    def _is_given(self, address: int) -> bool:
        """Whether the call has the argument that is prepared here. The generated code names it, as in args[0]."""
        if self.given is None:
            return True
        row = gdb.find_pc_line(address)
        first = gdb.block_for_pc(self.entry).function.line
        for line in range(row.line, first, -1):
            if found := re.findall(r'args\[(\d+)\]', linecache.getline(row.symtab.fullname(), line)):
                return int(found[-1]) < self.given
        return True

    def waits(self, inner: list[gdb.Frame]) -> bool:
        """Whether the function has not begun, in the C functions between its eval loop and the newest."""
        entered = next((frame for frame in reversed(inner) if start_of(frame) == self.entry), None)
        if entered is None:
            return True
        calls = (address for address, operand in calls_in(self.entry) if static_target(operand) == self.goal)
        return any(address >= entered.pc() for address in calls)


def start_of(frame: gdb.Frame) -> int:
    function = frame.function()
    return int(function.value().address) if function else 0


@per_run
def calls_of(start: int, end: int) -> list[tuple[int, str]]:
    architecture = gdb.newest_frame().architecture()
    found = []
    for item in architecture.disassemble(start, end - 1):
        if match := CALL.match(item['asm']):
            found.append((item['addr'], match[1]))
    return found


def target_of(operand: str) -> int | None:
    """Where a call goes, read before it happens."""
    if direct := static_target(operand):
        return direct
    if register := re.fullmatch(r'\*%(\w+)', operand):
        return int(gdb.parse_and_eval(f'(long)${register[1]}'))
    if memory := re.match(r'\*(-?0x[0-9a-f]+)?\(%(\w+)\)', operand):
        offset = int(memory[1] or '0', 16)
        return int(gdb.parse_and_eval(f'*(long *)((long)${memory[2]} + {offset})'))
    return None


def inside_cpython(symtab: gdb.Symtab) -> str:
    """The file's path in the CPython tree, or an empty string for any other library."""
    path = os.path.normpath(symtab.fullname())
    root = os.environ['SPYC_SOURCE'] + '/'
    return path[len(root) :] if path.startswith(root) else ''


@per_run
def name_at(address: int) -> tuple[str, str]:
    """The function at an address and its source file, both empty when unknown."""
    block = gdb.block_for_pc(address)
    if block and block.function and (file := inside_cpython(block.function.symtab)):
        return block.function.name, file
    text = gdb.execute(f'info symbol {address}', to_string=True).split(' ')[0]
    return ('' if text == 'No' else re.sub(r'@.*', '', text)), ''


def judge(name: str, file: str) -> int:
    if not file:
        if not name or LIBRARY_BACKGROUND.fullmatch(name):
            return SKIP
        return OUTSIDE
    if '/clinic/' in file:
        return INSIDE
    if BACKGROUND.fullmatch(name) or name in INTERNAL:
        return SKIP
    if PASS_ON.fullmatch(name) or file.startswith('Include/'):
        return INSIDE
    return LAND


def in_cpython(frame: gdb.Frame) -> str:
    symtab = frame.find_sal().symtab
    return inside_cpython(symtab) if symtab else ''


@cache
def syscall_name(number: int) -> str:
    text = gdb.execute(f'catch syscall {number}', to_string=True)
    catchpoint, name = re.search(r"Catchpoint (\d+) \(syscall '?([\w?]+)", text).groups()
    gdb.execute(f'delete {catchpoint}')
    return name


def static_target(operand: str) -> int | None:
    match = re.match(r'0x([0-9a-f]+)', operand)
    return behind_stub(int(match[1], 16)) if match else None


@per_run
def behind_stub(address: int) -> int:
    """
    The function of CPython that a call really reaches, or the address as it is.

    An extension module built as a library of its own, such as `math`, calls CPython through a stub: a jump that has
    a name (`PyFloat_AsDouble@plt`) but no source.
    """
    if stub := re.match(r'(\w+)@plt', gdb.execute(f'info symbol {address}', to_string=True)):
        symbol = gdb.lookup_global_symbol(stub[1])
        if symbol and symbol.is_function and inside_cpython(symbol.symtab):
            return int(symbol.value().address)
    return address


def calls_in(address: int) -> list[tuple[int, str]]:
    block = gdb.block_for_pc(address)
    while block.function is None:
        block = block.superblock
    return calls_of(block.start, block.end)


@per_run
def worth_a_look(target: int) -> bool:
    """
    Whether a call can lead to a landing.

    Most header helpers only cast or count references. Leaving them out keeps the process from stopping at them
    thousands of times in a loop.
    """
    verdict = judge(*name_at(target))
    if verdict != INSIDE:
        return verdict != SKIP
    return any(
        (deeper := static_target(operand)) is None or (deeper != target and worth_a_look(deeper))
        for _, operand in calls_in(target)
    )


def may_land(target: int | None) -> bool:
    return target is None or worth_a_look(target)


@per_run
def lines_of(symtab: gdb.Symtab, start: int, end: int) -> list[tuple[int, int]]:
    """The (address, line) pairs of a function. A file's whole table is long, and is read once per function."""
    return sorted((row.pc, row.line) for row in symtab.linetable() if start <= row.pc < end)


class Diver:
    """
    :param process: The program.
    :param code_of_op: Gives the machine code ranges of an opcode's own C code in the eval loop.
    :ivar asked: The addresses of the C functions that the current instruction was asked to call.
    :ivar outside: The place of a call of a C library that the last dive landed on, or 0.
    :ivar ahead: A place in an instruction's own code, and the call that the instruction makes after it.
    """

    def __init__(self, process: Process, code_of_op) -> None:
        self.process = process
        self.code_of_op = code_of_op
        self.asked: set[int] = set()
        self.forget()

    def forget(self) -> None:
        """Forget where the program was, before another run."""
        self.outside = 0
        self.ahead: tuple[int, CCall | None] = 0, None

    def _judge(self, address: int, name: str, file: str) -> int:
        """What to do with a call. The function that the script itself calls is never skipped."""
        verdict = judge(name, file)
        return LAND if verdict == SKIP and address in self.asked else verdict

    def _calls(self, frame: gdb.Frame) -> list[tuple[int, str]]:
        if frame.name() == EVAL:
            return [call for start, end in self.code_of_op(self.process.at.op) for call in calls_of(start, end)]
        return calls_in(frame.pc())

    def dive(self) -> Landing | None:
        """
        Run to the next C function worth seeing that this instruction calls.

        :return: Where it landed, or None when the instruction ended first and the hook stopped the process.
        """
        process = self.process
        points: dict[int, tuple[gdb.Breakpoint, str]] = {}
        frames: list[gdb.Frame] = []

        def look_inside(frame: gdb.Frame) -> None:
            frames.append(frame)
            for address, operand in self._calls(frame):
                target = static_target(operand)
                if address not in points and (target in self.asked or may_land(target)):
                    points[address] = (gdb.Breakpoint(f'*{address}', internal=True), operand)

        frame = gdb.newest_frame()
        # The frames below the eval loop, so that the search goes on in the callers when a function returns.
        while frame is not None and frame.is_valid() and frame.name():
            if in_cpython(frame):
                look_inside(frame)
            if frame.name() == EVAL:
                break
            frame = frame.older()
        # Stopped on a call: it is judged now, unless it is the one the last dive landed on.
        here = gdb.newest_frame().pc()
        judge_here = here in points and here != self.outside
        self.outside = 0
        stops = 0
        try:
            while stops < MAX_STOPS:
                if not judge_here:
                    process.resume()
                judge_here = False
                stops += 1
                if process.at_hook():
                    return None
                frame = gdb.newest_frame()
                if (point := points.get(frame.pc())) is None:
                    raise Interrupted
                if frame not in frames:
                    continue
                if (target := target_of(point[1])) is None:
                    continue
                name, file = name_at(target)
                verdict = self._judge(target, name, file)
                if verdict == OUTSIDE:
                    self.outside = frame.pc()
                    return Landing(OUTSIDE, name)
                if verdict in (LAND, INSIDE):
                    self._enter(target)
                    if verdict == LAND:
                        self._past_prologue()
                        return Landing(LAND, name)
                    look_inside(gdb.newest_frame())
            return Landing(LAND, gdb.newest_frame().name())
        finally:
            for breakpoint, _ in points.values():
                breakpoint.delete()

    def reach(self, call: CCall, loop: gdb.Frame, frame: int) -> Stop | None:
        """
        Run to the function that does the work of a call, without a stop in what prepares its arguments.

        :param loop: The C frame of the eval loop that makes the call.
        :param frame: The Python frame that makes the call.
        :return: None at the function, or the stop in the hook that came before it.
        """
        process = self.process
        self.asked = call.addresses
        process.arm()
        goal = gdb.Breakpoint(f'*{call.goal}', internal=True)
        try:
            while True:
                process.resume()
                if process.at_hook():
                    stop = process.take()
                    if stop.breakpoint or stop.frame == frame or frame not in with_callers(stop.frame):
                        return stop
                    process.arm_from(FINISH)  # Python code that prepares an argument
                elif gdb.newest_frame().pc() != call.goal:
                    raise Interrupted
                elif self._is_made_by(call, loop):
                    self._past_prologue()
                    return None
        finally:
            goal.delete()
            if process.running:
                process.arm()

    @staticmethod
    def _is_made_by(call: CCall, loop: gdb.Frame) -> bool:
        """Whether the function that begins here is of this call, and not of one that prepares its arguments."""
        starts = []
        frame = gdb.newest_frame()
        while frame is not None and frame != loop:
            if frame.name() == EVAL:
                return False
            starts.append(start_of(frame))
            frame = frame.older()
        return frame is not None and starts.count(call.entry) == 1 and starts.count(call.goal) == 1

    def _enter(self, target: int) -> None:
        """From a call to the first machine instruction of its function, through a library's stub if there is one."""
        gdb.execute('stepi', to_string=True)
        if gdb.newest_frame().pc() != target:
            entry = gdb.Breakpoint(f'*{target}', internal=True)
            try:
                self.process.resume()
            finally:
                entry.delete()

    def _past_prologue(self) -> None:
        """
        From a function's first machine instruction to its first line.

        gdb's own step analyses the prologue and can run away in a function whose body starts with a label. The
        prologue can jump, so the next line in the machine code is not always the next one to run.
        """
        frame = gdb.newest_frame()
        line = frame.find_sal().line
        while frame.find_sal().line == line:
            if re.match('call|ret', frame.architecture().disassemble(frame.pc())[0]['asm']):
                return
            gdb.execute('stepi', to_string=True)
            frame = gdb.newest_frame()

    def enter_kernel(self) -> str | None:
        """From a call that leaves CPython, run to its system call and return its name, or None if it made none."""
        frame = gdb.newest_frame()
        after = frame.architecture().disassemble(frame.pc(), count=2)[1]['addr']
        number = int(re.search(r'Catchpoint (\d+)', gdb.execute('catch syscall', to_string=True))[1])
        stop = gdb.Breakpoint(f'*{after}', internal=True)
        try:
            self.process.resume()
            self.outside = 0
            if self.process.at_hook() or gdb.newest_frame().pc() == after:
                return None
            return syscall_name(int(gdb.parse_and_eval('$orig_rax')))
        finally:
            stop.delete()
            if self.process.running:
                gdb.execute(f'delete {number}')
