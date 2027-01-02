"""The questions of a job, all together in one short form.

A job is a plain function that asks what it needs, one thing after the other, with a Walk. To show
all its questions at once, j++ first lets the job run without letting it change anything (Looking).
Questions without an answer yet get their first or usual answer for that moment, so the questions
behind them turn up too. What was found is the form. When it is filled in, the job runs for real.
"""
import functools
import inspect
import os
import re
import secrets
import signal
import threading
import time

from . import guard, system
from .theme import asc


class Stop(Exception):
    """The person doesn't want to go on. Nothing was changed."""


class Back(Exception):
    """One step back."""


class Missing(Exception):
    """A question that has no answer yet."""


class Reached(Exception):
    """The questions are over: from here on the job would do something."""


PATIENCE = 3        # seconds to look for more questions, when all that were known are found


class TooLong(Reached):
    """Looking for questions takes too long."""


def _too_long(*_):
    raise TooLong


class Looking:
    """Stands in for the screen while j++ finds out what a job wants to know. It may look, not touch."""

    def __init__(self, ui, seen):
        self.__dict__.update(ui=ui, seen=seen, said=None, until=None)

    def __getattr__(self, name):
        return getattr(self.ui, name)

    def __setattr__(self, name, value):
        self.__dict__[name] = value                 # what a job notes on the screen is forgotten afterwards

    def capture(self, cmd, root=False, input_text=None, timeout=60, look=False):
        if not (look or guard.read_only(list(cmd))):
            raise Reached
        key = (tuple(cmd), root, input_text)
        if key not in self.seen:
            left = self.until and max(1, self.until - time.monotonic())
            start = time.monotonic()
            found = self.ui.capture(cmd, root=root, input_text=input_text, timeout=min(timeout or left, left) if left else timeout, look=True)
            if left and time.monotonic() - start >= left:
                raise TooLong
            self.seen[key] = found
        return self.seen[key]

    def hurry(self):
        """The known questions are found. More may follow, but nobody wants to wait long for that."""
        if self.until is None:
            self.until = time.monotonic() + PATIENCE
            if threading.current_thread() is threading.main_thread():
                signal.signal(signal.SIGVTALRM, _too_long)
                signal.setitimer(signal.ITIMER_VIRTUAL, PATIENCE)

    def say(self, text, bad=False):
        if text.endswith("...") and not bad:        # "Testing...": the work starts
            raise Reached
        self.said = (text, bad)

    def draw(self, *a, **k):
        pass

    def ready(self, *a, **k):
        raise Reached
    ask = choose = confirm = sure = page = fail = interactive = in_terminal = may_change = blocked = show = getkey = ready


class Field:
    """One question of a form."""

    def __init__(self, key, kind, question="", default="", check=None, optional=False, pairs=(), hint="", blank="", folder=None, quiet=False):
        self.key, self.name, self.kind, self.question = key, key[0], kind, question
        self.default, self.check, self.optional, self.pairs = default, check, optional, list(pairs)
        self.hint, self.blank, self.folder, self.quiet = hint, blank, folder, quiet


class Answer:
    """What was filled in for one question. given: by the sentence that was typed, not in the form."""

    def __init__(self, text="", value=None, done=False, given=False, why=""):
        self.text, self.value, self.done, self.given, self.why = text, value, done, given, why
        self.words = ""                             # of a choice, to find it again in a new list
        self.alone = False                          # filled in by j++, because it was the only choice


class Walk:
    """What a job asks with. Gives the answer when there is one."""

    def __init__(self, form, ui, real):
        self.form, self.ui, self.real, self.fields = form, ui, real, []

    def _answer(self, field, given=None, wrong=None):
        """The answer to a question, or what stands in for it while the form isn't filled in."""
        form = self.form
        old = form.answers.get(field.key)
        if old is None or old.given or not (old.done or old.text or old.why):       # nothing filled in by hand
            old = None
            if given is not None and given != "":
                found = form.fits(field, given)
                old = Answer("" if field.kind == "pick" else str(given), found[0], not found[1], True, found[1])
                old.words = found[2]
            if old is None:
                old = Answer()
            form.answers[field.key] = old
        elif old.done:                              # is it still right, now that the others may have changed?
            form.again(field, old)
        self.fields.append(field)
        if not self.real and (not old.done or form.known <= {f.key for f in self.fields}):
            self.ui.hurry()
        if old.done:
            return old.value
        if self.real:
            if form.acted:                          # it did something already, so it can't start again from the top
                form.alone(field)
                return form.answers[field.key].value
            form.known.add(field.key)
            raise Missing(field)
        if field.kind != "pick":
            return field.default
        if not field.pairs:
            raise Reached
        return field.pairs[0][0]

    def _key(self, name):
        return name, sum(f.name == name for f in self.fields)

    def ask(self, name, question, default="", check=None, given=None, secret=False, optional=False, blank="", quiet=False):
        """A typed answer. check(text) gives a reason in plain words when it can't be right.
        blank: what an empty answer means. quiet: leave it out of the summary."""
        answer = self._answer(Field(self._key(name), "secret" if secret else "text", question, default, check, optional, blank=blank, quiet=quiet), given)
        if secret:
            self.ui.keep_out(answer)
        return answer

    def pick(self, name, options, given=None, hint="", empty="There's nothing to pick from."):
        """A choice. options: texts, or (value, text) pairs. Returns the value."""
        pairs = [o if isinstance(o, tuple) else (o, o) for o in options]
        if not pairs:
            self.ui.say(empty)
            raise Stop
        return self._answer(Field(self._key(name), "pick", hint, pairs=pairs, hint=hint), given)

    def path(self, name, question, kind="any", given=None, check=None):
        """A file or folder: typed, or picked from the folder list. kind: any, file or folder."""
        from .steps import absolute, there

        def wrong(text):
            real = absolute(text)
            why = check(real) if check else there(real)
            if not why and kind == "folder" and not check and os.path.isfile(real):
                why = f"{text} is a file. Give a folder."
            if not why and kind == "file" and os.path.isdir(real):
                why = f"{text} is a folder. Give a file."
            return why
        return self._answer(Field(self._key(name), "path", question, check=wrong, folder=kind), given)

    def yes(self, name, question_yes, question_no="No"):
        return self.pick(name, [(True, question_yes), (False, question_no)])

    def password(self, name="Password", least=8, who="", own=""):
        """A new password, always hidden: typed, or made up by j++ when it is left empty. who: for whom.
        own: the question, when j++ can't make one up because the person must remember it. Returns (password, was it made up)."""
        if own:
            word = self.ask(name, own, secret=True, check=lambda t: None if len(t) >= least else f"At least {least} letters, please. Four words are good, like: soup window green tractor")
            self.ask(f"{name} again", "The same password again, to be sure.", secret=True, quiet=True, check=lambda t: None if t == word else "That isn't the same. Type it again.")
            return word, False
        word = self.ask(name, f"The new password{' for ' * bool(who)}{who}. Leave it empty and j++ makes a strong one, shown once at the end.", secret=True, optional=True,
                        blank="j++ makes a strong one", check=lambda t: None if len(t) >= least else f"Use at least {least} characters, or leave it empty.")
        if not word:
            self.form.made_up = self.form.made_up or strong_password()
            return self.form.made_up, True
        self.ask(f"{name} again", "The same password again, to be sure.", secret=True, quiet=True, check=lambda t: None if t == word else "That isn't the same. Type it again.")
        return word, False


class Form:
    """The questions of one job and what was filled in so far."""

    def __init__(self, ui, title, names, job):
        self.ui, self.title, self.names, self.job = ui, title, list(names), job
        self.answers, self.fields, self.seen, self.asked = {}, [], {}, {}
        self.kept = {}                              # lists that take long to make, for the next question of this form
        self.known = set()                          # questions that surely come
        self.more = False                           # more questions may follow after these
        self.refusal = ""                           # why the job doesn't want these answers
        self.acted = False                          # the job did something already
        self.made_up = ""

    # ---------- what is asked ----------
    def look(self):
        """Find the questions, with the answers so far."""
        ui = Looking(self.ui, self.seen)
        walk = ui.walk = Walk(self, ui, False)
        self.more, self.refusal, ended = False, "", False
        was, system.ASKED = system.ASKED, self.asked
        try:
            self.job(ui, walk)
            ended = True
        except Stop:
            ended = True
        except TooLong:
            self.more = True
        except Reached:
            pass
        except Exception:                           # it can't go on without the answers that are missing
            self.more = True
        finally:
            signal.setitimer(signal.ITIMER_VIRTUAL, 0)
            system.ASKED = was
        self.fields = walk.fields
        self.known = {f.key for f in walk.fields}
        missing = self.missing()
        if missing and self.names and not self.more:
            self.more = ended or len(self.fields) == 1 < len(self.names) and self.fields[0].kind != "pick"
        if ended and not missing and ui.said and ui.said[1]:
            self.refusal = ui.said[0]

    def settle(self):
        """Look again after an answer. Where there is one choice there is nothing to choose, so that is filled in.
        Only for the next question: what can be chosen further on may still change with the answers before it."""
        for _ in range(20):
            self.look()
            only = self.missing()
            if not only or len(only.pairs) != 1 or self.answers[only.key].why:
                return
            self.take(only, choice=0)
            self.answers[only.key].alone = True

    def missing(self):
        return next((f for f in self.fields if not self.answers[f.key].done), None)

    def later(self):
        """Names of questions that can only be asked once the ones above are answered."""
        known = {f.name for f in self.fields}
        last = max((n for n, name in enumerate(self.names) if name in known), default=-1)
        return self.names[last + 1:] if self.more and self.missing() else []

    # ---------- what was answered ----------
    def fits(self, field, text):
        """(value, why it can't be right, words to show) for a typed answer or the value of a choice."""
        if field.kind == "pick":
            for value, words in field.pairs:
                if str(value).lower() == str(text).lower() or words.lower() == str(text).lower():
                    return value, "", words
            return None, f"There's no {text} here. Pick one from the list.", ""
        there = field.kind == "path" and os.path.lexists(str(text))         # a real name may end with a space, or have two lines
        text = text if field.kind == "secret" or there else str(text).strip()
        if not text:
            text = field.default
            if not text:
                return "", "" if field.optional else "Type an answer first. Esc goes back.", ""
        why = "That has to be one line." if not there and re.search(r"[\x00-\x1f\x7f]", text) else field.check(text) if field.check else None
        if field.kind == "path" and not why:
            text = os.path.abspath(os.path.expanduser(text))
        return text, why or "", ""

    def again(self, field, answer):
        if field.kind != "pick":
            answer.value, answer.why, _ = self.fits(field, answer.text)
            answer.done = not answer.why
            return
        if answer.alone and len(field.pairs) > 1:   # now there is something to choose
            answer.done, answer.alone = False, False
            return
        for how in (lambda v, t: v is answer.value, lambda v, t: v == answer.value, lambda v, t: t == answer.words):
            for value, words in field.pairs:
                if how(value, words):
                    answer.value, answer.words = value, words
                    return
        answer.done, answer.value = False, None

    def take(self, field, text=None, choice=None):
        """Fill in one answer: a text, or the number of a choice. Returns why it can't be right, or ""."""
        answer = self.answers[field.key]
        answer.given = answer.alone = False
        if choice is not None:
            answer.value, answer.words = field.pairs[choice]
            answer.done, answer.why, answer.text = True, "", ""
        else:
            answer.text = text
            answer.value, answer.why, _ = self.fits(field, text)
            answer.done = not answer.why
        return answer.why

    def shown(self, field):
        """An answer as it may be read by everybody."""
        a = self.answers[field.key]
        if not a.done:
            return ""
        if field.kind == "pick":
            return next((t for v, t in field.pairs if v is a.value or v == a.value), str(a.value)).strip().split("  ")[0].strip()
        if not a.value:
            return field.blank or "-"
        return asc("\u2022") * 8 if field.kind == "secret" else str(a.value)

    def summary(self):
        """[(question, answer)] for the last look before saying yes. Nothing for a job with one question."""
        rows = [(f.name, self.shown(f)) for f in self.fields if self.answers[f.key].done and not f.quiet]
        return rows if len(rows) > 1 else []

    # ---------- the run ----------
    def alone(self, field, start=0):
        """Ask one question by itself."""
        ui = self.ui
        if field.kind == "pick":
            why = self.answers[field.key].why
            i = ui.choose(self.title, [t for _, t in field.pairs], hint=field.hint, start=start,
                          status=[(field.name, "plain")] + ([(why, "bad")] if why else []))
            if i is None:
                raise Stop if ui.pending else Back
            self.take(field, choice=i)
            return
        for _ in range(20):
            text = ui.ask(field.question, field.default, secret=field.kind == "secret", empty=field.optional)
            if text is None:
                raise Stop if ui.pending else Back
            why = self.take(field, text)
            if not why:
                return
            ui.say(why, bad=True)
        raise Stop

    def fill(self, came_back):
        """Ask for what is still missing. came_back: from the last question, to change something."""
        self.look()
        if len(self.fields) == 1 and self.fields[0].kind == "pick" and not self.later():
            field = self.fields[0]
            old = self.answers[field.key]
            at = next((n for n, (v, _) in enumerate(field.pairs) if old.done and v == old.value), 0)
            try:
                self.alone(field, at)
            except Back:
                return False
            return True
        return self.ui.fill_in(self, came_back)

    def run(self):
        ui, before = self.ui, (self.ui.form, self.ui.walk)
        came_back = False
        try:
            while True:
                walk = Walk(self, ui, True)
                self.acted, ui.form, ui.walk = False, self, walk
                try:
                    if not came_back:
                        self.fields = walk.fields
                        return self.job(ui, walk)
                except Missing as e:
                    field, self.seen = e.args[0], {}
                    self.look()
                    if field.key not in [f.key for f in self.fields]:
                        try:                        # the search didn't come this far, so it is asked by itself
                            self.alone(field)
                        except Back:
                            raise Stop from None
                        continue
                except Back:
                    if self.acted or not any(not self.answers[f.key].given for f in walk.fields):
                        raise Stop from None
                    came_back, self.seen = True, {}
                if not self.fill(came_back):
                    ui.say("Stopped. Nothing was changed.")
                    return None
                came_back = False
        except Stop:
            return None
        finally:
            ui.form, ui.walk = before


def kept(fn):
    """For a list that takes long on a big server: fn(ui, ...) is asked once in a form, not again for each of its questions.
    Outside a form, and once the job did something, it is always asked anew."""
    @functools.wraps(fn)
    def run(ui, *args):
        form = getattr(ui, "form", None)
        if form is None or form.acted:
            return fn(ui, *args)
        key = (fn.__module__, fn.__name__, *args)
        if key not in form.kept:
            form.kept[key] = fn(ui, *args)
        return list(form.kept[key])
    return run


def guided(title, *names):
    """A job with questions: the function gets a Walk after ui."""
    def wrap(fn):
        @functools.wraps(fn)
        def run(ui, target=None, **said):
            walk = ui.walk
            if walk and not walk.form.acted:        # a job inside another job: its questions belong to the same form
                return fn(ui, walk, target, **said)
            form = Form(ui, title, names, lambda ui, walk: fn(ui, walk, target, **said))
            if ui.refill and ui.refill[0] == title:     # its list is made again, so it doesn't ask again
                form.answers = ui.refill[1]
            ui.refill = None
            return form.run()
        run.__signature__ = inspect.Signature([
            inspect.Parameter("ui", inspect.Parameter.POSITIONAL_OR_KEYWORD),
            inspect.Parameter("target", inspect.Parameter.POSITIONAL_OR_KEYWORD, default=None),
            inspect.Parameter("said", inspect.Parameter.VAR_KEYWORD)])
        return run
    return wrap


def strong_password(size=18):
    letters = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"      # without l, 1, O and 0
    return "-".join("".join(secrets.choice(letters) for _ in range(size // 3)) for _ in range(3))
