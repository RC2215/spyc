"""The guide of `spyc --demo`: under each screen, what to look at and what to type next.

The spyc command mounts this file as spyc_inside/__init__.py, so the image does not change. It looks only at what is on
the screen, so any command is allowed: a place that is not on the way gets the last text.
"""

import textwrap

from . import screen

AWAY = 'This place is not on the way of the demo. Look around: pn comes back to Python, and again starts over.'


def step(view: screen.View) -> tuple[str, str]:
    """What to say about this screen, and the command that comes next."""
    if view.level == 'end':
        return 'That was the way from Python to Linux and back. Now try a script of your own: spyc my_script.py', 'q'
    if view.level == 'python':
        return {
            1: ('This is the script, stopped before its first line. >> marks what runs next.', 'pn'),
            3: ('os.getcwd() looks like one step. Look at the bytecode instructions that Python made of it.', 'on'),
            4: ('Back in Python. The C string became a Python str, and path holds it: see Locals.', 'pc'),
        }.get(view.python.now, (AWAY, 'pn'))
    if view.python.now != 3:
        return AWAY, 'pn'
    if view.level == 'bytecode':
        return {
            'LOAD_NAME': ('One line, five instructions, each with its own C code. Look at the code of this one.', 'cn'),
            'LOAD_ATTR': ('Instructions pass values on a stack. os is there, and this one takes getcwd from it.', 'on'),
            'PUSH_NULL': ('The function itself is on the stack now, ready for the call.', 'on'),
            'CALL': ('SPyC found the C function behind this call, and its file. Go into it.', 'cdv'),
        }.get(next(name for now, name, *_ in view.ops if now), (AWAY, 'pn'))
    if 'LOAD_NAME' in view.c.title:
        if 'v_o' in dict(view.c_locals):
            return 'The C code found the module os: v_o in C locals. on runs the rest of this instruction.', 'on'
        return 'This is how CPython runs LOAD_NAME. It is about to look up the name os.', 'cn'
    function = view.stack[0][1]
    if function == 'getcwd':
        return 'The bottom: the C library asks Linux for the path. The call stack shows the whole way down.', 'pn'
    if function == 'os_getcwd_impl':
        return 'This is the C function that Python calls for os.getcwd. The next call is one level deeper.', 'cdv'
    line = view.c.lines[view.c.now - 1]
    if function == 'posix_getcwd' and 'getcwd(' in line:
        return 'CPython does not know the path either. Here it calls getcwd() of the C library.', 'cdv'
    if function == 'posix_getcwd' and 'chunk = ' in line:
        return 'This function does the work. cdv skips the preparations and stops at the next call that matters.', 'cdv'
    return AWAY, 'pn'


def lines(painter: screen.Painter, view: screen.View, *sizes: int) -> list[str]:
    text, command = step(view)
    return [
        *screen_lines(painter, view, *sizes),
        painter.title('Demo'),
        *textwrap.wrap(text, painter.width - 2),
        painter.paint('message', f'Type {command} and press Enter'),
    ]


screen_lines = screen.Painter.lines
screen.Painter.lines = lines
