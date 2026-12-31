"""
Which functions that Python code can call does `cdv` skip by name? Run it by the CPython that build.sh made.

skiplists.py DIVE_PY: lists every C function behind a builtin or a method of the standard library that BACKGROUND
matches. `cdv` still stops in one that the script calls itself, but not in one that only runs on the way.
"""

import ast
import ctypes
import importlib
import os
import pkgutil
import re
import subprocess
import sys
import types
from pathlib import Path

M_ML = {types.BuiltinFunctionType: 16, types.MethodDescriptorType: 40, types.ClassMethodDescriptorType: 40}


def background(path):
    for node in ast.parse(Path(path).read_text()).body:
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == 'BACKGROUND':
            return re.compile(node.value.args[0].value, re.VERBOSE)
    sys.exit(f'{path} has no BACKGROUND')


def entries():
    """Name in Python: address of the C function, for every module that can be imported."""
    found = {}

    def add(item, label):
        if offset := M_ML.get(type(item)):
            method = ctypes.c_void_p.from_address(id(item) + offset).value
            found.setdefault(ctypes.c_void_p.from_address(method + 8).value, label)

    dynamic = [m.name for m in pkgutil.iter_modules([p for p in sys.path if p.endswith('lib-dynload')])]
    for name in [*sys.builtin_module_names, *dynamic]:
        if not name.startswith(('_test', '_xx', 'xx', '_ctypes_test')):
            try:
                importlib.import_module(name)
            except ImportError:
                print('not built:', name)
    classes, seen = [object], set()
    while classes:
        cls = classes.pop()
        if cls not in seen:
            seen.add(cls)
            classes += type.__subclasses__(cls)
            for key, item in vars(cls).items():
                add(item, f'{cls.__module__}.{cls.__qualname__}.{key}')
    for module in list(sys.modules.values()):
        for key, item in list(vars(module).items()):
            add(item, f'{module.__name__}.{key}')
    return found


def symbols(path):
    lines = subprocess.run(['nm', '--defined-only', path], capture_output=True, text=True, check=True).stdout
    return {int(a, 16): name for a, kind, name in (line.split() for line in lines.splitlines()) if kind in 'tT'}


def main():
    skipped = background(sys.argv[1])
    found = entries()
    checked, hits = 0, []
    maps = [line.split() for line in Path('/proc/self/maps').read_text().splitlines()]
    for path in {m[5] for m in maps if len(m) > 5 and os.path.realpath(m[5]).startswith(os.path.realpath(sys.prefix))}:
        names = symbols(path)
        known = set(names.values())
        for span, _, offset, *_ in (m for m in maps if len(m) > 5 and m[5] == path):
            start, end = (int(x, 16) for x in span.split('-'))
            for address, label in found.items():
                if start <= address < end:
                    name = names[address - start + int(offset, 16)]
                    checked += 1
                    hits += [(label, n) for n in (name, f'{name}_impl') if n in known and skipped.fullmatch(n)]
    print(checked, 'functions checked,', len({label for label, _ in hits}), 'skipped by name')
    for label, name in sorted(hits):
        print(f'{label}: {name}')


main()
