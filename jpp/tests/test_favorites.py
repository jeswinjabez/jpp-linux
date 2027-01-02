"""Favorites: pin with a click, open with a double click, and three ways to take a pin away. Pinning never does anything else."""
import unittest
from unittest import mock

import helpers  # noqa: F401
from jpp import app, favorites, match, menus, spec
from jpp.things import Thing
from test_mouse import Layers, code, find
from test_screens import make


class Favorites(unittest.TestCase):
    def setUp(self):
        self.saved = []
        patch = mock.patch.object(app, "save_settings", lambda data: self.saved.append(list(data["favorites"])))
        patch.start()
        self.addCleanup(patch.stop)

    def opened(self, *pins, keys=()):
        a = make(keys=list(keys))
        a.scr = Layers(24, 80, list(keys))
        a.settings["favorites"] = list(pins)
        a.stack = [a.home(), favorites.screen(a)]
        self.did = []
        a.run_action = lambda name, target=None, said=None: self.did.append(name)
        return a

    def titles(self, a):
        return [it.title for it in a.stack[-1].items[1:]]

    def test_the_eighth_box(self):
        a = make()
        self.assertEqual([(it.num, it.title) for it in a.stack[0].items[1:]][-1], (8, "Favorites"))
        a.handle_text("8")
        self.assertEqual((a.stack[-1].crumbs, self.titles(a)), (["j++", "Favorites"], ["Add a favorite"]))

    def test_a_click_on_a_result_pins_it_and_nothing_else(self):
        a = self.opened(keys=["\x1b"])
        a.handle_text("mailbox")
        text = a.scr.text()
        self.assertIn("Mailboxes", text)
        y, x = find(a, "Mailboxes ")
        a = self.opened(keys=code("left", y, x) + ["\x1b"])
        before = [s.crumbs for s in a.stack]
        a.handle_text("mailbox")
        self.assertEqual((a.settings["favorites"], self.did, [s.crumbs for s in a.stack]), (["go:Mail server/Mailboxes"], [], before))
        self.assertEqual(self.titles(a), ["Mailboxes", "Add a favorite"])
        self.assertEqual(a.stack[0].items[8].body, "Mailboxes")
        a = self.opened(keys=code("left", y, x) * 2 + ["\x1b"])         # a double click is one pin too
        a.handle_text("mailbox")
        self.assertEqual(a.settings["favorites"], ["go:Mail server/Mailboxes"])

    def test_a_pin_opens_what_it_is(self):
        a = self.opened("go:Mail server/Mailboxes", "fw.open", "gone.job")
        self.assertEqual(self.titles(a), ["Mailboxes", "Open a port", "Add a favorite"])
        a.open_item(2)
        self.assertEqual((self.did, a.stack[-1].crumbs), (["fw.open"], ["j++", "Favorites"]))
        a.open_item(1)
        self.assertEqual((a.stack[-1].crumbs, a.window()), (["j++", "Apps and websites", "Mail server", "Mailboxes"], ("Mail server", "Mailboxes")))
        a.go_back()
        self.assertEqual(a.stack[-1].crumbs, ["j++", "Favorites"])

    def test_three_ways_to_remove(self):
        for way in ("typed", "right button", "A"):
            a = self.opened("go:Mail server/Mailboxes", "fw.open")
            if way == "typed":
                a.handle_text("remove mailbox from favorites")
            elif way == "right button":
                entries = menus.jobs_for(a, Thing("card", "Mailboxes", item=a.stack[-1].items[1], at=1))
                next(e for e in entries if e.label == "Remove from Favorites").start(a)
            else:
                a.choose = lambda title, items, **k: items.index("Remove Mailboxes")
                a.handle_text("A")
            self.assertEqual((a.settings["favorites"], self.titles(a), self.did), (["fw.open"], ["Open a port", "Add a favorite"], []), way)

    def test_typed_anywhere(self):
        for line, want in (("pin the firewall", ["go:Security/Firewall"]), ("add vpn to favorites", ["go:Network/VPN"]), ("pin this", ["go:Network/IP address"]), ("add databases to my favourites", ["go:Databases"])):
            a = self.opened()
            a.stack = a.way_to("go:Network/IP address")
            a.handle_text(line)
            self.assertEqual((a.settings["favorites"], a.stack[-1].crumbs, self.did), (want, ["j++", "Network", "IP address"], []), line)
        a.handle_text("favorites")
        self.assertEqual(a.stack[-1].crumbs, ["j++", "Favorites"])
        a.handle_text("remove printers from favorites")
        self.assertIn("isn't in Favorites", a.msg)

    def test_the_right_button_pins_any_card(self):
        a = self.opened()
        for place in ("go:Databases", "go:Websites/Sites"):
            a.stack = a.way_to(place)
            for n, it in enumerate(a.stack[-1].items[1:], 1):
                if it.kind != "more":
                    entry = menus.jobs_for(a, Thing("card", it.title, item=it, at=n))[-1]
                    self.assertEqual(entry.label, "Add to Favorites")
                    entry.start(a)
        self.assertEqual(len(a.settings["favorites"]), len(spec.BY_NAME["Databases"]["cards"]) + 8)
        self.assertTrue(all(p in spec.JOBS or p in match.SCREENS for p in a.settings["favorites"]))


if __name__ == "__main__":
    unittest.main()
