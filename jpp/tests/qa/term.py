"""A real terminal for j++: starts a command in a pty, understands what it draws, and clicks and types like a person."""
import fcntl, os, pty, re, select, signal, struct, termios, time
import pyte

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
BASE = dict(black="000000", red="cd0000", green="00cd00", brown="cdcd00", blue="0000ee", magenta="cd00cd", cyan="00cdcd", white="e5e5e5")


class Screen(pyte.Screen):
    def report_device_attributes(self, mode=0, **kw):        # xterm.js/PuTTY answer like this
        if mode == 0 and not kw.get("private"):
            self.write_process_input(self.da)
    da = "\x1b[?6c"

    def select_graphic_rendition(self, *attrs, private=False, **kw):
        if not private:
            super().select_graphic_rendition(*attrs)

    def set_mode(self, *modes, **kw):
        if 1049 in modes:                                   # the other screen: programs that use all of it
            self.erase_in_display(2)
        super().set_mode(*modes, **kw)

    def reset_mode(self, *modes, **kw):
        if 1049 in modes:
            self.erase_in_display(2)
            self.cursor_position()
        super().reset_mode(*modes, **kw)

    # what pyte doesn't know, and curses uses: scroll a part up or down, and repeat a letter
    def scroll_up(self, count=1, **kw):
        self._scroll(count or 1, True)

    def scroll_down(self, count=1, **kw):
        self._scroll(count or 1, False)

    def _scroll(self, count, up):
        top, bottom = self.margins or (0, self.lines - 1)
        x, y = self.cursor.x, self.cursor.y
        for _ in range(count):
            if up:
                self.cursor.y = bottom
                self.index()
            else:
                self.cursor.y = top
                self.reverse_index()
        self.cursor.x, self.cursor.y = x, y

    def draw(self, data):
        super().draw(data)
        if data:
            self.last = data[-1]

    def repeat(self, count=1, **kw):
        self.draw(getattr(self, "last", " ") * (count or 1))


class Stream(pyte.ByteStream):
    csi = {**pyte.ByteStream.csi, "S": "scroll_up", "T": "scroll_down", "b": "repeat"}
    events = pyte.ByteStream.events | {"scroll_up", "scroll_down", "repeat"}


class Term:
    def __init__(self, cmd, cols=124, rows=42, env=None, da="\x1b[?6c"):
        self.cols, self.rows = cols, rows
        self.screen = Screen(cols, rows)
        self.screen.da = da
        self.screen.write_process_input = lambda s: self.raw(s)
        self.stream = Stream(self.screen)
        self.sizes, self.copied, self.dead, self.keep, self.obeys = [], [], False, None, False
        self.pid, self.fd = pty.fork()
        if not self.pid:
            os.environ.update({"TERM": "xterm-256color", "LANG": "C.UTF-8", **(env or {})})
            os.execvp(cmd[0], cmd)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def resize(self, cols, rows):
        self.cols, self.rows = cols, rows
        self.screen.resize(rows, cols)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def raw(self, text):
        try:
            os.write(self.fd, text.encode() if isinstance(text, str) else text)
        except OSError:
            self.dead = True

    def read(self, quiet=0.15, most=10.0, until=None):
        """Read what it draws, till nothing comes for quiet seconds, or till until() is true. Gives the seconds it took to the last change."""
        start = last = time.monotonic()
        while True:
            now = time.monotonic()
            if until and until():
                return now - start
            if now - start > most or not until and now - last > quiet:
                return (last if not until else now) - start
            r, _, _ = select.select([self.fd], [], [], 0.02)
            if r:
                try:
                    data = os.read(self.fd, 1 << 16)
                except OSError:
                    data = b""
                if not data:
                    self.dead = True
                    return last - start
                if self.keep is not None:
                    self.keep.append((time.monotonic(), data))
                self.copied += re.findall(rb"\x1b\]52;c;([^\x07]*)\x07", data)
                self.sizes += re.findall(rb"\x1b\[8;(\d+);(\d+)t", data)
                if self.obeys:
                    for r_, c_ in re.findall(rb"\x1b\[8;(\d+);(\d+)t", data):
                        self.resize(int(c_), int(r_))
                data = re.sub(rb"\x1b\]52;c;[^\x07]*\x07|\x1b\[8;\d+;\d+t|\x1b\[>[\d;]*[a-z]|\x1b\[\?[\d;]*[\$][a-z]", b"", data)
                self.stream.feed(data)
                last = time.monotonic()

    KEYS = dict(enter="\r", esc="\x1b", tab="\t", btab="\x1b[Z", up="\x1bOA", down="\x1bOB", right="\x1bOC", left="\x1bOD", home="\x1bOH", end="\x1bOF", pgup="\x1b[5~", pgdn="\x1b[6~", backspace="\x7f", delete="\x1b[3~", f1="\x1bOP", f3="\x1bOR", f5="\x1b[15~")

    def key(self, *names, quiet=0.15, most=10.0):
        t = 0
        for n in names:
            self.raw(self.KEYS.get(n) or (chr(ord(n[1]) & 31) if n.startswith("^") and len(n) == 2 else n))
            t = self.read(quiet, most)
        return t

    def type(self, text, quiet=0.15):
        for ch in text:
            self.raw(ch)
            self.read(0.01, 0.05)
        return self.read(quiet)

    def paste(self, text, quiet=0.2):
        self.raw("\x1b[200~" + text + "\x1b[201~")
        return self.read(quiet)

    def mouse(self, row, col, button=0, count=1, quiet=0.25, most=10.0):
        for _ in range(count):
            if button in (64, 65):
                self.raw(f"\x1b[<{button};{col + 1};{row + 1}M")
            else:
                self.raw(f"\x1b[<{button};{col + 1};{row + 1}M\x1b[<{button};{col + 1};{row + 1}m")
            time.sleep(0.03)
        return self.read(quiet, most)

    def click(self, text, nth=0, button=0, count=1, dx=1, **kw):
        found = self.find(text)
        assert len(found) > nth, f"{text!r} isn't on the screen:\n{self.text()}"
        r, c = found[nth]
        return self.mouse(r, c + min(dx, len(text) - 1), button, count, **kw)

    def lines(self):
        return [ln.rstrip() for ln in self.screen.display]

    def text(self):
        return "\n".join(self.lines())

    def find(self, text):
        """[(row, column)] of a text."""
        out = []
        for r in range(self.rows):
            cells = [(self.screen.buffer[r][c].data[:1], c) for c in range(self.cols)]
            cells = [x for x in cells if x[0]]                  # a wide letter takes two places, and the second one is empty
            line = "".join(x[0] for x in cells)
            at = line.find(text)
            while at >= 0:
                out.append((r, cells[at][1]))
                at = line.find(text, at + 1)
        return out

    def has(self, text):
        return bool(self.find(text))

    def wait(self, text, most=15.0):
        """Until a text is there. Gives the seconds, or None."""
        t = self.read(until=lambda: self.has(text), most=most)
        if not self.has(text):
            return None
        self.read(0.1, 1)
        return t

    @staticmethod
    def rgb(name, usual):
        name = BASE.get(name, name)
        return tuple(int(name[i:i + 2], 16) for i in (0, 2, 4)) if re.fullmatch("[0-9a-fA-F]{6}", name or "") else usual

    def colours(self, r, c):
        ch = self.screen.buffer[r][c]
        fg, bg = self.rgb(ch.fg, (229, 229, 229)), self.rgb(ch.bg, (0, 0, 0))
        return (bg, fg) if ch.reverse else (fg, bg)

    def shot(self, out, size=15):
        from PIL import Image, ImageDraw, ImageFont
        f, fb = ImageFont.truetype(FONT, size), ImageFont.truetype(FONT.replace("Mono.ttf", "Mono-Bold.ttf"), size)
        cw, chh = round(f.getlength("M")), sum(f.getmetrics())
        im = Image.new("RGB", (cw * self.cols, chh * self.rows))
        d = ImageDraw.Draw(im)
        for r in range(self.rows):
            for c in range(self.cols):
                cell = self.screen.buffer[r][c]
                fg, bg = self.colours(r, c)
                if bg != (0, 0, 0):
                    d.rectangle([c * cw, r * chh, c * cw + cw - 1, r * chh + chh - 1], fill=bg)
                if cell.data[:1] > "\u2800" and cell.data[:1] < "\u2900":
                    for b, (i, j) in enumerate(((0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (0, 3), (1, 3))):
                        if (ord(cell.data[0]) - 0x2800) >> b & 1:
                            x, y = c * cw + cw * (.28 + .46 * i), r * chh + chh * (.14 + .24 * j)
                            d.ellipse([x - 1.4, y - 1.4, x + 1.4, y + 1.4], fill=fg)
                elif cell.data.strip():
                    d.text((c * cw, r * chh), cell.data, font=fb if cell.bold else f, fill=fg)
        cur = self.screen.cursor
        if not cur.hidden:
            d.rectangle([cur.x * cw, cur.y * chh + chh - 3, cur.x * cw + cw, cur.y * chh + chh - 1], fill=(0, 255, 0))
        im.save(out)

    def close(self):
        try:
            os.kill(self.pid, signal.SIGKILL)
            os.waitpid(self.pid, 0)
            os.close(self.fd)
        except OSError:
            pass
