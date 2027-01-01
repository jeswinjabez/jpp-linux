"""The form that asks everything a job needs at once: what it shows, what it keeps, and that looking changes nothing."""
import curses
import time
import unittest
from unittest import mock

import helpers  # noqa: F401
from test_screens import SIZES, Paper, make
from jpp import theme
from jpp.form import Looking, Reached, guided, kept
from jpp.steps import Run, carry_out
from jpp.ui import fitting

ENTER, ESC = "\r", "\x1b "           # with a pause after Esc, else it is the start of another key
WORD = "Correct-Horse-9"


class Film(Paper):
    """Keeps every screen that was drawn. "|" lets a second pass, and nobody waits for ever."""

    def __init__(self, rows=24, cols=80, keys=()):
        super().__init__(rows, cols, sum((["\x1b", None] if k == ESC else list(k) for k in keys), []))
        self.frames, self.late, self.empty = [], 0, 0

    def refresh(self):
        self.frames.append(self.text())

    def get_wch(self):
        if self.keys and self.keys[0] == "|":
            self.keys.pop(0)
            self.late += 1
        if self.keys and self.keys[0] is None:
            self.keys.pop(0)
            raise curses.error("a pause")
        if not self.keys:
            self.empty += 1
            assert self.empty < 50, "waits for ever on:\n" + self.text()
        return super().get_wch()


def person(done, title="Add a person"):
    """A job like "Add a person". done gets what really happened."""
    @guided(title, "Login name", "Full name", "Group", "Password", "At the first login")
    def job(ui, w, target=None, **said):
        name = w.ask("Login name", "In small letters:", given=target, check=lambda t: None if t.islower() else "Use small letters.")
        full = w.ask("Full name", "First and last name:", optional=True)
        group = w.pick("Group", [("", "No extra group"), ("sudo", "sudo   (an admin)"), ("adm", "adm   (may read logs)")])
        word, made = w.password()
        if made:
            w.pick("At the first login", [(True, "They choose their own"), (False, "They keep this one")])
        if carry_out(ui, f"Add {name}?", [Run(f"useradd {name}")], f"{name} is added."):
            done.append((name, full, group, "made" if made else word))
    return job


def run(job, keys, rows=24, cols=80, target=None, corners="round"):
    """Press these keys in a real App; commands are only written down."""
    a = make(rows, cols, corners=corners)
    a.scr = Film(rows, cols, keys)
    a.can_admin = lambda: True
    a.ran = []

    def capture(cmd, root=False, input_text=None, timeout=60, look=False):
        if not look:
            a.ran.append(cmd)
        return 0, ""
    a.capture = capture
    clock = time.monotonic
    with mock.patch("jpp.ui.time.monotonic", lambda: clock() + a.scr.late), mock.patch("jpp.history.add", lambda *x, **k: None):
        a.safely(lambda: job(a, target))
    return a


class Forms(unittest.TestCase):
    def tearDown(self):
        theme.characters("square")

    def test_all_questions_are_there_from_the_start(self):
        done = []
        a = run(person(done), [ESC])
        first = a.scr.frames[0]
        for name in ("Login name", "Full name", "Group", "Password", "At the first login", "0 of 5 filled in"):
            self.assertIn(name, first)
        self.assertEqual((done, a.ran), ([], []))
        self.assertIn("Nothing was changed", a.msg)

    def test_filled_in_with_a_summary(self):
        done = []
        a = run(person(done), [*"anita", ENTER, *"Anita Rao", ENTER, "2", ENTER, *WORD, ENTER, *WORD, ENTER, "y"])
        self.assertEqual(done, [("anita", "Anita Rao", "sudo", WORD)])
        self.assertEqual(len(a.ran), 1)
        sure = next(f for f in a.scr.frames if "Are you sure?" in f)
        for line in ("Login name  anita", "Full name   Anita Rao", "Group       sudo", "Password    \u2022"):
            self.assertIn(line, sure)
        self.assertNotIn("Password again", sure)

    def test_a_password_is_never_on_the_screen(self):
        a = run(person([]), [*"anita", ENTER, ENTER, ENTER, *WORD, ENTER, *"wrong", ENTER, "\x15", *WORD, ENTER, ESC, ESC, ESC, "\x03"])
        for frame in a.scr.frames:
            for piece in (WORD, WORD[:4], WORD[-4:], "wrong"):
                self.assertNotIn(piece, frame)
        self.assertTrue(any("isn't the same" in f for f in a.scr.frames))

    def test_an_empty_password_is_made_by_j(self):
        done = []
        a = run(person(done), [*"anita", ENTER, ENTER, ENTER, ENTER, ENTER, "y"])
        self.assertEqual(done, [("anita", "", "", "made")])
        self.assertTrue(any("j++ makes a strong one" in f and "Are you sure?" in f for f in a.scr.frames))

    def test_only_esc_goes_back(self):
        done, left = [], [*"\x1b[D"]
        a = run(person(done), [*left, "\x7f", *left, *"anita", *left, ENTER, *left, "\x7f", ENTER, *left, "\x7f", ENTER, ENTER, ENTER, *left, "y"])
        self.assertEqual(done, [("anita", "", "", "made")])
        self.assertEqual(len(a.ran), 1)

    def test_the_arrows_move_the_pointer(self):
        done, left, right = [], "\x1b[D", "\x1b[C"
        a = run(person(done), [*"aita", *left * 3, "n", *right * 9, "x", "\x7f", ENTER, *"Rao", *left * 9, *"Anita ", ENTER, *"sdo", *left * 2, "u", ENTER,
                               *WORD[1:], *left * 40, WORD[0], ENTER, *WORD, *left, ENTER, "y"])
        self.assertEqual(done, [("anita", "Anita Rao", "sudo", WORD)])
        self.assertEqual(len(a.ran), 1)

    def test_a_mistake_is_said_and_can_be_repaired(self):
        done = []
        a = run(person(done), [*"Anita", ENTER, "\x15", *"anita", ENTER, ENTER, ENTER, ENTER, ENTER, "y"])
        self.assertTrue(any("Use small letters." in f for f in a.scr.frames))
        self.assertEqual(done[0][0], "anita")

    def test_esc_at_the_summary_goes_back_to_the_form(self):
        done = []
        a = run(person(done), [*"anita", ENTER, *"Anita", ENTER, "2", ENTER, *WORD, ENTER, *WORD, ENTER, ESC,       # the form again
                               ESC, ESC, ESC, *" Rao", ENTER, ENTER, "y", "\x03"])
        again = [f for f in a.scr.frames if "5 of 5 filled in" in f]
        self.assertTrue(again and "anita" in again[0], "\n\n".join(a.scr.frames[-3:]))
        self.assertEqual([d[1] for d in done] or a.ran, ["Anita Rao"])

    def test_no_at_the_summary_stops(self):
        done = []
        a = run(person(done), [*"anita", ENTER, ENTER, ENTER, ENTER, ENTER, "n"])
        self.assertEqual((done, a.ran), ([], []))

    def test_what_the_sentence_said_is_filled_in(self):
        done = []
        a = run(person(done), [ENTER, ENTER, ENTER, ENTER, "y"], target="anita")
        self.assertIn("anita", a.scr.frames[0])
        self.assertIn("1 of 5 filled in", a.scr.frames[0])
        self.assertEqual(done[0][0], "anita")

    def test_one_enter_too_many_never_says_yes(self):
        done = []
        a = run(person(done), [*"anita", ENTER, ENTER, ENTER, ENTER, ENTER, *[ENTER] * 30, "n"])
        self.assertEqual((done, a.ran), ([], []))
        run(person(done), [*"anita", ENTER, ENTER, ENTER, ENTER, ENTER, "|", ENTER])       # a second later it is meant
        self.assertEqual(len(done), 1)

    def test_looking_for_the_questions_changes_nothing(self):
        did = []

        @guided("A job", "First", "Second")
        def job(ui, w, target=None):
            w.ask("First", "First?")
            did.append("looked")
            ui.capture(["touch", "/tmp/x"], root=True)
            did.append("changed")
            w.ask("Second", "Second?")
        a = run(job, [ESC])
        self.assertEqual((set(did), a.ran), ({"looked"}, []))
        self.assertIn("First", a.scr.frames[0])

    def test_a_question_that_only_comes_with_an_answer(self):
        done = []

        @guided("Mail", "Server", "Login name", "Password", "Sender")
        def job(ui, w, target=None):
            host, user = w.ask("Server", "Which?"), w.ask("Login name", "Which?", optional=True)
            word = w.ask("Password", "Its password:", secret=True) if user else ""
            sender = w.ask("Sender", "From?")
            ui.ready()
            done.append((host, user, word, sender))
        run(job, [*"smtp", ENTER, *"me", ENTER, *"secret", ENTER, *"x", ENTER])
        run(job, [*"smtp", ENTER, ENTER, *"x", ENTER])
        self.assertEqual(done, [("smtp", "me", "secret", "x"), ("smtp", "", "", "x")])

    def test_a_job_inside_a_job_shares_the_form(self):
        done = []

        @guided("A site", "Name", "Folder")
        def site(ui, w, target=None):
            name, folder = w.ask("Name", "Name?", given=target), w.ask("Folder", "Folder?")
            if ui.confirm(f"Make {name}?", ["It is made."], 1):
                done.append((name, folder))

        @guided("A subdomain", "Domain", "What")
        def subdomain(ui, w, target=None):
            domain = w.ask("Domain", "Domain?")
            if w.pick("What", [("new", "A new site"), ("old", "An old one")]) == "new":
                site(ui, domain)
        a = run(subdomain, [*"blog", ENTER, ENTER, *"/srv", ENTER, "y"])
        self.assertEqual(done, [("blog", "/srv")])
        self.assertIn("Folder", a.scr.frames[0])
        self.assertTrue(any("Are you sure?" in f and "Domain" in f and "Folder" in f for f in a.scr.frames))

    def test_one_choice_is_only_taken_when_it_is_sure(self):
        done = []

        @guided("A database user", "Server", "Database")
        def job(ui, w, target=None):
            server = w.pick("Server", ["Maria", "Postgres"])
            on = w.pick("Database", ([("shop", "shop")] if server == "Postgres" else []) + [("", "None yet")])
            if ui.confirm("Add it?", ["It is added."], 1):
                done.append((server, on))
        a = run(job, ["2", ENTER, "1", ENTER, "y"])
        self.assertEqual(done, [("Postgres", "shop")])
        self.assertNotIn("None yet", a.scr.frames[0])
        run(job, ["1", ENTER, ESC, ESC, "2", ENTER, "1", ENTER, "y"])         # first the other one, and then back
        self.assertEqual(done[1:], [("Postgres", "shop")])

    def test_a_wrong_password_starts_again(self):
        done = []

        @guided("Password", "Password")
        def job(ui, w, target=None):
            answers = w.password()[0], w.yes("Tell them", "Yes")
            ui.ready()
            done.append(answers)
        a = run(job, [*"Sea-Horse-42", ENTER, *"Sea", ENTER, *"Sea-Horse-42", ENTER, ENTER])
        self.assertEqual(done, [("Sea-Horse-42", True)])
        self.assertTrue(any("isn't the same" in f for f in a.scr.frames))

    def test_a_question_that_the_search_cannot_reach(self):
        done = []

        @guided("Rules", "Length", "Kinds")
        def job(ui, w, target=None):
            if isinstance(ui, Looking):             # like a program that seems to be missing
                ui.ready()
            done.append((w.ask("Length", "How long?"), w.ask("Kinds", "Which?")))
        run(job, [*"12", ENTER, *"two", ENTER])
        self.assertEqual(done, [("12", "two")])

    def test_fits_every_window(self):
        for rows, cols in SIZES:
            for corners in ("round", "plain"):
                with self.subTest(size=(rows, cols), corners=corners):
                    a = run(person([]), [*"anita" * 30, ENTER, *"Anita Rao " * 20, ENTER, "2", ENTER, *WORD, ENTER, *WORD, ENTER, ESC, "\x03"], rows, cols, corners=corners)
                    self.assertTrue(any("5 of 5" in f for f in a.scr.frames))

    def test_long_lists_scroll(self):
        done = []

        @guided("Pick", "Which", "Name")
        def job(ui, w, target=None):
            got = w.pick("Which", [(n, f"service number {n + 1}") for n in range(300)]), w.ask("Name", "Name?")
            ui.ready()
            done.append(got)
        for rows, cols in SIZES:
            a = run(job, ["\x1b[B"] * 40 + [ENTER, *"x", ENTER], rows, cols)
            self.assertEqual(done.pop(), (40, "x"))
            self.assertTrue(any("service number 41" in f for f in a.scr.frames))


class Lists(unittest.TestCase):
    def test_what_is_typed_in_a_list(self):
        plain = ["add a person", "add a login key", "remove a person", "all people"] + [f"job {n}" for n in range(5, 31)]
        self.assertEqual(fitting(plain, "/add a person"), ([0], None))
        self.assertEqual(fitting(plain, "person")[0], [0, 2])
        self.assertEqual(fitting(plain, "12")[1], 11)
        self.assertEqual(fitting(plain, "job 12")[0], [plain.index("job 12")])
        self.assertEqual(fitting(plain, "nothing like it"), ([], None))
        self.assertEqual(fitting(["user alice", "user bob", "group"], "user 2"), ([0, 1], 1))

    def test_a_number_needs_enter_in_short_lists_too(self):
        a = make()
        a.scr = Film(keys=["2", "\x7f", "3", ENTER])
        self.assertEqual(a.choose("Pick", ["one", "two", "three", "four"]), 2)

    def test_enter_right_after_a_card_number_does_nothing(self):
        a = make()
        a.scr = Film(keys=[ENTER, ENTER])
        a.acted_at = time.monotonic()
        self.assertEqual([a.getkey(), a.getkey()], ["", "enter"])

    def test_enter_at_a_question_must_be_meant(self):
        a = make()
        a.scr = Film(keys=[ENTER] * 10 + ["n"])
        self.assertFalse(a.confirm("Delete it?", ["All of it"], 1))

    def test_an_item_can_be_called_back(self):
        a = make()
        a.scr = Film(keys=[*"back", ENTER])
        self.assertEqual(a.choose("Pick a person", ["anita", "back", "carl"]), 1)


class Kept(unittest.TestCase):
    """A list that takes long is made once for all questions of a form, and made anew everywhere else."""

    def test_once_in_a_form(self):
        made = []

        @kept
        def slow(ui):
            made.append(1)
            return ["a", "b"]

        @guided("Try", "Which", "Name", "Word")
        def job(ui, w, target=None, **said):
            which = w.pick("Which", [(x, x) for x in slow(ui)], given=said.get("which"))
            return which, w.ask("Name", "Name:", given=said.get("name")), w.ask("Word", "Word:", given=said.get("word"))
        ui = helpers.QuietApp()
        slow(ui), slow(ui)
        self.assertEqual(len(made), 2)
        ui.choose, answers = lambda *a, **k: 1, ["one", "two"]
        ui.ask = lambda *a, **k: answers.pop(0)
        self.assertEqual(job(ui), ("b", "one", "two"))
        self.assertEqual(len(made), 3)
        ui.form = mock.Mock(acted=True, kept={})
        slow(ui), slow(ui)
        self.assertEqual(len(made), 5, "after a change it looks again")


class Stand(unittest.TestCase):
    def test_progress_means_the_work_starts(self):
        ui = Looking(make(), {})
        ui.say("Only a hint")
        with self.assertRaises(Reached):
            ui.say("Testing...")


if __name__ == "__main__":
    unittest.main()
