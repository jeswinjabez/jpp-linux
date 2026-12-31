"""Records a login over SSH, and plays it. It runs on its own, not inside j++: SSH starts it in place of the shell.
Everything goes to a socket of root at once, so the person can't change or delete it. The format is the one of asciinema."""
import json
import os
import pty
import select
import signal
import socket
import struct
import sys
import time

SOCK = "/run/jpp-record.sock"


def size():
    try:
        import fcntl
        import termios
        rows, cols = struct.unpack("HHHH", fcntl.ioctl(0, termios.TIOCGWINSZ, b"\0" * 8))[:2]
        return rows or 24, cols or 80
    except OSError:
        return 24, 80


def main():
    import pwd
    me = pwd.getpwuid(os.getuid())
    asked = os.environ.get("SSH_ORIGINAL_COMMAND", "")
    shell = me.pw_shell or "/bin/sh"
    if asked in ("internal-sftp", "sftp") or asked.endswith("/sftp-server"):
        argv = ["/usr/lib/openssh/sftp-server"]
    elif asked:
        argv = [shell, "-c", asked]
    else:
        argv = [shell]
    name = argv[0] if asked else "-" + os.path.basename(shell)
    rows, cols = size() if os.isatty(0) else (24, 80)
    out = None
    try:
        out = socket.socket(socket.AF_UNIX)
        out.connect(SOCK)
        put(out, {"version": 2, "width": cols, "height": rows, "timestamp": int(time.time()), "title": asked[:300] or "login", "env": {"TERM": os.environ.get("TERM", "")}})
    except OSError:
        out = None
        os.system("logger -p auth.warning -t jpp-record 'a session could not be recorded'")
    if not os.isatty(0):                    # a copy or a single command: only what was asked is kept
        if out:
            put(out, [0.0, "o", f"(ran without a screen: {asked})\r\n"])
            out.close()
        os.execv(argv[0], argv)
    if out:
        sys.stdout.write("This session is recorded.\r\n")
        sys.stdout.flush()
    pid, fd = pty.fork()
    if pid == 0:
        os.execv(argv[0], [name] + argv[1:])
    sys.exit(follow(pid, fd, out))


def put(out, what):
    out.sendall((json.dumps(what) + "\n").encode())


def follow(pid, fd, out):
    """Hands everything on between the person and the shell, and keeps a copy."""
    import fcntl
    import termios
    import tty
    began, left = time.time(), b""

    def resized(*_):
        rows, cols = size()
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        if out:
            try:
                put(out, [round(time.time() - began, 3), "r", f"{cols}x{rows}"])
            except OSError:
                pass
    old = termios.tcgetattr(0)
    resized()
    signal.signal(signal.SIGWINCH, resized)
    try:
        tty.setraw(0, termios.TCSADRAIN)            # what was typed already isn't lost
        watch = [0, fd]
        while True:
            try:
                ready, _, _ = select.select(watch, [], [])
            except InterruptedError:
                continue
            if fd in ready:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    break
                if not data:
                    break
                os.write(1, data)
                if out:
                    left += data
                    cut = len(left)             # a letter can be cut in two
                    while cut and cut > len(left) - 4 and left[cut - 1] & 0xC0 == 0x80:
                        cut -= 1
                    whole = left if not cut or left[cut - 1] < 0xC0 else left if fits(left[cut - 1:]) else left[:cut - 1]
                    left = left[len(whole):]
                    try:
                        put(out, [round(time.time() - began, 3), "o", whole.decode("utf-8", "replace")])
                    except OSError:
                        out = None
            if 0 in ready:
                try:
                    data = os.read(0, 4096)
                except OSError:
                    data = b""
                if not data:                    # the window was closed: the shell hears that when its own end is closed
                    break
                os.write(fd, data)
    finally:
        os.close(fd)
        try:
            termios.tcsetattr(0, termios.TCSADRAIN, old)
        except termios.error:
            pass
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


def fits(letter):
    try:
        letter.decode()
        return True
    except UnicodeDecodeError:
        return False


def play(path, speed):
    """Like a film. Long breaks are shortened to two seconds."""
    at = 0.0
    with open(path) as f:
        next(f)
        for ln in f:
            try:
                t, kind, text = json.loads(ln)
            except ValueError:
                continue
            if kind != "o":
                continue
            time.sleep(min(2.0, max(0.0, t - at)) / speed)
            at = t
            sys.stdout.write(text)
            sys.stdout.flush()
    print("\r\n\x1b[0m(the end)")


if __name__ == "__main__":
    try:
        play(sys.argv[2], float(sys.argv[3])) if sys.argv[1:2] == ["--play"] else main()
    except KeyboardInterrupt:
        print("\x1b[0m")
