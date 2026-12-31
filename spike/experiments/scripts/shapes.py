from dataclasses import dataclass
import helpers


@dataclass
class Box:
    width: int
    height: int

    @property
    def area(self):
        return self.width * self.height


def counter():
    count = 0

    def add():
        nonlocal count
        count += 1
        return count
    return add


box = Box(3, 4)
print(f'area {box.area:>5}')
tick = counter()
tick()
print(tick(), helpers.double(21))
try:
    {}['missing']
except KeyError as error:
    print('no', error)
finally:
    print('done')
with open('/tmp/x.txt', 'w') as file:
    file.write('hi')
