"""Makes demo.gif from a real run of `spyc --demo`: python3 record.py [FONT.ttf [BOLD.ttf]]

Types what the guide on the screen says to type, so it needs no changes when the demo changes.
Needs the installed spyc command, and: pip install pillow pyte
"""

import os
import pty
import re
import select
import struct
import sys
import termios
import time
from fcntl import ioctl
from pathlib import Path

import pyte
from PIL import Image, ImageColor, ImageDraw, ImageFont

COLUMNS, ROWS = 100, 44
SIZE = 20  # twice the size in the README, for sharp screens
REGULAR = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'
BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf'
BACKGROUND, FOREGROUND = '#0d1117', '#d1d7e0'
HALVES = {'▀': (0, 1), '▄': (1, 2), '█': (0, 2)}
READ, KEY, LAST = 4500, 220, 7000  # milliseconds


def color(name: str) -> str:
    """SPyC uses colors by number, and pyte gives those as RRGGBB."""
    return FOREGROUND if name == 'default' else f'#{name}'


def wait(terminal: int, stream: pyte.ByteStream, screen: pyte.Screen) -> None:
    """Reads until the prompt is there, and nothing more comes."""
    end = time.monotonic() + 60
    while time.monotonic() < end:
        if select.select([terminal], [], [], 0.5)[0]:
            stream.feed(os.read(terminal, 1 << 16))
        elif screen.display[screen.cursor.y].rstrip() == '(spyc)':
            return
    sys.exit('record.py: no prompt after a minute. The screen:\n' + '\n'.join(screen.display))


class Camera:
    def __init__(self, regular: str = REGULAR, bold: str = BOLD) -> None:
        self.fonts = [ImageFont.truetype(name, SIZE) for name in (regular, bold)]
        self.width = round(self.fonts[0].getlength('M'))
        self.height = round(SIZE * 1.3)
        self.frames: list[Image.Image] = []
        self.times: list[int] = []
        self.colors = {FOREGROUND}

    def shoot(self, screen: pyte.Screen, milliseconds: int) -> None:
        width, height = self.width, self.height
        image = Image.new('RGB', ((COLUMNS + 2) * width, (ROWS + 1) * height), BACKGROUND)
        draw = ImageDraw.Draw(image)
        for y in range(ROWS):
            for x in range(COLUMNS):
                char = screen.buffer[y][x]
                if char.data != ' ':
                    at = ((x + 1) * width, y * height + height // 2)
                    ink = color(char.fg)
                    self.colors.add(ink)
                    if half := HALVES.get(char.data):  # fills its part of the line, as terminals draw it
                        top, bottom = (at[1] + height * part // 2 for part in half)
                        draw.rectangle((at[0], top, at[0] + width - 1, bottom - 1), ink)
                    else:
                        draw.text(at, char.data, ink, self.fonts[char.bold])
        x, y = (screen.cursor.x + 1) * width, screen.cursor.y * height + height // 2
        draw.rectangle((x, y, x + width, y + height - 2), FOREGROUND)
        self.frames.append(image)
        self.times.append(milliseconds)

    def save(self, path: Path) -> None:
        # One palette for all the frames, so that only what changes between them is stored: each color, fading out.
        back = ImageColor.getrgb(BACKGROUND)
        palette = Image.new('P', (1, 1))
        palette.putpalette([
            round(there + (here - there) * step / 15)
            for name in sorted(self.colors)
            for step in range(16)
            for there, here in zip(back, ImageColor.getrgb(name), strict=True)
        ])  # fmt: skip
        first, *rest = (frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in self.frames)
        first.save(path, save_all=True, append_images=rest, duration=self.times, loop=0, optimize=True)


def main() -> None:
    camera = Camera(*sys.argv[1:])
    screen = pyte.Screen(COLUMNS, ROWS)
    stream = pyte.ByteStream(screen)
    child, terminal = pty.fork()
    if not child:
        os.execvp('spyc', ['spyc', '--demo'])
    ioctl(terminal, termios.TIOCSWINSZ, struct.pack('4H', ROWS, COLUMNS, 0, 0))
    while True:
        wait(terminal, stream, screen)
        command = re.findall(r'^Type (\w+) and press Enter', '\n'.join(screen.display), re.MULTILINE)[-1]
        if command == 'q':
            break
        camera.shoot(screen, READ)
        for key in command:
            stream.feed(key.encode())
            camera.shoot(screen, KEY)
        os.write(terminal, command.encode() + b'\n')
    camera.shoot(screen, LAST)
    os.write(terminal, b'q\n')
    os.waitpid(child, 0)
    camera.save(Path(__file__).with_name('demo.gif'))


main()
