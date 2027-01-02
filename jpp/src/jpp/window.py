"""The size of the window that j++ runs in. The home screen is made for 124 x 42 letters, so j++ asks the terminal for that when
it opens, and gives back the old size when it closes or opens the Linux shell. PuTTY and the Windows command prompt follow.
Where nothing happens, the same screen is simply drawn smaller."""
import curses
import os
import sys
import time

from .ui import FULL

SIZE = FULL + 1, 42


class Window:
    def __init__(self, on=True):
        self.on = on and not (os.environ.get("TMUX") or os.environ.get("TERM", "").startswith(("screen", "tmux", "linux", "dumb")))
        self.old = self.mine = self.wanted = None   # the size before, the one that came, and the one that j++ asked for

    @staticmethod
    def size():
        try:
            return tuple(os.get_terminal_size(sys.__stdout__.fileno()))
        except (OSError, ValueError, AttributeError):
            return SIZE

    @property
    def fits(self):
        return all(a >= b for a, b in zip(self.size(), SIZE))

    def wish(self):
        """The code that asks for a bigger window, or nothing. A side that is long enough stays."""
        if not self.on or self.fits:
            return b""
        self.old = self.size()
        cols, rows = self.wanted = tuple(max(a, b) for a, b in zip(self.old, SIZE))
        return b"\x1b[8;%d;%dt" % (rows, cols)

    def settle(self, before, patience):
        """Wait until the window has another size than before. False: it didn't change."""
        end = time.monotonic() + patience
        while self.size() == before:
            if time.monotonic() > end:
                return False
            time.sleep(0.03)
        return True

    def asked(self, patience=0.4):
        """After wish() was sent: what came of it. Over a slow line the window may follow later: then it has the wanted size at the end."""
        self.mine = self.size() if self.old and self.settle(self.old, patience) else None

    def _send(self, code):
        try:
            os.write(sys.__stdout__.fileno(), code)
        except (OSError, ValueError, AttributeError):
            pass

    def grow(self):
        """Again, after the Linux shell."""
        code = self.wish()
        if code:
            self._send(code)
            self.asked(0.6)
            if self.mine:
                curses.resizeterm(self.mine[1], self.mine[0])

    def back(self):
        """The old size again, unless somebody made the window bigger or smaller in the meantime."""
        if self.old and self.size() == (self.mine or self.wanted) != self.old:
            now, (cols, rows) = self.size(), self.old
            self._send(b"\x1b[8;%d;%dt" % (rows, cols))
            self.settle(now, 0.4)
        self.old = self.mine = self.wanted = None
