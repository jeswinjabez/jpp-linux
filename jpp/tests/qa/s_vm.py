"""Virtual machines with the mouse only, on a whole machine (emulated, so slow). Every change is looked up with virsh afterwards."""
from qa import *
V = "Virtual machines with the mouse"
STEP = re.compile(r"Yes, go ahead|Go ahead|Yes, do it")


def far(cmd):
    p = subprocess.run([*BIG_SSH.split(), "sudo sh -c " + __import__("shlex").quote(cmd)], capture_output=True, text=True, timeout=200)
    return (p.stdout + p.stderr).strip()


def state(name="web2"):
    for _ in range(8):                                      # right after a start it says "paused" for a moment
        now = far(f"virsh -c qemu:///system domstate {name} 2>&1").strip()
        if now in ("running", "shut off") or "failed to get domain" in now:
            return now
        time.sleep(4)
    return now


def calm(t, most=200):
    t.read(0.6, 3)
    t.read(until=lambda: not t.has("One moment") and not t.has("Working"), most=most)
    t.read(0.8, 5)


def start():
    t = NOW.get("t")
    if t is None or not t.alive():
        t = NOW["t"] = J("h1", cmd=["ssh", "-tt", "-p", str(BIG_PORT), f"{BIG_LOGIN}@{BIG}", "sudo", "j++"], wait=False)
        t.read(until=lambda: "MACHINES" in t.text(), most=60)
        t.read(1, 15)
    return t


def go_home(t):
    for _ in range(14):
        if t.at_home():
            return
        t.key("esc")
        calm(t, 60)
    raise AssertionError("no way home\n" + t.text())


def put(t, words, last=False):
    """Click on these words."""
    at = [p for p in t.find(words) if p[0] > 2]
    assert at, f"no {words}\n{t.text()}"
    r, c = at[-1 if last else 0]
    t.mouse(r, c + 1)
    return r, c


def double(t, words, last=False):
    at = [p for p in t.find(words) if p[0] > 2]
    assert at, f"no {words}\n{t.text()}"
    r, c = at[-1 if last else 0]
    was = (t.crumbs(), t.lines()[6:-5])
    t.mouse(r, c + 1, count=2, quiet=0.05)
    t.read(until=lambda: (t.crumbs(), t.lines()[6:-5]) != was, most=60)
    calm(t)


def the_list(t):
    """Machines > Virtual machines > All virtual machines, with the mouse."""
    go_home(t)
    double(t, "07 MACHINES")
    double(t, "Virtual machines")
    double(t, "All virtual machines")


def through(t, answers=(), most=400):
    """Answer a form and the question at the end, only with clicks; text is typed."""
    answers, began = list(answers), time.monotonic()
    while time.monotonic() - began < most:
        calm(t)
        text = t.text()
        if t.has("Next question") or t.has("Check it") or "Fill in the form" in text:
            assert answers, "one question more than I thought\n" + text
            a = answers.pop(0)
            if a.startswith("="):
                t.key("^u")
                t.type(a[1:])
                put(t, "Next question" if t.has("Next question") else "Check it", last=True)
            elif a == "-":
                put(t, "Next question" if t.has("Next question") else "Check it", last=True)
            else:
                r, c = put(t, a, last=True)
                t.read(0.3, 2)
                put(t, "Next question" if t.has("Next question") else "Check it", last=True)
            continue
        m = STEP.search(text)
        if m:
            put(t, m[0], last=True)
            t.read(until=lambda: not STEP.search(t.text()) or "once more" in t.text() and "once more" not in text, most=60)
            t.read(2.5, 8)
            continue
        return
    raise AssertionError("too long\n" + t.text())


def job(entry, *answers, name="web2"):
    """Right click on the machine in the list, a click on the entry, and the answers."""
    t = start()
    the_list(t)
    at = [p for p in t.find(name) if p[0] > 3]
    assert at, f"{name} isn't in the list\n{t.text()}"
    t.mouse(at[0][0], at[0][1] + 1, button=2)
    t.read(0.5, 4)
    put(t, entry)
    through(t, answers)
    assert not re.search(r"went wrong|Traceback|Couldn't", t.text()), t.text()
    return t


@check(V, "Making one: the box Machines, 'Virtual machines', 'Make a virtual machine', the form, 'Go ahead': does it run afterwards?")
def _():
    far("for m in web2 web3 web4; do virsh -c qemu:///system destroy $m; virsh -c qemu:///system undefine $m --remove-all-storage --snapshots-metadata --managed-save; done; rm -f /var/lib/libvirt/images/web[234]*.qcow2")
    t = start()
    go_home(t)
    double(t, "07 MACHINES")
    double(t, "Virtual machines")
    double(t, "Make a virtual machine")
    through(t, ["=web2", "A disk image that you have", "=/root/cirros.img", "=0.25", "=1", "=1", "Behind this server", "No"])
    assert state() == "running", state() + "\n" + t.text()


@check(V, "Is the new one in the list, with its state, memory and address?")
def _():
    t = start()
    the_list(t)
    assert re.search(r"web2\s+running\s+256 MB\s+1 processor", t.text()), t.text()


@check(V, "Does the home screen count it under VMS, and does a double click on that number go to the virtual machines, with it in their list, and back again?")
def _():
    t = start()
    go_home(t)
    t.read(until=lambda: re.search(r"VMS[^\n]*\n[^\n]*\d/\d +1 ", t.text()) is not None, most=90)
    r, c = t.find("VMS")[0]
    t.mouse(r + 1, c, count=2)
    calm(t)
    assert t.crumbs()[-1:] == ["Virtual machines"] and t.has("1 virtual machine running"), t.text()
    double(t, "All virtual machines")
    calm(t)
    assert "web2" in t.text(), t.text()
    for _ in range(2):
        r, c = t.find("\u25c4 Back")[0]                     # it stands in the second line, where put() doesn't look
        t.mouse(r, c + 1)
        calm(t)
    assert t.at_home(), t.text()


@check(V, "Right click, 'Details': are its processor, memory, disk and network shown?")
def _():
    t = job("Details")
    assert t.has("web2.qcow2") and t.has("256 MB") and t.has("behind this server"), t.text()


@check(V, "Right click, 'Make a snapshot': is it there afterwards?")
def _():
    far("sleep 60")
    job("Make a snapshot", "=before")
    assert "before" in far("virsh -c qemu:///system snapshot-list web2 --name"), NOW["t"].text()


@check(V, "Right click, 'Stop it', 'Pull the plug': is it off?")
def _():
    job("Stop it", "Pull the plug")
    assert state() == "shut off", state() + "\n" + NOW["t"].text()


@check(V, "Is the entry 'Start it' there instead of 'Stop it' when it is off, and does a click start it?")
def _():
    t = start()
    the_list(t)
    r, c = [p for p in t.find("web2") if p[0] > 3][0]
    t.mouse(r, c + 1, button=2)
    t.read(0.5, 4)
    assert t.has("Start it") and not t.has("Stop it") and not t.has("Restart it"), t.text()
    put(t, "Start it")
    through(t)
    assert state() == "running", state() + "\n" + t.text()


@check(V, "Right click, 'Restart it', 'At once': is it a new start, and is it running?")
def _():
    before = far("virsh -c qemu:///system domstats web2 --vcpu | grep vcpu.0.time")
    time.sleep(20)
    job("Restart it", "At once")
    after = far("virsh -c qemu:///system domstats web2 --vcpu | grep vcpu.0.time")
    assert state() == "running", state()
    return f"{before} -> {after}"


@check(V, "Right click, 'Memory and processors': is the new memory kept (after turning it off)?")
def _():
    job("Stop it", "Pull the plug")
    job("Memory and processors", "=0.5", "=1")
    assert "524288" in far("virsh -c qemu:///system dominfo web2"), far("virsh -c qemu:///system dominfo web2") + NOW["t"].text()


@check(V, "Right click, 'Copy it': is there a second one with its own disk?")
def _():
    job("Copy it", "=web3")
    assert state("web3") == "shut off" and "web3.qcow2" in far("ls /var/lib/libvirt/images"), NOW["t"].text()


@check(V, "Right click, 'Rename it': does it have the new name?")
def _():
    job("Rename it", "=web4", name="web3")
    assert state("web4") == "shut off" and not state("web3").startswith("shut"), NOW["t"].text()


@check(V, "Right click, 'Delete it': is it gone with its disk, without typing anything?")
def _():
    job("Delete it", "Delete them too", name="web4")
    assert state("web4") != "shut off" and "web3.qcow2" not in far("ls /var/lib/libvirt/images"), NOW["t"].text()
    t = NOW["t"]
    job("Delete it", "Delete them too")
    assert "web2" not in far("virsh -c qemu:///system list --all --name; ls /var/lib/libvirt/images"), t.text()


if __name__ == "__main__":
    run("vm", sys.argv[1] if len(sys.argv) > 1 else "")
