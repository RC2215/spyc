"""Random command sequences: SPyC must not fail, and the script must print exactly what it prints alone."""

import os
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

S = '/home/user/spyc/spike/spyc'
H = os.path.expanduser('~/w/home')
env = {**os.environ, 'SPYC_HOME': H}


def one(job):
    script, seed = job
    r = random.Random(seed)
    d = os.path.dirname(script)
    cmds = r.choices(['pn', 'po', 'pf', 'on', 'cdv', 'cn', 'cr', 'finish', 'up'], [6, 3, 1, 8, 9, 5, 2, 1, 1], k=60) + [
        'pc',
        'output',
    ]
    f = tempfile.mktemp()
    open(f, 'w').write('\n'.join(cmds))
    try:
        out = subprocess.run(
            [S, '--commands', f, os.path.basename(script)], cwd=d, env=env, capture_output=True, text=True, timeout=50
        )
    except subprocess.TimeoutExpired:
        return job, 'TIMEOUT', cmds
    text = out.stdout + out.stderr
    alone = subprocess.run(
        [H + '/python/bin/python3.15', '-u', os.path.basename(script)], cwd=d, capture_output=True, text=True
    )
    got = text.split('(spyc) output\n')[-1].strip()
    want = (alone.stdout + alone.stderr).strip()
    bad = [
        l
        for l in text.split('\n')
        if re.search(r'could not draw|Error occurred|Python Exception|Traceback', l) and l not in want
    ]
    if got != want:
        bad.append(f'OUTPUT {got[-200:]!r} != {want[-200:]!r}')
    return job, bad[:3], cmds


T, X = os.path.expanduser('~/w/t/'), os.path.expanduser('~/w/ex/')
scripts = [X + s for s in ('loop.py', 'call.py', 'exc.py', 'getcwd.py', 'exists.py', 'mix.py')] + [
    T + s for s in ('shapes.py', 'boom.py', 'misc.py')
]
a, b = map(int, sys.argv[1:3])
with ThreadPoolExecutor(4) as pool:
    n = 0
    for job, bad, cmds in pool.map(one, [(s, i) for i in range(a, b) for s in scripts]):
        n += 1
        if bad:
            print(os.path.basename(job[0]), job[1], bad)
print(n, 'sessions')
