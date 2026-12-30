"""Favorites: the last box on the home screen. It holds only what somebody pinned: jobs, screens and areas.

A pin is the name of a job ("mailbox.add") or of a place ("go:Mail server/Mailboxes"). They are kept with the other settings
of this person. Pinning something never starts, opens or changes it.
"""
import re

from . import match, spec
from .theme import S

NAME = "Favorites"
_BOX = r"(?: (?:my|the))? favou?rites?$"
TAKE = re.compile(r"^(?:remove|delete|unpin|take|drop) (.+?) (?:from|off|out of|in)" + _BOX + r"|^unpin (.+)$", re.I)
PUT = re.compile(r"^(?:add|pin|put|save|keep) (.+?) (?:to|in|into|on)" + _BOX + r"|^pin (.+)$", re.I)
OPEN = re.compile(r"^(?:(?:open|show|go to)(?: my| the)? )?favou?rites?$", re.I)
THIS = {"this", "it", "this screen", "this page", "this one", "this window"}


def pins(ui):
    """What is pinned now. Something that a newer j++ no longer has is left out."""
    return [p for p in ui.settings.get("favorites", []) if p in spec.JOBS or p in match.SCREENS]


def facts(pin):
    """(name, where it is)"""
    if pin in match.SCREENS:
        area, screen, _ = match.SCREENS[pin]
        return (screen or area)["name"], area["name"] if screen else area["inside"] or "Home"
    label, area, screen = match.find_label(pin)
    return label, f"{area} \u203a {screen}"


def keep(ui, found):
    from .app import save_settings
    ui.settings["favorites"] = found
    save_settings(ui.settings)
    renew(ui)


def flip(ui, pin):
    """Pin it, or take it away when it is pinned already."""
    now = pins(ui)
    keep(ui, [p for p in now if p != pin] if pin in now else now + [pin])


def id_of(item):
    """What a card on the screen would be as a pin, or None."""
    if item.kind == "pin":
        return item.data
    if item.kind == "area":
        return f"go:{item.data['name']}"
    if item.kind == "sub":
        return f"go:{item.data[0]['name']}/{item.data[1]['name']}"
    return item.data["action"] if item.kind == "option" else None


# ---------- its screen ----------

def line(ui):
    """What stands on the box of the home screen."""
    return " \u00b7 ".join(facts(p)[0] for p in pins(ui)) or "What you pin"


def screen(ui):
    from .ui import Item, Screen
    items = [Item(n, *facts(p), "pin", p) for n, p in enumerate(pins(ui), 1)]
    items.append(Item(len(items) + 1, "Add a favorite", "", "add"))
    return Screen(["j++", NAME], "", items, status="health", accent=ui.accent_of(NAME))


def is_open(ui):
    return ui.stack[-1].crumbs[1:2] == [NAME]


def renew(ui):
    """After a change: the box on the home screen, and the screen itself when it is open. Nothing else moves."""
    for n, scr in enumerate(ui.stack):
        if scr.crumbs[1:2] == [NAME]:
            new = screen(ui)
            new.sel, new.scroll = min(scr.sel, len(new.items) - 1), scr.scroll
            ui.stack[n] = new
        for it in scr.items:
            if it.kind == "favorites":
                it.body = line(ui)


# ---------- adding ----------

def results(words):
    """[(pin, name, where)] for what was typed: what a whole sentence means first, and then everything with these words."""
    meant = [r[1] for r in match.match(words)[0] if r[0] >= 0.75] if " " in words.strip() else []
    ids = dict.fromkeys(meant + [r[1] for r in match.find(words, places=True)])
    return [(p, *facts(p)) for p in list(ids)[:60]]


def look_for(ui, words=None):
    """Search in everything. One click on a line pins it, another one takes it away. The list stays open."""
    words = words or ui.ask("Search for:")
    if not words:
        return
    rows = results(words)
    if not rows:
        ui.say(f'Nothing in j++ has to do with "{words}".', bad=True)
        return
    long, lines = max(len(r[1]) for r in rows), []

    def text(n):
        return f"{S['ok'] if rows[n][0] in pins(ui) else ' ' * len(S['ok'])} {rows[n][1]:<{long}}  {rows[n][2]}"

    def click(n):
        flip(ui, rows[n][0])
        lines[n] = text(n)
    lines += [text(n) for n in range(len(rows))]
    ui.choose(f"Add: {words}", lines, status=[("", "plain")], toggle=click)


def fitting(ui, words):
    """The pins that these words are about. The exact name wins."""
    asked = [w.removesuffix("s") for w in re.findall(r"[\w+-]+", words.lower()) if w not in ("the", "my", "a", "an")]
    rows = [(p, *facts(p)) for p in pins(ui)]
    return [r[0] for r in rows if r[1].lower() == words.lower().strip()] or \
        [r[0] for r in rows if asked and all(w in r[1].lower() for w in asked)] or \
        [r[0] for r in rows if asked and all(w in f"{r[1]} {r[2]}".lower() for w in asked)]


def typed(ui, text):
    """"favorites", "pin the firewall", "remove mailboxes from favorites". True when it was about them."""
    words = " ".join(text.strip().rstrip(".!").split())
    if OPEN.match(words):
        ui.stack = [ui.stack[0], screen(ui)]
        return True
    take, put = TAKE.match(words), PUT.match(words)
    if not take and not put:
        return False
    what = next(g for g in (take or put).groups() if g)
    here = "/".join(["go:" + ui.window()[0]] + [n for n in ui.window()[1:] if n])
    if take:
        found = [here] if what.lower() in THIS and here in pins(ui) else fitting(ui, what)
        if len(found) > 1:
            i = ui.choose("Remove from Favorites", [f"{facts(p)[0]}  {facts(p)[1]}" for p in found])
            if i is None:
                return True
            found = [found[i]]
        if found:
            flip(ui, found[0])
            ui.say(f"{facts(found[0])[0]} isn't in Favorites any more.")
        else:
            ui.say(f"{what} isn't in Favorites.", bad=True)
        return True
    if what.lower() in THIS:
        found = [here] if here in match.SCREENS else []
    else:
        what = re.sub(r"^(?:the|my) ", "", what, flags=re.I)
        rows = results(what)
        same = {what.lower(), what.lower() + "s", what.lower() + "es", what.lower().removesuffix("s")}
        found = [p for p, name, _ in rows if name.lower() in same]
        if not found:
            look_for(ui, what)
            return True
    if found and found[0] not in pins(ui):
        flip(ui, found[0])
    ui.say(f"{facts(found[0])[0]} is in Favorites." if found else "Open a screen first, then type: pin this", bad=not found)
    return True


# ---------- the right button and the key A ----------

def entry(ui, pin):
    from .menus import Entry
    return Entry("Remove from Favorites" if pin in pins(ui) else "Add to Favorites", lambda ui: flip(ui, pin))


def jobs(ui):
    from .menus import Entry
    return [Entry("Add a favorite", lambda ui: look_for(ui))] + [Entry(f"Remove {facts(p)[0]}", lambda ui, p=p: flip(ui, p)) for p in pins(ui)]


def actions(ui):
    """A in Favorites: add one, or remove one, without a mouse."""
    found = jobs(ui)
    i = ui.choose("Actions", [e.label for e in found], status=[("", "plain")])
    if i is not None:
        found[i].start(ui)
