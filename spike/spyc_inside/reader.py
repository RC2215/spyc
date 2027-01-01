"""Reads the interpreter's state at a stop: instructions, values, names and the function a call will run."""

from __future__ import annotations

import json
import os
import re
import struct
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from itertools import islice
from pathlib import Path

import gdb

from .dive import INSIDE, CCall, in_cpython, judge, name_at
from .process import EVAL, INTERNAL, MASK, OWNED_BY_INTERPRETER, Stop, begun_in, code_of, per_run, read, u64, value
from .screen import MOST_LOCALS

MOST_ROWS = 40  # of the call stack
MOST_FRAMES = 200  # searched for a call that is being prepared
LOCAL = 200  # characters of a variable: the screen cuts them to its width
IMMORTAL = 1 << 31
INLINED = ('CALL_LEN', 'CALL_ISINSTANCE', 'CALL_LIST_APPEND')  # do the work without calling the function
CO_OPTIMIZED = 1


@dataclass
class Op:
    index: int
    name: str
    argument: str
    family: str | None


@dataclass
class Callee:
    """The function a call instruction is about to run."""

    name: str
    language: str
    where: str = ''
    doc: str = ''
    is_python_function: bool = False


@dataclass
class Code:
    address: int
    name: str
    is_function: bool  # not a module or the body of a class
    file: str
    first_line: int
    words: tuple[int, int]
    lines: list[tuple[int, int, int | None]]
    names: list[str]
    local_names: list[str]
    local_count: int


class Reader:
    """
    :param libpython: CPython's own gdb helper module, which prints Python objects.
    :param source: The CPython source tree.
    """

    def __init__(self, libpython, source: Path) -> None:
        self.lib = libpython
        self.tables = json.loads((source / 'spyc_tables.json').read_text())
        self.cases = json.loads((source / 'spyc_cases.json').read_text())
        self.source = source
        self.opnames = {int(number): name for number, name in self.tables['opnames'].items()}
        self.codes: dict[tuple[int, int, int], Code] = {}

    # Code

    def name_of(self, op: int) -> str:
        return self.opnames.get(op, f'opcode {op}')

    def base_of(self, name: str) -> str:
        return self.tables['base'].get(name, name)

    @per_run
    def ranges(self, op: int) -> list[tuple[int, int]]:
        """The machine code of an instruction in the eval loop, and of the generic form it can fall back to."""
        table = struct.unpack('<256Q', read(value(f'(long)&{EVAL}::opcode_targets_table'), 2048))
        starts = sorted(set(table))
        numbers = {name: number for number, name in self.opnames.items()}
        wanted = {op, numbers.get(self.base_of(self.name_of(op)), op)}
        block_end = gdb.lookup_global_symbol(EVAL).value().address
        end_of_loop = gdb.block_for_pc(int(block_end)).end
        return [(table[o], next((s for s in starts if s > table[o]), end_of_loop)) for o in sorted(wanted)]

    def code(self, address: int) -> Code:
        raw = gdb.Value(address).cast(gdb.lookup_type('PyCodeObject').pointer())
        # The address alone is not an identity: a freed code object's memory is used again.
        key = (address, int(raw['co_linetable']), int(raw['co_names']))
        if key in self.codes:
            return self.codes[key]
        size = int(raw['ob_base']['ob_size'])
        start = int(raw['co_code_adaptive'].address)
        table = raw['co_linetable'].cast(gdb.lookup_type('PyBytesObject').pointer())
        # Bytes read here: libpython.py cuts a bytes object at 1000, and its decoder wants characters.
        packed = read(int(table['ob_sval'].address), int(table['ob_base']['ob_size']))
        lines = list(self.lib.parse_location_table(int(raw['co_firstlineno']), map(chr, packed)))
        code = Code(
            address,
            self._string(raw['co_qualname']),
            bool(int(raw['co_flags']) & CO_OPTIMIZED),
            self._string(raw['co_filename']),
            int(raw['co_firstlineno']),
            (start, size),
            lines,
            self._tuple(raw['co_names']),
            self._tuple(raw['co_localsplusnames']),
            int(raw['co_nlocalsplus']),
        )
        self.codes[key] = code
        return code

    def _string(self, pointer) -> str:
        return self.lib.PyUnicodeObjectPtr.from_pyobject_ptr(pointer).proxyval(set())

    def _tuple(self, pointer) -> list[str]:
        return list(self.lib.PyTupleObjectPtr.from_pyobject_ptr(pointer).proxyval(set()))

    def instructions(self, frame: int) -> list[tuple[int, str, int]]:
        """Every instruction of the frame's code as it is now, specialized forms included: index, name, argument."""
        code = self.frame_code(frame)
        start, size = code.words
        raw = read(start, size * 2)
        found = []
        index = extended = 0
        while index < size:
            name = self.name_of(raw[2 * index])
            argument = raw[2 * index + 1] | extended
            base = self.base_of(name)
            if base == 'EXTENDED_ARG':
                extended = argument << 8
            else:
                extended = 0
                found.append((index, name, argument))
            index += 1 + self.tables['caches'].get(base.replace('INSTRUMENTED_', ''), 0)
        return found

    def frame_code(self, frame: int) -> Code:
        return self.code(code_of(frame))

    @staticmethod
    def line_of(code: Code, index: int) -> int | None:
        return next((line for start, end, line in code.lines if start <= index < end), None)

    def nearest_line(self, code: Code, index: int) -> int:
        """The line of an instruction. Where an exception arrives there is none: the line that handles it follows."""
        later = (line for _, end, line in code.lines if end > index and line)
        return next(later, None) or code.first_line

    def ops_of_line(self, stop: Stop) -> list[Op]:
        """The instructions of the current line that are next to the current one."""
        code = self.frame_code(stop.frame)
        current = self.index_of(stop)
        everything = self.instructions(stop.frame)
        at = next((i for i, (index, *_) in enumerate(everything) if index == current), None)
        if at is None:
            return []
        line = self.line_of(code, current)
        low = high = at
        while low > 0 and self.line_of(code, everything[low - 1][0]) == line:
            low -= 1
        while high + 1 < len(everything) and self.line_of(code, everything[high + 1][0]) == line:
            high += 1
        targets = {index: name for index, name, _ in everything}
        ops = []
        for index, name, argument in everything[low : high + 1]:
            base = self.base_of(name)
            text = self.argument_text(code, index, base, argument, targets)
            ops.append(Op(index, name, text, base if base != name else None))
        return ops

    def index_of(self, stop: Stop) -> int:
        return (stop.instr - self.frame_code(stop.frame).words[0]) // 2

    def argument_text(self, code: Code, index: int, name: str, argument: int, targets: dict[int, str]) -> str:
        tables = self.tables
        name = name.replace('INSTRUMENTED_', '')
        if name in tables['const']:
            constants = gdb.Value(code.address).cast(gdb.lookup_type('PyCodeObject').pointer())['co_consts']
            return self.object_text(int(self.lib.PyTupleObjectPtr.from_pyobject_ptr(constants)[argument]))[1]
        if name in tables['name']:
            shift = {'LOAD_GLOBAL': 1, 'LOAD_ATTR': 1, 'LOAD_SUPER_ATTR': 2, 'IMPORT_NAME': 2}.get(name, 0)
            return code.names[argument >> shift]
        if re.fullmatch(r'(LOAD|STORE)_FAST(_BORROW)?_(LOAD|STORE)_FAST(_BORROW)?', name):
            return f'{code.local_names[argument >> 4]}, {code.local_names[argument & 15]}'
        if name in tables['local']:
            return code.local_names[argument]
        if name in tables['jump']:
            sign = -1 if 'BACKWARD' in name or name == 'END_ASYNC_FOR' else 1
            target = index + 1 + tables['caches'].get(name, 0) + sign * argument
            line = self.line_of(code, target)
            return f'to {targets.get(target, "?")}' + (f' (line {line})' if line else '')
        special = {
            'BINARY_OP': ('binary', argument),
            'COMPARE_OP': ('compare', argument >> 5),
            'CALL_INTRINSIC_1': ('intrinsic1', argument),
            'CALL_INTRINSIC_2': ('intrinsic2', argument),
            'LOAD_SPECIAL': ('special', argument),
            'LOAD_COMMON_CONSTANT': ('common', argument),
        }
        if name in special:
            table, at = special[name]
            return str(tables[table][at])
        if name == 'IS_OP':
            return 'is not' if argument else 'is'
        if name == 'CONTAINS_OP':
            return 'not in' if argument else 'in'
        if name in ('CALL', 'CALL_KW'):
            return f'{argument} argument' + ('' if argument == 1 else 's')
        if name.startswith('RESUME') or (not argument and name != 'LOAD_SMALL_INT'):
            return ''
        return str(argument)

    # Values

    @staticmethod
    def count(size: str, argument: int) -> int:
        """How many stack slots an expression in bytecodes.c means, such as "oparg & 1"."""
        return eval(size.replace('/', '//'), {'__builtins__': {}}, {'oparg': argument})  # noqa: S307

    def effect(self, name: str, argument: int) -> tuple[list[str], list[str]]:
        """The names of the values the instruction takes and leaves, deepest first."""

        def expand(items: list[list[str]]) -> list[str]:
            names = []
            for item, size in items:
                count = self.count(size, argument)
                label = '' if item == 'unused' else item
                names += [label if count == 1 else f'{label}[{i}]' if label else '' for i in range(max(count, 0))]
            return names

        case = self.cases.get(name.replace('INSTRUMENTED_', ''))
        return (expand(case['inputs']), expand(case['outputs'])) if case else ([], [])

    def raw_stack(self, stop: Stop) -> list[int]:
        """The value stack's slots, deepest first."""
        code = self.frame_code(stop.frame)
        base = stop.frame + self._offset('localsplus') + 8 * code.local_count
        count = (stop.stack_pointer - base) // 8
        return list(struct.unpack(f'<{count}Q', read(base, 8 * count))) if 0 < count < 10000 else []

    @cache
    def _offset(self, member: str) -> int:
        return value(f'(long)&((_PyInterpreterFrame *)0)->{member}')

    def slot_text(self, bits: int) -> tuple[str, str, str]:
        """The type, text and note of a stack slot."""
        if bits & 3 == 3:
            signed = bits - (1 << 64) if bits >> 63 else bits
            return 'number', str(signed >> 2), 'a plain C number, not an object'
        if bits & MASK == 0:
            return '', 'NULL', ''
        kind, text = self.object_text(bits & MASK)
        count = struct.unpack('<I', read(bits & MASK, 4))[0]
        return kind, text, 'immortal' if count & IMMORTAL else ('borrowed' if bits & 1 else '')

    def slots_text(self, first: gdb.Value, count: int) -> str:
        """The stack slots that a C pointer points to."""
        return '[' + ', '.join(self.slot_text(int(first[i]['bits']))[1] for i in range(count)) + ']'

    def object_text(self, address: int, limit: int = 60) -> tuple[str, str]:
        try:
            pointer = gdb.Value(address).cast(gdb.lookup_type('PyObject').pointer())
            name = pointer['ob_type']['tp_name'].string()
        except (gdb.error, UnicodeDecodeError):
            return '?', '?'
        try:
            text = self.lib.PyObjectPtr.from_pyobject_ptr(pointer).get_truncated_repr(limit)
        except Exception:  # noqa: BLE001 - an object under construction can be unreadable
            text = f'<{name}>'
        text = clean_repr(text).replace('...(truncated)', '...')
        return name.rpartition('.')[2], text.replace('\n', '\\n')

    def locals(self, stop: Stop) -> list[tuple[str, str]]:
        """The first variables of the frame. One more than MOST_LOCALS means that there are others."""
        return list(islice(self.variables(stop), MOST_LOCALS + 1))

    def variables(self, stop: Stop) -> Iterator[tuple[str, str]]:
        code = self.frame_code(stop.frame)
        if code.name == '<module>':
            names = gdb.parse_and_eval(f'((_PyInterpreterFrame *){stop.frame})->f_globals')
            hidden = {'function', 'type', 'module', 'builtin_function_or_method'}
            for key, item in self.lib.PyDictObjectPtr.from_pyobject_ptr(names).iteritems():
                name = str(key.proxyval(set()))
                if name.startswith('__'):
                    continue
                kind, text = self.object_text(int(item._gdbval), LOCAL)
                if kind not in hidden:
                    yield name, text
            return
        base = stop.frame + self._offset('localsplus')
        for i, bits in enumerate(struct.unpack(f'<{code.local_count}Q', read(base, 8 * code.local_count))):
            if bits & MASK:
                kind, text = self.object_text(bits & MASK, LOCAL)
                if kind == 'cell':
                    inside = value(f'(long)((PyCellObject *){bits & MASK})->ob_ref')
                    text = self.object_text(inside, LOCAL)[1] if inside else 'not set'
                yield code.local_names[i], text

    # Functions

    def callee(self, stop: Stop, name: str, argument: int) -> Callee | None:
        """What a call instruction is about to run, read before it runs."""
        address = self._callable(stop, name, argument)
        return self.describe(address) if address else None

    def c_call(self, stop: Stop, name: str, argument: int) -> CCall | None:
        """The C function that a call instruction runs."""
        address = 0 if name in INLINED else self._callable(stop, name, argument)
        if not address or (table := self._method_table(address, self.object_text(address)[0])) is None:
            return None
        entry = int(table['ml_meth'])
        symbol = self._implementation(entry)
        goal = int(symbol.value().address) if symbol else entry
        return CCall(table['ml_name'].string(), entry, goal, argument if self.base_of(name) == 'CALL' else None)

    def preparing(self) -> tuple[CCall, gdb.Frame, Stop] | None:
        """
        The innermost call whose arguments are being prepared, which means that its function has not begun. With the C
        frame of its eval loop, and its instruction.

        Preparing can run Python code, such as __fspath__(), and that can make calls of its own.
        """
        inner: list[gdb.Frame] = []
        for c_frame, frame in islice(self._frames(value('(long)spyc_at.tstate->current_frame')), MOST_FRAMES):
            if not frame:
                inner.append(c_frame)
                continue
            if inner and inner[0].name() not in INTERNAL:
                at = begun_in(frame)
                is_call = at.stack_pointer and self.base_of(self.name_of(at.op)).startswith('CALL')
                if is_call and (call := self.c_call(at, *self.operation(at))) and call.waits(inner):
                    return call, c_frame, at
            inner = []
        return None

    def operation(self, at: Stop) -> tuple[str, int]:
        """The name of an instruction and its argument."""
        index = self.index_of(at)
        return self.name_of(at.op), next((a for i, _, a in self.instructions(at.frame) if i == index), 0)

    def _callable(self, stop: Stop, name: str, argument: int) -> int:
        """The object that a call instruction is about to call, or 0. For a bound method, the function in it."""
        if self.base_of(name) not in ('CALL', 'CALL_KW', 'CALL_FUNCTION_EX'):
            return 0
        slots = self.raw_stack(stop)
        taken = len(self.effect(name, argument)[0])
        address = slots[-taken] & MASK if taken <= len(slots) else 0
        while address and self.object_text(address)[0] == 'method':
            address = value(f'(long)((PyMethodObject *){address})->im_func')
        return address

    @staticmethod
    def _method_table(address: int, kind: str) -> gdb.Value | None:
        """The PyMethodDef of a function that is written in C."""
        if kind == 'builtin_function_or_method':
            return gdb.parse_and_eval(f'((PyCFunctionObject *){address})->m_ml')
        if kind == 'method_descriptor':
            return gdb.parse_and_eval(f'((PyMethodDescrObject *){address})->d_method')
        return None

    def describe(self, address: int) -> Callee:
        kind, text = self.object_text(address)
        if (table := self._method_table(address, kind)) is not None:
            entry = int(table['ml_meth'])
            if symbol := self._implementation(entry):
                place = f'{symbol.name}  {short_path(symbol.symtab.filename)}:{symbol.line}'
            else:
                place = name_at(entry)[0]
            doc = table['ml_doc'].string() if int(table['ml_doc']) else ''
            return Callee(table['ml_name'].string(), 'C', place, first_sentence(doc))
        if kind == 'function':
            function = gdb.parse_and_eval(f'(PyFunctionObject *){address}')
            code = self.code(int(function['func_code']))
            doc = self.object_text(int(function['func_doc']), 300)[1].strip('\'"')
            place = f'{short_path(code.file)}:{code.first_line}'
            return Callee(f'{code.name}()', 'Python', place, '' if doc == 'None' else first_sentence(doc), True)
        if kind == 'type' or text.startswith('<type'):
            heap = value(f'((PyTypeObject *){address})->tp_flags') & (1 << 9)
            name = gdb.parse_and_eval(f'(PyTypeObject *){address}')['tp_name'].string()
            return Callee(f'{name}(...), which creates an object of this class', 'Python' if heap else 'C')
        return Callee(f'an object of type {kind}', '?')

    @per_run
    def _implementation(self, address: int) -> gdb.Symbol | None:
        """The C function at an address. A generated argument-parsing wrapper gives the function it wraps."""
        block = gdb.block_for_pc(address)
        symbol = block.function if block else None
        if symbol and '/clinic/' in symbol.symtab.filename:
            return gdb.lookup_static_symbol(f'{symbol.name}_impl') or symbol
        return symbol

    # Stacks

    def python_row(self, frame: int, instr: int) -> tuple[str, str, str]:
        """A row of the call stack: a Python function, and the instruction that it is at."""
        code = self.frame_code(frame)
        line = self.nearest_line(code, (instr - code.words[0]) // 2)
        return 'py', code.name, f'{short_path(code.file)}:{line}'

    def call_stack(self, stop: Stop) -> list[tuple[str, str, str]]:
        """Newest first: (c or py, function, place). C and Python functions as they really call each other."""
        rows = []
        # RETURN_VALUE clears the frame before the instruction is over: from there on, its caller is the newest.
        frame = stop.frame if code_of(stop.frame) else value('(long)spyc_at.tstate->current_frame')
        for c_frame, frame in self._frames(frame):
            name = c_frame.name()
            if frame:
                instr = stop.instr if frame == stop.frame else u64(frame + self._offset('instr_ptr'))
                rows.append(self.python_row(frame, instr))
            elif name and name not in INTERNAL and not hidden_in_stack(c_frame):
                sal = c_frame.find_sal()
                place = f'{short_path(sal.symtab.filename)}:{sal.line}' if sal.symtab else 'C library'
                rows.append(('c', name, place))
            if len(rows) == MOST_ROWS:
                break
        # What started the script is the same for every script.
        while rows and rows[-1][0] == 'c':
            rows.pop()
        return rows

    def _frames(self, frame: int) -> Iterator[tuple[gdb.Frame, int]]:
        """
        The frames as they really call each other, newest first. A C function is (its frame, 0), and a Python function
        is (the C frame of the eval loop that runs it, its frame).

        :param frame: The newest Python frame.
        """
        c_frame = gdb.newest_frame()
        while c_frame is not None and frame:
            if c_frame.name() == EVAL:
                while frame and self.owner(frame) != OWNED_BY_INTERPRETER:
                    yield c_frame, frame
                    frame = u64(frame + self._offset('previous'))
                frame = u64(frame + self._offset('previous')) if frame else 0
            else:
                yield c_frame, 0
            c_frame = c_frame.older()

    def owner(self, frame: int) -> int:
        return read(frame + self._offset('owner'), 1)[0]


def clean_repr(text: str) -> str:
    return re.sub(r' at remote 0x[0-9a-f]+', '', text)


def hidden_in_stack(frame: gdb.Frame) -> bool:
    return bool(file := in_cpython(frame)) and judge(frame.name(), file) == INSIDE


def first_sentence(doc: str) -> str:
    """The first sentence of a docstring, without the signature that builtins put first."""
    doc = doc.replace('\\n', '\n').partition('--\n\n')[2] or doc.replace('\\n', '\n')
    return ' '.join(doc.strip().split('\n\n')[0].split()).split('. ')[0][:200]


def real_path(path: str) -> str:
    """The source of a module that is built into the interpreter, such as <frozen genericpath>."""
    if match := re.fullmatch(r'<frozen ([\w.]+)>', path):
        name = match[1].replace('.', '/')
        for file in (f'{name}.py', f'{name}/__init__.py'):
            if os.path.exists(found := f'{os.environ["SPYC_SOURCE"]}/Lib/{file}'):
                return found
    return path


def short_path(path: str) -> str:
    here = os.getcwd()
    path = real_path(path)
    path = os.path.normpath(path)
    if path.startswith(here + '/'):
        return path[len(here) + 1 :]
    match = re.search(r'(?:^|/)((?:Lib|Python|Objects|Modules|Include|Parser)/.*|lib/python[\d.]+/.*)$', path)
    return match[1] if match else path
