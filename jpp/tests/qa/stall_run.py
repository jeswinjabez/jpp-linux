# stands in for /usr/lib/jpp/run.py on a test server: writes down when the screen stands still for more than a second, and where
import os, sys, threading, time, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if sys.stdin.isatty() and len(sys.argv) == 1:
    import curses
    from jpp import ui as U
    state = {"at": time.monotonic(), "armed": False, "app": None}
    def wrap(name, before, after):
        old = getattr(U.Ui, name)
        def new(self, *a, **k):
            state["app"] = self
            if before is not None:
                state["armed"] = before; state["at"] = time.monotonic()
            try:
                return old(self, *a, **k)
            finally:
                state["armed"] = after; state["at"] = time.monotonic()
        setattr(U.Ui, name, new)
    wrap("_key", False, True)
    wrap("breathe", None, True)
    wrap("draw", None, True)
    ident = threading.main_thread().ident
    def watch():
        while True:
            time.sleep(0.2)
            still = time.monotonic() - state["at"]
            if state["armed"] and still > 1.2 and not curses.isendwin():
                f = sys._current_frames().get(ident)
                where = [f"{os.path.basename(x.filename)}:{x.lineno} {x.name}" for x in traceback.extract_stack(f) if "/jpp/" in x.filename or x.name in ("read", "recv", "connect", "poll")][-9:]
                began = state["at"]
                while state["at"] == began and not curses.isendwin():
                    time.sleep(0.1)
                took = time.monotonic() - began
                try:
                    crumbs = " > ".join(state["app"].stack[-1].crumbs)
                except Exception:
                    crumbs = "?"
                with open(f"/tmp/stalls-{os.getuid()}.log", "a") as out:
                    out.write(f"{took:5.1f} s  {crumbs}  |  {' < '.join(reversed(where))}\n")
    threading.Thread(target=watch, daemon=True).start()
from jpp.app import main
if os.environ.get('QA_TRY'):
    from jpp import app as A
    old_back = A.App.go_back
    A.App.go_back = lambda self, *a: (time.sleep(2), old_back(self, *a))[1]
sys.exit(main())
