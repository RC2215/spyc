class Node:
    def __init__(self, value):
        self.value = value

    def __lt__(self, other):
        return self.value < other.value

    @property
    def double(self):
        return self.value * 2


class Guard:
    def __enter__(self):
        return self

    def __exit__(self, *info):
        return True


def chain(n):
    try:
        yield from range(n)
        yield n
    finally:
        n = 0


def fact(n):
    return 1 if n < 2 else n * fact(n - 1)


async def wait():
    return 5

nodes = sorted(Node(v) for v in (3, 1, 2))
print([node.double for node in nodes], sum(chain(4)), fact(6))
g = chain(3)
next(g)
g.close()
g = chain(3)
next(g)
try:
    g.throw(ValueError('x'))
except ValueError as error:
    print(error)
with Guard():
    raise KeyError('gone')
try:
    wait().send(None)
except StopIteration as stop:
    print(stop.value)
a, *rest = {k: v for k, v in zip('abc', range(3))}.items()
f = lambda *args, **kw: (args, kw)
print(f(1, *rest, x=2), f'{a!r:>9}')
for i in range(60):
    if i % 7 == 0:
        continue
    fact(2)
