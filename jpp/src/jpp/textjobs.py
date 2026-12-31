"""Small jobs with text files, and with the command line of a person: count, sort, first and last lines, follow, find and
replace, short names for commands, own folders for programs. Also what a website answers first, and a downloaded .deb file."""
import os
import re

from . import history, notepad, system
from .steps import Put, Run, absolute, action, carry_out, guided, is_number, look, need, needs_admin, q, read, table, there

BIG = 5_000_000


def a_file(w, said, target, name="Which file"):
    return absolute(w.path(name, "Which file?", "file", given=said.get("path") or target, check=there))


def text_of(ui, path):
    """The text of a file, or None after saying why not."""
    ok, out = look(ui, "head", "-c", str(BIG + 1), path, root=needs_admin(path, write=False))
    if not ok:
        ui.fail(f"Couldn't read {path}", out)
        return None
    if "\0" in out or "\ufffd" in out:
        ui.say(f"{path} isn't a text file.", bad=True)
        return None
    if len(out) > BIG:
        ui.say(f"{path} is too big for this: more than {system.gigabytes(BIG)}.", bad=True)
        return None
    return out


@action("text.count")
@guided("Count the words in a file", "Which file")
def count(ui, w, target=None, **said):
    path = a_file(w, said, target)
    ok, out = look(ui, "wc", "-l", "-w", "-m", "-c", path, root=needs_admin(path, write=False))
    if not ok:
        ui.fail(f"Couldn't read {path}", out)
        return
    n = [int(x) for x in out.split()[:4]]
    ui.page(path, table([("Lines", f"{n[0]:,}"), ("Words", f"{n[1]:,}"), ("Letters", f"{n[2]:,}"), ("Size", system.gigabytes(n[3]))]))


def part(ui, w, target, said, tool):
    path = a_file(w, said, target)
    n = w.ask("How many", "How many lines?", "10", check=is_number(1, 5000), given=said.get("n"))
    ok, out = look(ui, tool, "-n", n, path, root=needs_admin(path, write=False))
    ui.page(f"The {'last' if tool == 'tail' else 'first'} {n} lines of {path}", out or "It is empty.") if ok else ui.fail(f"Couldn't read {path}", out)


@action("text.last")
@guided("Last lines of a file", "Which file", "How many")
def last(ui, w, target=None, **said):
    part(ui, w, target, said, "tail")


@action("text.first")
@guided("First lines of a file", "Which file", "How many")
def first(ui, w, target=None, **said):
    part(ui, w, target, said, "head")


@action("text.follow")
@guided("Follow a file while it grows", "Which file")
def follow(ui, w, target=None, **said):
    path = a_file(w, said, target)
    notepad.live(ui, os.path.basename(path), ["tail", "-n", "200", "-F", path], root=needs_admin(path, write=False))


@action("text.sort")
@guided("Sort the lines of a file", "Which file", "How", "Save as")
def sort(ui, w, target=None, **said):
    path = a_file(w, said, target)
    how = w.pick("How", [("", "By letters, A to Z"), ("-r", "Z to A"), ("-n", "By number, small to big"), ("-nr", "By number, big to small"), ("-u", "A to Z, and each line only once")])
    ok, out = look(ui, "sort", *([how] if how else []), path, root=needs_admin(path, write=False))
    if not ok:
        ui.fail(f"Couldn't sort {path}", out)
        return
    to = w.pick("Save as", [("", "Only show it"), ("new", f"A new file, {path}.sorted"), ("same", "In the file itself")])
    if not to:
        ui.page(f"{path}, sorted", out)
        return
    goal = path if to == "same" else path + ".sorted"
    if to == "new" and os.path.lexists(goal):
        ui.say(f"{goal} is there already.", bad=True)
        return
    root = needs_admin(goal)
    carry_out(ui, f"Save {goal}?", [Put(goal, out, root=root)], f"{goal} is sorted.", ask=to == "same")


@action("text.replace")
@guided("Find and replace in a file", "Which file", "Find", "Replace with")
def replace(ui, w, target=None, **said):
    path = a_file(w, said, target)
    text = text_of(ui, path)
    if text is None:
        return
    old = w.ask("Find", "Which text shall be replaced? Exactly as it is in the file:", check=lambda t: None if t in text else f"That isn't in {os.path.basename(path)}. Small and big letters count.")
    new = w.ask("Replace with", "By which text? Leave it empty to delete the old one.", optional=True, blank="nothing: delete it")
    n = text.count(old)
    carry_out(ui, f"Replace it in {os.path.basename(path)}?", [Put(path, text.replace(old, new or ""), root=needs_admin(path))], f"Replaced {system.many(n, 'time')} in {path}.", [f"\"{old}\" is there {system.many(n, 'time')}, and becomes \"{new or ''}\"."])


# ---------- the command line of a person ----------

def home_file(name):
    return os.path.join(os.path.expanduser("~"), name)


def put_line(ui, path, line, drop):
    """A step that writes this line into a file of the home folder, and takes away older ones that fit drop."""
    text = "".join(ln for ln in (read(ui, path) or "").splitlines(True) if not re.search(drop, ln))
    return Put(path, (text.rstrip("\n") + "\n" if text.strip() else "") + (line + "\n" if line else ""), "644", root=False)


@action("shell.alias")
@guided("A short name for a command", "Name", "Command")
def alias(ui, w, target=None, **said):
    path = home_file(".bash_aliases")
    have = dict(re.findall(r"(?m)^alias ([\w.-]+)='(.*)'$", read(ui, path) or ""))
    if have and w.pick("What", [("new", "Make one"), ("off", f"Remove one   ({', '.join(have)})")], given="new" if said.get("name") else None) == "off":
        name = w.pick("Which one", [(n, f"{n}   {c}") for n, c in have.items()])
        carry_out(ui, f"Remove the short name {name}?", [put_line(ui, path, "", rf"^alias {re.escape(name)}=")], f"{name} is gone, from the next login on.")
        return
    name = w.ask("Name", "The short name, like ll:", given=said.get("name"), check=lambda t: None if re.fullmatch(r"[A-Za-z][\w.-]{0,30}", t) else "Letters and numbers only, like ll")
    command = w.ask("Command", f"What shall {name} do? Like ls -la /var/log:", check=lambda t: "Without ' in it, please." if "'" in t else None)
    real = system.have(name)
    plan = [put_line(ui, path, f"alias {name}='{command}'", rf"^alias {re.escape(name)}=")]
    if ".bash_aliases" not in (read(ui, home_file(".bashrc")) or ""):
        plan.append(put_line(ui, home_file(".bashrc"), "[ -f ~/.bash_aliases ] && . ~/.bash_aliases", r"^\[ -f ~/\.bash_aliases \]"))
    carry_out(ui, f"Make the short name {name}?", plan, f"{name} runs {command}, from the next login on.", [f"There is a program {name} already. On your command line, yours comes first."] if real else [])


@action("shell.path")
@guided("Find programs in a folder of my own", "Which folder")
def path_(ui, w, target=None, **said):
    folder = absolute(w.path("Which folder", "Which folder has the programs?", "folder", given=said.get("path") or target, check=lambda t: there(t) if os.path.lexists(absolute(t)) or not os.path.isdir(os.path.dirname(absolute(t))) else None))
    if folder in os.environ.get("PATH", "").split(":"):
        ui.say(f"Programs in {folder} are found already.")
        return
    rc = home_file(".bashrc")
    carry_out(ui, f"Find programs in {folder}?", [*([] if os.path.isdir(folder) else [Run(f"mkdir -p {q(folder)}", undo=f"rmdir {q(folder)}", root=False)]), put_line(ui, rc, f"export PATH=\"$PATH:{folder}\"", rf'^export PATH="\$PATH:{re.escape(folder)}"$')], f"From the next login on, programs in {folder} start by their name.", ["Only for you. Others don't notice.", f"The files there must be allowed to run. If one isn't, type: make {folder}/NAME executable"])


@action("shell.umask")
@guided("Rights of new files", "Who may read them")
def umask(ui, w, target=None, **said):
    now = os.umask(0o022)
    os.umask(now)
    value = w.pick("Who may read them", [("022", "Everybody may read, only you may write   (022, the usual)"), ("027", "Your group may read, others see nothing   (027)"), ("002", "Your group may write too, others may read   (002)"), ("077", "Only you   (077)")], hint="For files that you make from the next login on")
    carry_out(ui, "Change the rights of new files?", [put_line(ui, home_file(name), f"umask {value}", r"^umask \d+$") for name in (".profile", ".bashrc")], f"New files get these rights from the next login on (umask {value}).", ["Files that are there already stay as they are."])


# ---------- what a website answers first ----------

@action("net.headers")
@guided("What a website answers first", "Address")
def headers(ui, w, target=None, **said):
    url = w.ask("Address", "Address of the website, like https://example.com:", given=said.get("url") or said.get("domain") or target, check=lambda t: None if re.fullmatch(r"(https?://)?[\w.-]+(:\d+)?(/\S*)?", t) else "Like https://example.com")
    url = url if "://" in url else "https://" + url
    if not need(ui, "curl", "curl asks websites."):
        return
    ok, out = look(ui, "curl", "-sS", "-I", "-L", "--max-time", "20", url, timeout=30)
    ui.page(f"What {url} answers first", out.replace("\r", "").strip()) if ok else ui.fail(f"{url} doesn't answer", out)


# ---------- a .deb file that was downloaded ----------

@action("updates.file")
@guided("Install a downloaded package (.deb)", "Which file")
def deb(ui, w, target=None, **said):
    path = absolute(w.path("Which file", "Which .deb file?", "file", given=said.get("path") or target, check=lambda t: there(t) or (None if t.endswith(".deb") else "It should end in .deb")))
    ok, out = look(ui, "dpkg-deb", "-f", path, "Package", "Version", "Maintainer", "Description", root=needs_admin(path, write=False))
    info = dict(re.findall(r"(?m)^(\w+): (.*)$", out))
    if not ok or "Package" not in info:
        ui.fail(f"{path} is no package, or it is damaged", out)
        return
    name = info["Package"]
    lines = [f"{name} {info.get('Version', '')}: {info.get('Description', '')}", f"Made by {info.get('Maintainer', '?')}.", "Debian didn't check this file. Only install it when you trust where it came from. No updates come by themselves."]
    if not ui.confirm(f"Install {name}?", [*lines, "", f"This runs: sudo apt-get install {path}"], 1):
        return
    had = system.installed(name)
    code = ui.interactive(f"DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -y --allow-downgrades {q(path)}", root=True, wait=False)
    if system.installed(name) and (code == 0 or not had):
        history.add(f"Installed {name} from {path}", f"sudo apt-get install {path}", undo=None if had else [f"apt-get remove -y {q(name)}"], undo_what=f"Remove {name}", root=True)
        if code:                                                # apt also complains when another package is broken
            ui.say(f"{name} is installed, but another package has a problem. Type: repair the packages", bad=True)
        else:
            ui.say(f"{name} is installed." + ("" if had else " Type undo to remove it."))
    elif not ui.msg_bad:
        ui.say(f"{name} couldn't be installed.", bad=True)

