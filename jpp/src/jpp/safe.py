"""A safe for passwords and keys: one file, locked with one password (gpg, AES-256). Each person has their own."""
import json
import os
import re
import time

from . import system
from .steps import Run, action, carry_out, guided, need, q, table
from .things import Thing

FILE = os.path.expanduser("~/.local/share/jpp/safe.gpg")


def ready(ui):
    return need(ui, "gpg gpg-agent", "gpg locks the safe.", "gpg", lean=True)


def opened(ui, word):
    """The things in the safe, or None when the password is wrong."""
    code, out = ui.capture(["gpg", "--batch", "--quiet", "--no-tty", "--pinentry-mode", "loopback", "--passphrase-fd", "0", "--decrypt", FILE], input_text=word + "\n", timeout=60)
    try:
        return json.loads(out[out.index("{"):]) if code == 0 else None
    except ValueError:
        return None


def ask_word(ui, w):
    """The password of the safe and what is in it."""
    word = w.ask("Password of the safe", "The password of the safe:", secret=True)
    items = opened(ui, word)
    if items is None:
        ui.say("That isn't the password of the safe.", bad=True)
        return None, None
    return word, items


def store(items, word, new=False):
    """The steps that write the safe. The text never touches the disk unlocked."""
    line = (f"umask 077; mkdir -p {q(os.path.dirname(FILE))}; gpg --batch --yes --quiet --no-tty --pinentry-mode loopback --passphrase-fd 0 --symmetric --cipher-algo AES256 --s2k-digest-algo SHA512 --s2k-count 65011712 --no-symkey-cache -o {q(FILE + '.new')} "
            f"&& {{ [ ! -e {q(FILE)} ] || cp -p {q(FILE)} {q(FILE + '.old')}; }} && mv {q(FILE + '.new')} {q(FILE)}")
    return [Run(line, data=word + "\n" + json.dumps(items), root=False, show=f"write {FILE}   (locked)", undo=f"rm -f {q(FILE)}" if new else f"mv {q(FILE + '.old')} {q(FILE)}")]


@action("safe.new")
@guided("Make a safe", "Password of the safe")
def new(ui, w, target=None, **said):
    if os.path.exists(FILE):
        ui.say("You have a safe already. Type: put a password in the safe")
        return
    word, _ = w.password("Password of the safe", 12, own="One password for the safe, a long one that you can remember. At least 12 letters:")
    if not ready(ui):
        return
    carry_out(ui, "Make the safe?", store({}, word, new=True), "Your safe is ready. Next: put a password in the safe", ["Without its password, nobody can open it, not even an admin or j++. There is no way to get it back.", f"It is the file {FILE}. A backup of your home folder has it too."])


def there(ui):
    if not os.path.exists(FILE):
        ui.say("You have no safe yet. Type: make a safe")
        return False
    return ready(ui)


@action("safe.list")
@guided("What is in the safe", "Password of the safe")
def show_all(ui, w, target=None, **said):
    if not there(ui):
        return
    word, items = ask_word(ui, w)
    if items is None:
        return
    ui.page("The safe", table([(n, i.get("login", ""), i.get("note", ""), i.get("changed", "")) for n, i in sorted(items.items())], ["Name", "Login name", "Note", "Changed"], of=lambda r: Thing("secret", r[0])) or
            "The safe is empty. Type: put a password in the safe")


@action("safe.add")
@guided("Put something in the safe", "Password of the safe", "Name", "Login name", "Secret", "Note")
def add(ui, w, target=None, **said):
    if not there(ui):
        return
    word, items = ask_word(ui, w)
    if items is None:
        return
    name = w.ask("Name", "What is it for? Like router or bank:", given=target, check=lambda t: None if re.fullmatch(r"[^\n]{1,60}", t) else "At most 60 letters.")
    old = items.get(name, {})
    login = w.ask("Login name", "Login name, if there is one:", old.get("login", ""), optional=True)
    from .form import strong_password
    secret = w.ask("Secret", "The password or key. Leave it empty and j++ makes a strong password:", secret=True, optional=True)
    made = not secret
    secret = secret or strong_password()
    note = w.ask("Note", "A note, like the web address:", old.get("note", ""), optional=True)
    fresh = {**items, name: {"login": login, "secret": secret, "note": note, "changed": time.strftime("%Y-%m-%d")}}
    if carry_out(ui, f"Put {name} in the safe?" if not old else f"Change {name} in the safe?", store(fresh, word), f"{name} is in the safe.", ["There is one with this name. Its old password is gone then."] if old else []) and made:
        ui.page(name, f"The new password for {name}:\n\n    {secret}\n\nIt is in the safe too.")


@action("safe.get")
@guided("Get something out of the safe", "Password of the safe", "Which one")
def get(ui, w, target=None, **said):
    if not there(ui):
        return
    word, items = ask_word(ui, w)
    if items is None:
        return
    name = w.pick("Which one", [(n, f"{n}   {i.get('login', '')}") for n, i in sorted(items.items())], given=target, empty="The safe is empty. Type: put a password in the safe")
    i = items[name]
    ui.page(name, "\n".join(x for x in (f"Login name   {i['login']}" if i.get("login") else "", f"Password     {i['secret']}", f"Note         {i['note']}" if i.get("note") else "", f"Changed      {i.get('changed', '')}", "", "Press Esc when you have it, so nobody else reads it.") if x or x == ""))


@action("safe.remove")
@guided("Throw something out of the safe", "Password of the safe", "Which one")
def remove(ui, w, target=None, **said):
    if not there(ui):
        return
    word, items = ask_word(ui, w)
    if items is None:
        return
    name = w.pick("Which one", sorted(items), given=target, empty="The safe is empty.")
    carry_out(ui, f"Throw {name} out of the safe?", store({n: i for n, i in items.items() if n != name}, word), f"{name} is no longer in the safe.")


@action("safe.password")
@guided("New password for the safe", "Password of the safe", "New password")
def password(ui, w, target=None, **said):
    if not there(ui):
        return
    word, items = ask_word(ui, w)
    if items is None:
        return
    fresh, _ = w.password("New password", 12, own="The new password. At least 12 letters:")
    if carry_out(ui, "Change the password of the safe?", store(items, fresh) + [Run(f"rm -f {q(FILE + '.old')}", root=False)], "The safe has the new password.", ["Copies of the safe in old backups still open with the old one."], undoable=False):
        return


@action("safe.copy")
@guided("Copy the safe to another place", "Folder")
def copy(ui, w, target=None, **said):
    if not there(ui):
        return
    folder = w.path("Folder", "Into which folder? It stays locked there:", "folder").rstrip("/")
    to = f"{folder}/safe-{time.strftime('%Y-%m-%d')}.gpg"
    root = not os.access(folder, os.W_OK)
    carry_out(ui, "Copy the safe?", [Run(f"cp {q(FILE)} {q(to)}", undo=f"rm -f {q(to)}", root=root)], f"It is in {to}. On another computer, this opens it: gpg -d {os.path.basename(to)}", [f"{system.gigabytes(os.path.getsize(FILE))}, locked with the password of the safe."], ask=False)
