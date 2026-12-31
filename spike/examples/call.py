def add(a, b):
    return a + b


def countdown(n):
    while n:
        yield n
        n -= 1


x = add(1, 2)
x = add(x, 3)
x = add(x, 4)
total = 0
for n in countdown(3):
    total += n
print(sorted([3, 1, 2], key=lambda v: -v), x, total)
