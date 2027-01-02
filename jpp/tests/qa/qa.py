"""The QA checks of j++: every check is a question that a person could ask, answered on a real terminal."""
import atexit, json, os, re, subprocess, sys, time, traceback, uuid
from where import *
sys.path[:0] = [HERE, HERE + "/../../src"]
from term import Term
O = WORK + "/"
os.makedirs(O, exist_ok=True)
CHECKS = []
NOW = {}


def check(area, question):
    def keep(fn):
        CHECKS.append((area, question, fn))
        return fn
    return keep


def d(box, cmd, ok=False, who="root", data=None, most=300):
    """A command in a server."""
    p = subprocess.run(["docker", "exec", "-i", "-u", who, "-e", "LANG=C.UTF-8", box, "bash", "-c", cmd], capture_output=True, text=True, input=data or "", timeout=most)
    if ok and p.returncode:
        raise AssertionError(f"{cmd}: {p.returncode} {p.stdout}{p.stderr}")
    return (p.stdout + p.stderr).strip()


class J(Term):
    """j++ in a server, in a real terminal."""
    def __init__(self, box, size=(124, 42), who="root", env=(), da="\x1b[?6c", cmd=None, wait=True, term="xterm-256color", obeys=False):
        self.box, self.mark = box, "JPPQA=" + uuid.uuid4().hex[:10]
        home = "/root" if who == "root" else "/home/" + who
        began = time.monotonic()
        super().__init__(["docker", "exec", "-it", "-e", "TERM=" + term, "-e", "LANG=C.UTF-8", "-e", self.mark, *sum((["-e", e] for e in env), []), "-u", who, "-w", home, box, *(cmd or ["j++"])], *size, da=da)
        self.obeys = obeys
        atexit.register(self.end)
        if wait:
            self.up = self.read(until=lambda: "MACHINES" in self.text() or "Machines" in self.text(), most=20)
            self.up = time.monotonic() - began
            self.read(0.4, 3)

    def end(self):
        """Away with it, also in the server."""
        if self.mark:
            subprocess.run(["docker", "exec", self.box, "bash", "-c", f"for p in $(grep -lz {self.mark} /proc/[0-9]*/environ 2>/dev/null | cut -d/ -f3); do kill -9 $p; done"], capture_output=True)
            self.mark = ""
            self.close()

    def inside(self):
        """The number of its process in the server."""
        return d(self.box, f"for p in $(pgrep -f 'jpp/run.py|jpp.app'); do tr '\\0' '\\n' < /proc/$p/environ 2>/dev/null | grep -q {self.mark} && echo $p; done").split()[0]

    def alive(self):
        self.read(0.05, 0.3)
        return not self.dead

    def crumbs(self):
        """Home > Websites > Sites, as list"""
        for ln in self.lines()[:5]:
            if "\u203a" in ln and "Home" in ln:
                return [p.strip() for p in re.split(r"\s{2,}", ln[ln.index("Home"):])[0].split("\u203a")]
        return []

    def at_home(self):
        """A question of a job can stand below the boxes of home: then the line at the top names the job."""
        return not self.crumbs() and any(w in self.text() for w in ("SERVER OVERVIEW", "ONLINE", "FAVORITES"))

    def home(self):
        for _ in range(12):
            if self.at_home() and not self.has("Esc no"):
                self.read(0.25, 2)                      # an answer that comes late opens its list after this
                self.read(until=lambda: not self.has("One moment"), most=20)
                if self.at_home() and not self.has("Esc no"):
                    break
            self.read(until=lambda: not self.has("This is being done right now"), most=60)             # a job that works on the server is not stopped by Esc
            self.key("esc", quiet=0.12, most=2)
        else:
            raise AssertionError("no way home:\n" + self.text())
        self.read(0.1, 1)


def boxes_ok(t):
    """Every box is closed, and its sides are straight."""
    lines = ["".join(t.screen.buffer[r][c].data[:1] or "\0" for c in range(t.cols)) for r in range(t.rows)]       # one letter for each place, also where a wide one takes two
    many = 0
    for r, ln in enumerate(lines):
        for c, ch in enumerate(ln):
            if ch in "\u256d\u250c":
                end = next((i for i in range(c + 1, t.cols) if ln[i] in "\u256e\u2510"), None)
                assert end, f"row {r + 1}: a box isn't closed at the right\n{t.text()}"
                down = r + 1
                while down < t.rows and lines[down][c] in "\u2502\u2588" and lines[down][end] in "\u2502\u2588":
                    down += 1
                assert down >= t.rows or lines[down][c] in "\u2570\u2514" and lines[down][end] in "\u256f\u2518", f"row {down + 1}: the box from row {r + 1}, column {c + 1} isn't straight\n{t.text()}"
                many += 1
    return many


def run(name, only=""):
    """only: a pattern, or "again": the ones that weren't all right the last time; the others keep their result."""
    os.makedirs(O + "results", exist_ok=True)
    main, kept = O + f"results/{name}.jsonl", {}
    if only == "again":
        for ln in open(main):
            x = json.loads(ln)
            if x["ok"] and any(x["question"] == q for _, q, _ in CHECKS):
                kept[x["question"]] = x
        only = ""
    out = open(O + f"results/{name}{'-' + re.sub('[^a-z0-9]+', '-', only.lower()) if only else ''}.jsonl", "w")
    bad = done = 0
    for n, (area, question, fn) in enumerate(CHECKS, 1):
        if question in kept:
            out.write(json.dumps({**kept[question], "n": n}) + "\n")
            continue
        if only and not re.search(only, area + " " + question + " " + fn.__name__):
            continue
        began, ok, note = time.monotonic(), True, ""
        done += 1
        try:
            note = fn() or ""
        except AssertionError as e:
            ok, note = False, str(e) or traceback.format_exc()[-600:]
        except Exception:
            ok, note = False, traceback.format_exc()[-900:]
        if not ok:
            bad += 1
            t = NOW.get("t")
            if isinstance(t, Term):                             # one failure mustn't bring others with it
                try:
                    t.home()
                except (AssertionError, OSError):
                    t.end()
                    NOW.pop("t", None)
        out.write(json.dumps({"suite": name, "n": n, "area": area, "question": question, "ok": ok, "note": str(note), "seconds": round(time.monotonic() - began, 2)}) + "\n")
        out.flush()
        print(("ok   " if ok else "BAD  ") + f"{n} {area}: {question}" + (f"   [{str(note).splitlines()[0][:150]}]" if note else ""), flush=True)
    print(f"{name}: {len(CHECKS)} checks, {done} done now, {len(kept)} kept, {bad} bad")
