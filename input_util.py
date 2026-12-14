import os
import sys

SLCT = (30, 30, 255)

line = lambda msg, color = "\033[38;2;255;255;255m": print(color + msg)


def clear():
    os.system("cls" if os.name == "nt" else "clear")


def color(r, g, b):
    return f"\033[38;2;{r};{g};{b}m"


def _getch():
    if sys.platform == 'win32':
        import msvcrt
        return msvcrt.getwch()
    else:
        import termios
        import tty

        fd = sys.stdin.fileno()
        old_settings = termios.tcgetattr(fd)
    try:
        tty.setraw(sys.stdin.fileno())
        ch = sys.stdin.read(1)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
    return ch


def ask(header: str, variants: tuple | list):
    index = 0
    corr = []
    max = len(variants)
    def render(index):
        clear()
        line(header)
        for i, msg in enumerate(variants):
            line(msg, color(*SLCT) if index == i else color(255, 255, 255))

    render(index)
    while True:
        char = _getch()

        if char == '\x1b' or char == '[' or char == 'A' or char == 'B':
            corr.append(char)

        cl = len(corr)
        if cl == 3 and corr[0] == '\x1b' and corr[1] == '[':
            index = (index + (-1 if corr[2] == 'A' else 1)) % max
            clear()
            render(index)
        if cl > 2:
            corr = []
    
        if char == '\r':
            return index
