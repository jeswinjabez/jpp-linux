"""The page of alerts: everything that is wrong in plain words, since when, and what the right mouse button shows for it."""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

import test_mouse
from test_mouse import code, find
from jpp import match, menus, pulse, spec, system, watch
from jpp.steps import ACTIONS

HERE = [{"kind": "service", "name": "nginx", "text": "nginx stopped"}, {"kind": "disk", "name": "/", "text": "The disk is 92% full"}]


def app(*size):
    """One that looks for itself how the server is doing."""
    a = test_mouse.app(*size)
    a.__dict__.pop("health", None)
    return a


class Alerts(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for name in ("SEEN", "BEGAN", "STATE"):
            self.patch(mock.patch.object(watch, name, f"{d.name}/{name}"))
        self.patch(mock.patch.object(system, "health", side_effect=lambda: (not self.wrong, list(self.wrong), 92, 40)))
        self.patch(mock.patch.object(system, "run", side_effect=lambda cmd, *a, **k: (0, f"StateChangeTimestamp=@{int(time.time()) - 7200}\n") if "StateChangeTimestamp" in cmd else (1, "")))
        self.wrong = HERE

    def patch(self, p):
        p.start()
        self.addCleanup(p.stop)

    def shown(self, a, picks=()):
        """What the page says: [(line, thing)], and the entries of what was opened."""
        seen, picks = [], list(picks)

        def choose(title, rows, *r, things=None, status=None, **k):
            seen.append((title, rows, things, status))
            return picks.pop(0) if picks else None
        with mock.patch.object(a, "choose", side_effect=choose):
            a.run_action("alerts.current")
        return seen

    def test_a_click_on_the_number_opens_the_page(self):
        for size in ((24, 80), (42, 124)):
            a = app(*size)
            a.health_cache = watch.health()
            a.draw()
            y, x = find(a, "2 alerts")
            self.assertEqual(y, 0)
            pages = []
            with mock.patch.object(a, "choose", side_effect=lambda title, rows, *r, **k: pages.append((title, rows))):
                a.scr.keys, a.scr.ends = code("left", y, x), True
                with self.assertRaises(SystemExit):
                    a.loop()
            self.assertEqual([p[0] for p in pages], ["Alerts"])
            self.assertEqual(len(pages[0][1]), 2)
            self.assertEqual(len(a.stack), 1)               # Esc is back on the home screen

    def test_every_alert_says_what_and_since_when(self):
        title, rows, things, status = self.shown(app())[0]
        self.assertRegex(rows[0], r"^nginx stopped +since .*\d\d:\d\d, 2 hours +Keep it running$")
        self.assertRegex(rows[1], r"^The disk is 92% full +since \d\d:\d\d, 1 min +Files and storage$")
        self.assertEqual([(t.kind, t.what, t.name) for t in things], [("alert", "service", "nginx"), ("alert", "disk", "/")])
        self.assertEqual(status, [("2 alerts", "bad")])
        with open(watch.BEGAN) as f:
            then = json.load(f)
        then["disk:/"] -= 3 * 86400                         # it is remembered, and forgotten when it is over
        with open(watch.BEGAN, "w") as f:
            json.dump(then, f)
        self.assertIn("3 days", self.shown(app())[0][1][1])
        self.wrong = HERE[:1]
        self.shown(app())
        self.wrong = HERE
        self.assertIn("1 min", self.shown(app())[0][1][1])

    def test_what_the_look_every_five_minutes_found_is_there_too(self):
        state = {"disk /": {"count": 9, "since": 1, "text": "The disk / is 92% full."}, "certificate /x.pem": {"count": 1, "times": 1, "since": time.time() - 3600, "text": "The certificate of shop runs out in 3 days."},
                 "memory": {"count": 1, "times": 2, "since": 1, "text": "The memory is 97% full."}}
        with open(watch.STATE, "w") as f:
            json.dump(state, f)
        self.assertEqual([p["text"] for p in watch.health()[1]], ["nginx stopped", "The disk is 92% full", "The certificate of shop runs out in 3 days"])
        rows = self.shown(app())[0][1]
        self.assertRegex(rows[2], r"since .*, 60 min +Websites$")
        os.utime(watch.STATE, (1, 1))                       # an old one says nothing about now
        self.assertEqual(len(watch.health()[1]), 2)

    def test_snoozed_and_seen_ones_are_quiet_and_can_count_again(self):
        a = app()
        a.run_action("alerts.mute", "service:nginx")
        a.run_action("alerts.seen", "disk:/")
        a.health_cache = watch.health()
        self.assertEqual(a.alerts(), 0)
        _, rows, things, _ = self.shown(a)[0]
        self.assertRegex(rows[0] + rows[1], r"quiet until \d\d:\d\d.*seen$")
        labels = [e.label for e in menus.jobs_for(a, things[0])]
        self.assertIn("Count it again", labels)
        self.assertNotIn("Snooze for 1 hour", labels)
        next(e for e in menus.jobs_for(a, things[0]) if e.label == "Count it again").start(a)
        self.assertEqual(a.alerts(), 1)

    def test_the_right_button_fits_every_kind_of_alert(self):
        a = app()
        for kind in [*menus.ALERT_AT, "something-new"]:
            entries = menus.jobs_for(a, watch.about({"kind": kind, "name": "x", "text": "x"}))
            labels = [e.label for e in entries]
            self.assertEqual(labels[-3:], ["Go to the problem", "Snooze for 1 hour", "Mark as seen"], kind)
            self.assertGreater(len(labels), 3, kind)
            self.assertTrue(all(callable(e.does) or e.does in ACTIONS and e.does in spec.JOBS for e in entries), kind)
            a.stack = a.stack[:1]
            entries[-3].start(a)
            self.assertEqual(a.stack[-1].crumbs[-2:], menus.ALERT_AT.get(kind, "Keep it running/Alerts").split("/"))
            self.assertIn("go:" + menus.ALERT_AT.get(kind, "Keep it running/Alerts"), match.SCREENS)
        first = {k: menus.jobs_for(a, watch.about({"kind": k, "name": "nginx", "text": "x"}))[0] for k in ("service", "disk", "memory")}
        self.assertEqual({e.label for e in first.values()}, {"Fix it"})

    def test_enter_shows_the_same_as_the_right_button(self):
        a = app()
        pages = self.shown(a, picks=[0])
        self.assertEqual(pages[1][0], "nginx stopped")
        self.assertEqual(pages[1][1], [e.label for e in menus.jobs_for(a, pages[0][2][0])])

    def test_the_alerts_of_another_server(self):
        a = app(42, 124)
        m = pulse.Machine({"name": "db-01", "host": "10.0.0.9", "user": "x", "port": 22, "groups": []})
        m.state, m.mem, m.failed = "on", 30, ["mariadb"]
        a.live.pulse.others.append(m)
        a.live.pulse.view = "db-01"
        with mock.patch("jpp.servers.work_there") as there:
            pages = self.shown(a, picks=[0])
        self.assertEqual((pages[0][0], pages[0][1]), ("Alerts of db-01", ["mariadb stopped"]))
        self.assertTrue(there.called)

    def test_without_alerts(self):
        self.wrong = []
        a = app()
        with mock.patch.object(a, "page") as page:
            for text in ("alerts", "fix", "status"):
                a.handle_text(text)
        self.assertEqual([c.args[0] for c in page.call_args_list], ["Alerts"] * 3)
        self.assertTrue(page.call_args.args[1].startswith("No alerts."))


if __name__ == "__main__":
    unittest.main()
