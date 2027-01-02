"""Runs in the server: opens j++ in a terminal, starts a slow change, and hangs up in the middle of it, like a lost ssh connection."""
import fcntl, os, pty, select, struct, sys, termios, time
pid, fd = pty.fork()
if pid == 0:
    os.environ.update(TERM="xterm-256color", LANG="C.UTF-8")
    os.execvp("python3", ["python3", "/tmp/cut.py"])
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 42, 124, 0, 0))
seen = b""
def read(t, until=None):
    global seen
    end, got = time.time() + t, b""
    while time.time() < end:
        if select.select([fd], [], [], 0.1)[0]:
            try: got += os.read(fd, 65536)
            except OSError: break
        if until and until in got: break
    seen += got
    return got
read(12, b"MACHINES"); read(1)
os.write(fd, b"what time is it"); read(0.5); os.write(fd, b"\r"); g = read(3)
if b"Slow thing" not in g: os.write(fd, b"\r"); g = read(3)
print("asked:", b"Slow thing" in g)
os.write(fd, b"y"); read(2)
mode = sys.argv[1]
if mode == "esc":
    os.write(fd, b"\x1b"); g = read(1.5); print("said:", b"being done right now" in g); g = read(8); print("done:", b"Done." in g)
elif mode == "ctrl-c":
    os.write(fd, b"\x03"); g = read(4); print("stopped:", b"Stopped." in g)
print("still running:", os.waitpid(pid, os.WNOHANG)[0] == 0)
os.close(fd)
time.sleep(9)
print("ended:", os.waitpid(pid, os.WNOHANG)[0] == pid)
