"""Loaded by gdb: builds the session, shows the first screen and leaves the user at the prompt."""

import fcntl
import os
import struct
import sys
import traceback
from pathlib import Path

import gdb

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import __main__ as libpython  # noqa: E402 - gdb loads libpython.py into its main module
from spyc_inside.commands import PROMPT, Session, move, register  # noqa: E402
from spyc_inside.process import Process  # noqa: E402
from spyc_inside.reader import Reader  # noqa: E402
from spyc_inside.screen import Painter  # noqa: E402

SETTINGS = (
    'confirm off',
    'pagination off',
    'print thread-events off',
    'debuginfod enabled off',
    'disable-randomization off',
    'print inferior-events off',
    'breakpoint pending on',
    'detach-on-fork on',
    'follow-fork-mode parent',
    'history save off',
    'suppress-cli-notifications on',
    'python print-stack none',
    'disassembly-flavor att',
    'step-mode off',
    'width 0',
)


def main() -> None:
    for setting in SETTINGS:
        gdb.execute(f'set {setting}', to_string=True)
    gdb.execute('handle all nostop noprint pass', to_string=True)
    gdb.execute('handle SIGSEGV SIGABRT SIGBUS SIGFPE SIGILL stop print pass', to_string=True)
    gdb.execute('handle SIGINT stop print nopass', to_string=True)
    gdb.prompt_hook = lambda current: PROMPT  # gdb.execute drops the space at the end of a prompt
    environ = dict(os.environ)
    for name in environ:
        if name.startswith('SPYC_'):
            gdb.execute(f'unset environment {name}')
    for name in ('LINES', 'COLUMNS'):
        gdb.execute(f'unset environment {name}')
    room = Path(environ['SPYC_ROOM'])
    commands = environ.get('SPYC_COMMANDS')
    tty = sys.__stdout__.isatty() and not commands

    def live(running: bool) -> None:
        with (room / 'live').open('r+b') as file:
            fcntl.lockf(file, fcntl.LOCK_EX)
            file.write(struct.pack('<bQ', running, (room / 'output').stat().st_size))

    process = Process(environ['SPYC_SCRIPT'], str(room / 'output'), live)
    reader = Reader(libpython, Path(environ['SPYC_SOURCE']))
    painter = Painter(tty and 'NO_COLOR' not in environ, 100)
    session = Session(process, reader, painter, tty)
    register(session)
    move(session, session.start)
    if not commands:
        return
    failed = False
    for line in Path(commands).read_text().splitlines():
        if not (line := line.strip()) or line.startswith('#'):
            continue
        print(f'\n{PROMPT}{line}')
        try:
            gdb.execute(line)
        except gdb.error as error:
            print(error)
            failed = True
        sys.stdout.flush()
    failed = failed or bool(session.raised or process.signal)  # stopped where the script is about to end
    gdb.execute(f'quit {process.exit_status or int(failed)}')


try:
    main()
except Exception:  # noqa: BLE001 - without this gdb would hide the reason and leave a dead prompt
    traceback.print_exc()
    gdb.execute('quit 1')
