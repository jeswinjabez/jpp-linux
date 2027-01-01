"""The Live view: what is measured, how it is shown, and what the right mouse button does. And the window that grows."""
import os
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

from test_mouse import app, code, find
from jpp import liveview, menus, spec, system, theme, window
from jpp.things import Thing

SIZES = ((18, 50), (20, 60), (24, 80), (30, 100), (42, 124), (60, 220))


def view(rows=42, cols=124, many=60):
    """The Live view with programs that are made up."""
    a = app(rows, cols)
    a.running = "proc.top"
    w = liveview.Window(a)
    m = w.meter
    m.cpus.extend(range(101))
    m.mems.extend(range(101))
    m.disks.extend(range(0, 10 ** 9, 10 ** 7))
    m.nets.extend([0] * 50)
    m.total, m.used, m.cores, m.load = 16 * 10 ** 9, 15 * 10 ** 9, 128, 120.5
    m.reading, m.writing, m.coming, m.going = 123456789012, 0, 98765432, 1
    for i in range(many):
        p = liveview.Program(100 + i, i, f"owner-with-a-long-name{i}", 1000, f"program{i}-with-a-very-long-name", "x", "" if i % 3 else f"service{i}-with-a-long-name")
        p.cpu, p.mem, p.disk, p.old = 100 - i, (i + 1) * 2 * 10 ** 8, None if i % 2 else i * 10 ** 6, 10 ** i % 10 ** 8
        m.programs[p.pid] = p
    return w


class Look(unittest.TestCase):
    def setUp(self):
        self.addCleanup(theme.characters, "square")

    def test_everything_fits_its_box_at_every_size(self):
        for size in SIZES:
            for corners, fine in (("round", True), ("square", False), ("plain", False)):
                for many in (0, 3, 60):
                    w = view(*size, many=many)
                    theme.characters(corners, fine)
                    for sort in liveview.SORTS:
                        w.order(sort)
                        w.draw()                        # Paper complains about everything outside the window, and about text over text
                        for h in (3, 9, 14, 20, 30):
                            for wide in (48, 58, 78, 98, 122, 160):
                                rows = w.body(wide, h)
                                self.assertEqual({sum(len(t) for t, _ in r) for r in rows if r}, {wide}, (size, sort, h, wide))
                                self.assertLessEqual(len(rows), max(h, 4))

    def test_sorting_with_the_keys_the_buttons_and_the_first_line(self):
        w = view()
        top = w.draw()
        self.assertEqual(w.shown[0].pid, 100)
        w.press("by-memory")
        w.draw()
        self.assertEqual(w.shown[0].pid, 159)
        w.press("right")
        w.draw()
        self.assertEqual((w.sort, w.shown[0].pid), ("disk", 158))
        y, x = find(w.ui, "MEMORY  ")
        y, x = next((y, ln.index("MEMORY")) for y, ln in enumerate(w.ui.scr.lines()) if "PROGRAM" in ln)
        w.mouse(y - top, x - w.ui.left, "click")
        self.assertEqual(w.sort, "memory")

    def test_a_program_stays_chosen_when_the_list_moves(self):
        w = view()
        top = w.draw()
        y, _ = find(w.ui, "program4-with")
        w.mouse(y - top, 10, "click")
        self.assertEqual(w.sel[0], 104)
        w.meter.programs[104].cpu = 0
        w.draw()
        self.assertEqual((w.sel[0], w.where()), (104, 59))

    def test_typing_shows_only_what_fits_and_enter_does_not_run_it(self):
        w = view()
        w.do = mock.Mock()
        for ch in "program7-":
            w.press(ch)
        w.draw()
        self.assertEqual([p.pid for p in w.shown], [107])
        w.press("enter")
        w.do.assert_not_called()
        self.assertEqual(w.sel[0], 107)
        w.press("esc")
        self.assertEqual(w.buf, "")
        for ch in "restart nginx":
            w.press(ch)
        w.draw()
        w.press("enter")
        w.do.assert_called_once_with(w.ui.handle_text, "restart nginx")
        self.assertTrue(w.press("esc"))

    def test_hold_stops_the_numbers(self):
        w = view()
        with mock.patch.object(w.meter, "look") as look, mock.patch("time.sleep"):
            w.ui.scr.keys = ["\x1b"]
            w.held, w.meter.at = True, 0
            w.run()
        self.assertEqual(look.call_count, 2)                # only the two at the start

    def test_the_wheel_and_the_end_key(self):
        w = view()
        w.draw()
        w.mouse(0, 0, "down")
        self.assertEqual(w.top, 3)
        w.press("end")
        w.draw()
        self.assertEqual(w.where(), 59)
        self.assertIn("program59", w.ui.scr.text())

    def test_it_is_the_first_card_and_top_by_stays_in_processes(self):
        cards = spec.BY_NAME["Keep it running"]["cards"]
        self.assertEqual([c["name"] for c in cards[:4]], ["Live view", "Services", "Logs", "Processes"])
        jobs = [o["action"] for o in cards[3]["options"]]
        self.assertEqual(jobs[:2], ["proc.cpu", "proc.mem"])
        self.assertNotIn("proc.top", jobs)
        a, ran = app(42, 124), []
        a.run_action = lambda name, *more: ran.append(name)
        a.stack.append(a.area_screen(spec.BY_NAME["Keep it running"]))
        a.open_item(1)
        self.assertEqual(ran, ["proc.top"])


class Menu(unittest.TestCase):
    def test_what_the_right_button_shows(self):
        w = view()
        with_service, without = w.meter.programs[100], w.meter.programs[101]
        labels = [e.label for e in menus.jobs_for(w.ui, Thing("running", "100", program=with_service, wish=[]))]
        self.assertEqual([labels[0], *labels[2:4]], ["End task", "Lower the priority", "Open logs"])
        self.assertTrue(labels[1].startswith("Restart the service"))
        labels = [e.label for e in menus.jobs_for(w.ui, Thing("running", "101", program=without, wish=[]))]
        self.assertFalse([n for n in labels if "service" in n or "Force" in n or "Kill" in n])
        self.assertIn("Refresh", labels)
        self.assertIn("Refresh", [e.label for e in menus.jobs_for(w.ui, Thing("live", "x", wish=[]))])

    def test_the_menu_can_sort_and_hold(self):
        w = view()
        w.meter.look = lambda: None
        w.draw()
        rows = []
        with mock.patch.object(w.ui, "popup", side_effect=lambda y, x, t, lines, **k: rows.extend(r[0] for r in lines)):
            w.menu(None)
        at = {r: n for n, r in enumerate(rows)}
        with mock.patch.object(w.ui, "popup", return_value=next(n for r, n in at.items() if "memory" in r.lower())):
            w.menu(None)
        self.assertEqual(w.sort, "memory")
        with mock.patch.object(w.ui, "popup", return_value=next(n for r, n in at.items() if "hold" in r.lower())):
            w.menu(None)
        self.assertTrue(w.held)


class Measure(unittest.TestCase):
    def test_a_name_with_brackets_and_spaces(self):
        text = "12 (a (b) c) S 1 1 1 0 -1 4194560 1 2 3 4 70 30 0 0 20 0 1 0 555 1000 77 18446744073709551615"
        self.assertEqual(liveview.read_stat(text), ("a (b) c", 100, 555, 77))
        self.assertIsNone(liveview.read_stat("nothing"))

    def test_a_busy_program_is_on_top(self):
        busy = subprocess.Popen([sys.executable, "-c", "while True: pass"])
        self.addCleanup(busy.wait)
        self.addCleanup(busy.kill)
        m = liveview.Meter()
        m.look()
        for _ in range(10):                                     # when this computer is busy itself, it can take a while
            time.sleep(0.6)
            m.look()
            p = m.programs[busy.pid]
            if p.cpu > 10 / m.cores:
                break
        self.assertGreater(p.cpu, 10 / m.cores)
        self.assertLessEqual(p.cpu, 100)
        self.assertEqual((p.uid, p.old < 60, p.mem > 10 ** 6), (os.geteuid(), True, True))
        self.assertTrue(0 <= m.cpu <= 100 and 0 < m.mem <= 100)

    def test_numbers_for_people(self):
        self.assertEqual([liveview.percent(n) for n in (0, 0.04, 0.3, 9.96, 41.2, 100)], ["0%", "0%", "0.3%", "10.0%", "41%", "100%"])
        self.assertEqual([liveview.amount(n) for n in (None, 0, 499, 200000)], ["-", "0", "0", "200 KB/s"])


class End(unittest.TestCase):
    """End task, with programs that really run."""

    def program(self, *cmd):
        child = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        if cmd[0] == sys.executable:
            child.stdout.readline()
        else:
            time.sleep(0.1)
        text = liveview._text(f"/proc/{child.pid}/stat")
        name, _, start, _ = liveview.read_stat(text)
        return child, liveview.Program(child.pid, start, "me", os.geteuid(), name, " ".join(cmd), "")

    def end(self, p, sure=True, **more):
        a = app()
        a.confirm = mock.Mock(return_value=sure)
        a.capture = lambda cmd, **k: (subprocess.run(["sh", "-c", '"$@"', "sh", *cmd]).returncode, "")      # sh has its own kill
        for k, v in more.items():
            setattr(a, k, v)
        with mock.patch("jpp.history.add") as note:
            liveview.end(a, p)
        return a, note

    def test_it_asks_first_and_nothing_has_to_be_typed(self):
        child, p = self.program("sleep", "50")
        a, note = self.end(p, False)
        self.assertIsNone(child.poll())
        note.assert_not_called()
        self.assertEqual(a.confirm.call_args.args[2], 2)           # a red question: two steps

    def test_a_yes_ends_it(self):
        child, p = self.program("sleep", "50")
        a, note = self.end(p)
        self.assertEqual(child.wait(2), -signal.SIGTERM)
        self.assertIn("sleep was ended.", a.msg)
        note.assert_called_once()

    def test_what_does_not_listen_is_forced(self):
        child, p = self.program(sys.executable, "-c", "import signal, time; signal.signal(15, signal.SIG_IGN); print('x', flush=True); time.sleep(50)")
        with mock.patch.object(liveview, "gone", side_effect=lambda p, patience, real=liveview.gone: real(p, min(patience, 0.4))):
            a, note = self.end(p)
        self.assertEqual(child.wait(2), -signal.SIGKILL)
        self.assertIn("by force", a.msg)

    def test_never_j_itself_nor_the_first_program(self):
        for pid in (1, os.getpid(), os.getppid()):
            p = liveview.Program(pid, 0, "root", 0, "x", "x", "")
            a, note = self.end(p)
            a.confirm.assert_not_called()
            self.assertTrue(a.msg_bad)

    def test_another_program_with_the_same_number_is_left_alone(self):
        child, p = self.program("sleep", "50")
        p.start += 1
        self.end(p)
        self.assertIsNone(child.poll())

    def test_a_service_that_starts_again_is_named(self):
        child, p = self.program("sleep", "50")
        p.unit = "shop"
        with mock.patch.object(system, "is_active", return_value="active"):
            a, _ = self.end(p, blocked=lambda *k: False)
        self.assertIn("stop shop", a.msg)

    def test_remote_login_is_guarded(self):
        p = liveview.Program(5, 0, "root", 0, "sshd", "sshd", "ssh")
        asked = []
        a, _ = self.end(p, blocked=lambda cmd, *k: asked.append(cmd) or True)
        self.assertEqual(asked, [["systemctl", "stop", "ssh"]])
        a.confirm.assert_not_called()


class Grow(unittest.TestCase):
    def window(self, size, after=None, **env):
        with mock.patch.dict(os.environ, {"TERM": "xterm", "TMUX": "", **env}):
            w = window.Window()
        now = [size]
        w.size = lambda: now[0]
        w.sent = []

        def send(text):
            w.sent.append(text)
            now[0] = after or now[0]
        w._send = send
        return w, now

    def test_it_asks_for_what_the_home_screen_needs(self):
        w, _ = self.window((80, 24))
        self.assertEqual(w.wish(), b"\x1b[8;42;124t")
        self.assertEqual(self.window((200, 30))[0].wish(), b"\x1b[8;42;200t")          # a side that is long enough stays
        for size in ((124, 42), (200, 60)):
            self.assertEqual(self.window(size)[0].wish(), b"")

    def test_not_where_it_would_do_harm(self):
        for env in ({"TMUX": "/tmp/x"}, {"TERM": "screen-256color"}, {"TERM": "linux"}, {"TERM": "tmux"}):
            self.assertEqual(self.window((80, 24), **env)[0].wish(), b"", env)

    def test_the_old_size_comes_back(self):
        w, now = self.window((80, 24), after=(80, 24))
        w.wish()
        now[0] = (124, 42)
        w.asked()
        w.back()
        self.assertEqual(w.sent, [b"\x1b[8;24;80t"])

    def test_the_old_size_comes_back_over_a_slow_line_too(self):
        """The terminal answered after j++ had stopped waiting for it."""
        w, now = self.window((80, 24), after=(80, 24))
        w.wish()
        w.asked(0.05)
        now[0] = (124, 42)
        w.back()
        self.assertEqual(w.sent, [b"\x1b[8;24;80t"])
        self.assertIsNone(w.old)

    def test_a_window_that_did_not_follow_or_was_pulled_is_left_alone(self):
        w, now = self.window((80, 24))
        w.wish()
        w.asked(0.05)
        w.back()
        self.assertEqual(w.sent, [])
        w, now = self.window((80, 24))
        w.wish()
        now[0] = (124, 42)
        w.asked()
        now[0] = (150, 50)
        w.back()
        self.assertEqual(w.sent, [])

    def test_no_question_at_the_start(self):
        """The dots are small where the font surely has them. Everywhere else the letters are big, and nobody is asked."""
        self.assertFalse(hasattr(app(42, 124), "first_look"))
        for kind, small in (("putty", False), ("windows", False), ("other", True)):
            self.assertIs(theme.Terminal(kind).dots, small, kind)
        old, new = "\x1b[>0;10;1c\x1b[?1;0c", "\x1b[>0;10;1c\x1b[?61;4;6;7;14;21;22;23;24;28;32;42c"
        with mock.patch.dict("os.environ"):
            os.environ.pop("WT_SESSION", None)
            self.assertEqual([theme.read_answers(t).dots for t in (old, new)], [False, True])
            os.environ["WT_SESSION"] = "1"
            self.assertTrue(theme.read_answers(old).dots)

    def test_who_the_terminal_is(self):
        for answer, kind in (("\x1b[>0;136;0c", "putty"), ("\x1b[>0;10;1c", "windows"), ("\x1b[>41;390;0c", "other"), ("", "other")):
            self.assertEqual(theme.read_answers(answer + "\x1b[1;2R\x1b[?6c").kind, kind, answer)


if __name__ == "__main__":
    unittest.main()
