"""While j++ waits, and when something cuts in: the clock, Esc, Back, Ctrl+C, a lost connection, red questions."""
from qa import *
B = sys.argv[1] if len(sys.argv) > 1 and __name__ == "__main__" else "f1"
W = "Waiting and interrupting"
SLOW = """import sys; sys.path.insert(0,'/usr/lib/jpp')
from jpp import app, steps, system
def change(ui, target=None, **said):
    steps.carry_out(ui, 'Slow thing?', [steps.Run('qaslow', undo='rmdir /srv/qa-cut-one'), steps.Run('sleep 1; mkdir /srv/qa-cut-two')], 'Done.', [])
def look(ui, target=None, **said):
    ui.say('Looking...'); system.run(['sleep', '15']); ui.page('Found it', 'here it is')
def red(ui, target=None, **said):
    if ui.confirm('Delete shop?', ['It is gone for good.'], 2, yes='Delete it'): ui.say('It is deleted now.')
steps.ACTIONS['sys.time'] = app.ACTIONS['sys.time'] = change
steps.ACTIONS['net.ip'] = app.ACTIONS['net.ip'] = look
steps.ACTIONS['set.about'] = app.ACTIONS['set.about'] = red
app.main()
"""


def start(say="", who="root"):
    t = NOW.get("t")
    if t:
        t.end()
    t = NOW["t"] = J(B, who=who, cmd=["python3", "/tmp/cut.py"])
    if say:
        t.type(say)
        t.key("enter", quiet=0.3, most=2)
        if t.wait("The best one is on top", 10) is not None:
            t.key("enter", quiet=0.2, most=1)
    return t


def clock(t):
    m = re.search(r"\d\d:\d\d:\d\d", t.lines()[0])
    return m and m[0]


@check(W, "Does the clock go on while a job looks for something?")
def _():
    t = start("show my ip address")
    assert t.wait("Looking", 4) is not None, t.text()
    a = []
    for _ in range(8):
        t.read(0.3, 0.5)
        a.append(clock(t))
    assert len(set(a)) >= 3, a
    return f"{a[0]} ... {a[-1]}"


@check(W, "Does Esc end a job that only looks, at once, without an error?")
def _():
    t = start("show my ip address")
    assert t.wait("Looking", 4) is not None, t.text()
    began = time.monotonic()
    t.key("esc", quiet=0.1, most=3)
    t.read(until=lambda: not t.has("Looking"), most=5)
    took = time.monotonic() - began
    assert took < 1 and t.alive() and not t.has("wrong") and not t.has("Stopped"), (took, t.text())
    return f"{took:.2f} s"


@check(W, "Does a click on Back do the same?")
def _():
    t = start("open addresses")
    t.read(0.3, 3)
    t.type("show my ip address")
    t.key("enter", quiet=0.3, most=2)
    t.key("enter", quiet=0.2, most=1)
    assert t.wait("Looking", 4) is not None, t.text()
    began = time.monotonic()
    t.click("\u25c4 Back", dx=3, quiet=0.1)
    t.read(until=lambda: not t.has("Looking"), most=5)
    took = time.monotonic() - began
    assert took < 1.5 and t.alive() and t.crumbs(), (took, t.text())
    return f"{took:.2f} s"


@check(W, "Are letters that somebody types while j++ waits kept for afterwards?")
def _():
    t = start("show my ip address")
    assert t.wait("Looking", 4) is not None, t.text()
    t.type("logs")
    assert t.wait("here it is", 20) is not None, t.text()
    t.read(0.5, 3)
    assert t.has("logs"), t.text()


def cut(who, mode):
    d(B, "rmdir /srv/qa-cut-one /srv/qa-cut-two 2>/dev/null; cat > /tmp/cut_in.py; chmod 644 /tmp/cut_in.py", data=open(HERE + "/cut_in.py").read())
    home = "/root" if who == "root" else "/home/" + who
    many = lambda: int(d(B, f"grep -c qaslow {home}/.local/share/jpp/history.jsonl 2>/dev/null || true") or 0)
    before = many()
    out = d(B, f"cd /tmp; python3 /tmp/cut_in.py {mode}", who=who)
    assert "asked: True" in out, out
    return out, d(B, "ls /srv | grep qa-cut || true").split(), many() - before


for who, how in (("root", "as root"), ("anita", "as a person with sudo")):
    def lost(who=who):
        out, made, noted = cut(who, "hang-up")
        assert made == ["qa-cut-one", "qa-cut-two"] and noted == 1 and "ended: True" in out, (out, made, noted)
    check(W, f"The connection breaks in the middle of a change ({how}): is it finished, and is it in the history?")(lost)
    def esc(who=who):
        out, made, noted = cut(who, "esc")
        assert "said: True" in out and "done: True" in out and len(made) == 2 and noted == 1, (out, made, noted)
    check(W, f"Esc in the middle of a change ({how}): does it say that this is being done now, and finish it?")(esc)
    def ctrl(who=who):
        out, made, noted = cut(who, "ctrl-c")
        assert "stopped: True" in out and not made and noted == 0, (out, made, noted)
    check(W, f"Ctrl+C in the middle of a change ({how}): is everything put back as it was?")(ctrl)


def red():
    t = start()
    t.type("about this server")
    t.key("enter", quiet=0.4, most=3)
    t.read(until=lambda: t.has("Delete shop") or t.has("The best one is on top"), most=20)
    if not t.has("Delete shop"):
        t.key("enter", quiet=0.4, most=3)
    assert t.wait("Delete shop", 20) is not None, t.text()
    return t


@check(W, "A red question (something is deleted for good): nothing has to be typed, and one click isn't enough?")
def _():
    t = red()
    assert not re.search(r"(?i)\btype\b|asks first", t.text()), t.text()
    t.click("Delete it", dx=2)
    t.read(0.4, 2)
    assert t.has("once more") and not t.has("It is deleted"), t.text()


@check(W, "And does the second click do it?")
def _():
    t = NOW["t"]
    time.sleep(0.7)
    t.click("Delete it", dx=2)
    assert t.wait("It is deleted now", 4) is not None, t.text()


@check(W, "Is a double click by accident only one step?")
def _():
    t = red()
    r, c = t.find("Delete it")[0]
    t.mouse(r, c + 2, count=2)
    t.read(0.4, 2)
    assert t.has("once more") and not t.has("It is deleted"), t.text()


@check(W, "Does Esc stop a red question after the first step, with nothing changed?")
def _():
    t = NOW["t"]
    t.key("esc", quiet=0.4)
    assert t.has("Nothing was changed") and not t.has("It is deleted"), t.text()


@check(W, "Does Enter alone never go ahead at a red question?")
def _():
    t = red()
    for _ in range(3):
        time.sleep(0.5)
        t.key("enter", quiet=0.3)
    assert not t.has("It is deleted"), t.text()


@check(W, "Somebody in the group sudo who never needs a password: does j++ not ask for one either?")
def _():
    d(B, "echo 'anita ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/qa; chmod 440 /etc/sudoers.d/qa", ok=True)
    out, made, noted = cut("anita", "esc")
    assert len(made) == 2, out


if __name__ == "__main__":
    d(B, "cat > /usr/local/bin/qaslow; chmod 755 /usr/local/bin/qaslow; echo 'anita ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/qa; chmod 440 /etc/sudoers.d/qa", data="#!/bin/sh\nsleep 6; mkdir /srv/qa-cut-one\n", ok=True)
    d(B, "cat > /tmp/cut.py; chmod 644 /tmp/cut.py", data=SLOW)
    run("wait", sys.argv[2] if len(sys.argv) > 2 else "")
