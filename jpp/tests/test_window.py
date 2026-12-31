"""What is typed inside an area is searched only in the window that is open."""
import unittest
from unittest import mock

import helpers  # noqa: F401
from jpp import match, spec
from test_screens import make


def opened(area="", screen=""):
    """j++ with one window open. Returns it, and a list of what it does with what is typed."""
    a, did = make(), []
    where = next((x for x in spec.AREAS if x["name"] == area), None)
    if where:
        a.stack = a.way_to(f"go:{area}")
        sub = next((s for s in where["subs"] if s["name"] == screen), None)
        if sub:
            a.stack.append(a.sub_screen(where, sub))
    a.run_action = lambda name, target=None, said=None: did.append(name)
    a.choose = lambda title, items, **k: did.append((title, items))
    a.run_linux = lambda line: did.append(("run", line))
    return a, did


def typed(line, area="", screen=""):
    a, did = opened(area, screen)
    a.handle_text(line)
    return did[0] if did else a.msg


def best(line, area="", screen="", then=lambda a: None):
    """The same, and Enter on the best one of the list."""
    a, did = opened(area, screen)
    then(a)
    answers = [0, None]
    a.choose = lambda title, items, **k: answers.pop(0)
    a.handle_text(line)
    return did[0] if did else a.msg


class Window(unittest.TestCase):
    def test_a_section_searches_only_its_own_options(self):
        """In every section, each job is found by its name, and no other job ever is."""
        for a in spec.AREAS:
            for s in a["subs"]:
                own = {o["action"] for o in s["options"] + s["more"]}
                for o in s["options"] + s["more"]:
                    with self.subTest(o["label"], screen=s["name"]):
                        self.assertEqual(match.within(o["label"], a["name"], s["name"])[0][0][1], o["action"])
                for line in ("add", "remove", "show", "restart", "password", "logs", "restart nginx", "add a user", "open port 80", "backup", "list", "install wordpress"):
                    found, _ = match.within(line, a["name"], s["name"])
                    self.assertLessEqual({r[1] for r in found}, own, (line, s["name"]))

    def test_an_area_searches_only_itself(self):
        for a in spec.AREAS:
            own = {o["action"] for b, _, o in spec.every() if spec.belongs(b, a["name"])}
            for line in ("add", "logs", "restart nginx", "password", "add a user", "backup every night"):
                self.assertLessEqual({r[1] for r in match.within(line, a["name"])[0]}, own, (line, a["name"]))

    def test_the_words_of_the_window_go_without_saying(self):
        for area, screen, line, action in (("Databases", "", "failed logins", "dblook.failed"), ("Databases", "", "restore", "db.restore"), ("People and access", "", "add a user called anita", "users.add"), ("Databases", "Access", "end connections", "db.endconn"),
                                           ("Containers", "Start and stop", "restart nginx", "apps.restart"), ("Keep it running", "Services", "restart nginx", "services.restart"), ("Network", "IP address", "my ip address", "net.ip")):
            with self.subTest(line, area=area, screen=screen):
                rows, clearly = match.within(line, area, screen)
                self.assertTrue(rows[0][1] == action, rows[:3])

    def test_one_word_gives_a_list(self):
        title, items = typed("backup", "Databases")
        self.assertEqual(title, '"backup" in Databases')
        self.assertGreater(len(items), 3)
        self.assertTrue(any("Back up one database now" in t for t in items), items)

    def test_not_in_this_section(self):
        for line in ("wordpress", "open port 80", "add a user called anita", "restart nginx"):
            with self.subTest(line):
                self.assertIn(f'"{line}" isn\'t in IP address. Here you can only search its own options. Press Esc to go back, or type a place', typed(line, "Network", "IP address"))
        self.assertIn("isn't in IP address", typed("/wordpress", "Network", "IP address"))

    def test_places_work_everywhere(self):
        """The names of areas and sections, and nothing else, go to another place without Esc."""
        for area, screen in (("Network", "IP address"), ("Containers", "Images"), ("People and access", ""), ("Security", "Firewall")):
            for line, place in (("open databases", "Databases"), ("database", "Databases"), ("databases", "Databases"), ("go to vpn", "Network/VPN"), ("vpn", "Network/VPN"), ("open the vpn section", "Network/VPN"),
                                ("switch to websites", "Websites"), ("kubernetes", "Apps and websites/Kubernetes"), ("printers", "Local network/Printers"), ("open mail server", "Mail server"), ("take me to scheduled jobs", "Keep it running/Scheduled jobs")):
                with self.subTest(line, area=area, screen=screen):
                    self.assertEqual(typed(line, area, screen), f"go:{place}")
        self.assertEqual(typed("open databases"), "go:Databases")
        self.assertEqual(typed("open backups", "Databases", "Speed"), "go:Databases/Backups")
        self.assertEqual(typed("open backups", "Network", "DNS"), "go:Files and storage/Backups and snapshots")
        title, items = typed("backup", "Databases")                 # here it is about these backups, and the others are one line away
        self.assertTrue([t for t in items if t.startswith("Open Backups and snapshots")], items)

    def test_going_there_really_opens_it(self):
        a, _ = opened("Network", "IP address")
        del a.run_action
        a.handle_text("open vpn")
        self.assertEqual(a.stack[-1].crumbs, ["j++", "Network", "VPN"])
        a.handle_text("database")
        self.assertEqual(a.stack[-1].crumbs, ["j++", "Apps and websites", "Databases"])

    def test_every_place_exists(self):
        for word, where in match.PLACES.items():
            self.assertTrue(all(w in match.SCREENS for w in where), word)

    def test_home_searches_everything(self):
        self.assertEqual(best("add a user called anita"), "users.add")
        self.assertEqual(best("open port 80"), "fw.open")
        self.assertEqual(best("back up the shop database"), "db.backup")

    def test_linux_and_the_words_of_the_key_bar_work_everywhere(self):
        self.assertEqual(typed("ls -la /tmp", "Network", "IP address"), ("run", "ls -la /tmp"))
        self.assertEqual(typed("undo", "Network", "IP address"), "history.undo")

    def test_what_j_says_to_type_works_everywhere(self):
        self.assertEqual(best("open port 80", "Network", "IP address", lambda a: a.say("Done. Next: open port 80")), "fw.open")

    def test_typed_on_a_list_from_home(self):
        """First the section of that list, then everything, because the home screen is under it."""
        for line, action in (("end connections", "db.endconn"), ("open port 80", "fw.open")):
            self.assertEqual(best(line, then=lambda a: setattr(a, "typed_in", ("Databases", "Access"))), action)

    def test_actions_show_what_is_there(self):
        for area, screen, want in (("Network", "IP address", None), ("Network", "", None), ("", "", len(list(spec.every())))):
            a, did = opened(area, screen)
            a.all_actions()
            n = want or len([1 for b, s, _ in spec.every() if spec.belongs(b, area) and screen in ("", s)])
            self.assertEqual(len(did[0][1]), n)

    def test_a_box_searches_its_topics_too(self):
        for line, action in (("add a site", "sites.add"), ("create a database", "db.create"), ("add a mailbox", "mailbox.add")):
            self.assertEqual(best(line, "Apps and websites"), action)
        self.assertIn("isn't in Apps and websites", typed("scan for viruses", "Apps and websites"))

    def test_the_old_names_still_go_there(self):
        for line, place in (("open upkeep", "Keep it running"), ("open networking", "Network"), ("open users", "People and access"), ("open files", "Files and storage"), ("open vms", "Machines/Virtual machines"), ("open logs", "Keep it running/Logs")):
            self.assertEqual(typed(line, "Security"), f"go:{place}")


if __name__ == "__main__":
    with mock.patch("builtins.print"):
        unittest.main()
