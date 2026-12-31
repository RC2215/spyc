"""Run by the built CPython: writes the opcode tables that gdb's own Python, another version, cannot know."""

import dis
import json
import sys

import _opcode_metadata

names = dis.opmap | _opcode_metadata._specialized_opmap
json.dump(
    {
        'opnames': {number: name for name, number in names.items()},
        'base': {special: base for base, group in _opcode_metadata._specializations.items() for special in group},
        'caches': {name: dis._get_cache_size(name) for name in dis.opmap},
        'const': [dis.opname[op] for op in dis.hasconst],
        'name': [dis.opname[op] for op in dis.hasname],
        'local': [dis.opname[op] for op in [*dis.haslocal, *dis.hasfree]],
        'jump': [dis.opname[op] for op in dis.hasjump],
        'compare': list(dis.cmp_op),
        'binary': [symbol for _, symbol in dis._nb_ops],
        'intrinsic1': dis._intrinsic_1_descs,
        'intrinsic2': dis._intrinsic_2_descs,
        'special': dis._special_method_names,
        'common': [c.__name__ if isinstance(c, type) else repr(c) for c in dis._common_constants],
    },
    open(sys.argv[1], 'w'),
)
