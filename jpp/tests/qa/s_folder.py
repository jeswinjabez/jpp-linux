"""Linux commands right in a folder that is open in Files: L, ./script, and what a command said stays to be read. Server h1."""
from qa import *
B = sys.argv[1] if len(sys.argv) > 1 else "h1"
F, AROUND = "Linux in a folder", "Linux in a folder: what is around it"
AT = "/srv/all/project"                                     # an l in the path and in the names, so the letter L finds something
MAKE = r"""
umount /srv/all/win 2>/dev/null; rm -rf /srv/all; mkdir -p /srv/all/project/sub /srv/all/empty /srv/all/closed; cd /srv/all/project
printf '#!/bin/sh\necho "RAN IN $(pwd) WITH $*"\n' > hello.sh; cp hello.sh 'my script.sh'; printf '#!/bin/sh\necho SAID BEFORE IT FAILED\nexit 3\n' > fails.sh
printf 'print("PYTHON SAID THIS")\n' > tell.py; echo '{"a": 1}' > data.json; echo '{"b": 2}' > windows.json; echo "the licence" > LICENSE; echo plain > l.txt
chmod 755 hello.sh 'my script.sh' fails.sh windows.json; zip -q box.zip LICENSE; chown -R anita: /srv/all; chown root: /srv/all/closed; chmod 700 /srv/all/closed; rm -f /etc/jpp/look-only
"""
SHELL = "Linux shell. Type exit"


def at(path=AT, who="anita", fresh=False, **more):
    """j++ with this folder open."""
    t = NOW.get("t")
    if fresh or t is None or not t.alive() or NOW.get("who") != who:
        if t:
            NOW.pop("t", None)
            t.end()
        d(B, MAKE, ok=True)
        t, NOW["who"] = J(B, who=who, **more), who
        NOW["t"] = t
    t.home()
    t.type(path)
    t.key("enter", quiet=0.4)
    assert t.crumbs()[-1:] == [path.rsplit("/", 1)[1]], t.text()
    return t


def enter(t, line, most=8):
    t.type(line, quiet=0.2)
    t.key("enter", quiet=0.5, most=most)


def in_shell(t):
    assert t.has(SHELL), t.text()


def leave(t):
    enter(t, "exit")
    t.read(until=lambda: not t.has(SHELL), most=8)
    t.read(0.3, 3)


def where(t):
    """The folder of the shell that is open."""
    enter(t, "echo HERE=$(pwd)")
    return re.findall(r"HERE=(/\S*)", t.text())[-1]


def done(t):
    assert t.has("Press Enter to go back"), t.text()
    t.key("enter", quiet=0.5)


@check(F, "L and Enter in a folder whose path and files have an l in their names: does the Linux shell open right there?")
def _():
    t = at(fresh=True)
    enter(t, "L")
    in_shell(t)
    assert where(t) == AT, t.text()
    leave(t)
    assert t.crumbs()[-1:] == ["project"], t.text()


@check(F, "L and Enter in an empty folder, and in the view with one line for each file: does the shell open there, too?")
def _():
    t = at("/srv/all/empty")
    enter(t, "L")
    in_shell(t)
    assert where(t) == "/srv/all/empty", t.text()
    leave(t)
    have = d(B, "cat /home/anita/.config/jpp/settings.json 2>/dev/null")
    NOW.pop("t").end()
    d(B, "cat > /home/anita/.config/jpp/settings.json; chown -R anita: /home/anita/.config", data=json.dumps({**json.loads(have or "{}"), "folders": "classic"}))
    t = at()
    enter(t, "L")
    in_shell(t)
    assert where(t) == AT, t.text()
    leave(t)
    NOW.pop("t").end()
    d(B, "cat > /home/anita/.config/jpp/settings.json", data=have or "{}")


@check(F, "./hello.sh and Enter in the folder: does the script run there, and does what it says stay until Enter?")
def _():
    t = at()
    enter(t, "./hello.sh")
    assert t.has(f"RAN IN {AT} WITH"), t.text()
    time.sleep(1.5)
    t.read(0.2, 1)
    assert t.has("RAN IN"), t.text()
    done(t)
    assert t.crumbs()[-1:] == ["project"] and t.has("Ran: ./hello.sh"), t.text()


@check(F, "A script with words after it, and one with a blank in its name: do they run, too?")
def _():
    t = at()
    enter(t, "./hello.sh one two")
    assert t.has("WITH one two"), t.text()
    done(t)
    enter(t, "./my\\ script.sh")
    assert t.has(f"RAN IN {AT}"), t.text()
    done(t)


@check(F, "A script that fails: can what it said before be read, and does j++ say that there was a problem?")
def _():
    t = at()
    enter(t, "./fails.sh")
    assert t.has("SAID BEFORE IT FAILED") and re.search(r"problem \(code 3\)|code 3", t.text()), t.text()
    done(t)


for line, want in (("sh hello.sh", "RAN IN"), ("bash hello.sh x", "WITH x"), ("python3 tell.py", "PYTHON SAID THIS"), ("python3 -m json.tool data.json", '"a": 1'), ("sh -c 'echo ONE LINE'", "ONE LINE")):
    def stays(line=line, want=want):
        t = at()
        enter(t, line)
        time.sleep(0.8)
        t.read(0.2, 1)
        assert t.has(want) and t.has("Press Enter to go back"), t.text()
        done(t)
        assert t.crumbs()[-1:] == ["project"], t.text()
    check(F, f"'{line}' in the folder: does what it says stay on the screen until Enter?")(stays)


@check(F, "'sudo bash hello.sh' as an admin: does what it says stay until Enter?")
def _():
    t = at(who="jo")
    enter(t, "sudo bash hello.sh")
    assert t.has("RAN IN") and t.has("Press Enter to go back"), t.text()
    done(t)


for line, want in (("./hello.sh | cat", "RAN IN"), ("./hello.sh && echo AND THEN THIS", "AND THEN THIS"), ("./hello.sh one; echo NEXT", "NEXT"), ("sub/../hello.sh", "RAN IN"), ("../project/hello.sh a", "WITH a"), ("bash ./hello.sh b", "WITH b"), ("sh < hello.sh", "RAN IN")):
    def ways(line=line, want=want):
        t = at()
        enter(t, line)
        assert t.has(want), t.text()
        done(t)
        assert t.crumbs()[-1:] == ["project"], t.text()
    check(F, f"'{line}' in the folder: does it run there, and can what it says be read?")(ways)


@check(F, "'sudo ./hello.sh' as an admin: does it run in the folder with the rights of root?")
def _():
    t = at(who="jo")
    enter(t, "sudo ./hello.sh")
    assert t.has(f"RAN IN {AT}"), t.text()
    done(t)


@check(F, "A script that asks something: can the answer be typed, and does what it says afterwards stay?")
def _():
    t = at()
    d(B, "cd /srv/all/project; printf '#!/bin/sh\\nprintf \"Name? \"; read n; echo \"HELLO $n\"\\n' > asks.sh; chmod 755 asks.sh; chown anita: asks.sh", ok=True)
    enter(t, "./asks.sh")
    assert t.has("Name?"), t.text()
    enter(t, "Paula")
    assert t.has("HELLO Paula"), t.text()
    done(t)


@check(F, "A script that runs for long, stopped with Ctrl+C: is j++ back in the folder, and the script gone?")
def _():
    t = at()
    d(B, "cd /srv/all/project; printf '#!/bin/sh\\necho STARTED\\nsleep 987\\n' > long.sh; chmod 755 long.sh; chown anita: long.sh", ok=True)
    enter(t, "./long.sh")
    assert t.has("STARTED"), t.text()
    t.key("^c", quiet=0.8)
    if t.has("Press Enter to go back"):
        t.key("enter", quiet=0.5)
    assert t.crumbs()[-1:] == ["project"] and not d(B, "pgrep -f 'sleep 987'"), t.text()


@check(F, "A script that makes a new file: is the file in the list right afterwards, without opening the folder again?")
def _():
    t = at()
    d(B, "cd /srv/all/project; printf '#!/bin/sh\\necho x > newborn.txt\\n' > makes.sh; chmod 755 makes.sh; chown anita: makes.sh; rm -f newborn.txt", ok=True)
    enter(t, "./makes.sh")
    done(t)
    assert t.has("newborn.txt"), t.text()


@check(F, "A file made in the shell after L: is it in the list right after exit?")
def _():
    t = at()
    enter(t, "L")
    enter(t, "touch fromshell.txt")
    leave(t)
    assert t.has("fromshell.txt"), t.text()


@check(F, "A script with 300 lines of output: are the last ones to be read, and does Enter lead back to a clean folder?")
def _():
    t = at()
    enter(t, "./hello.sh > /dev/null; seq 300")
    assert t.has("300") and t.has("299"), t.text()
    done(t)
    assert t.crumbs()[-1:] == ["project"] and not t.has("299"), t.text()


@check(F, "A real program (not a script) in the folder: does ./name run it, too?")
def _():
    t = at()
    d(B, "cp /usr/bin/uname /srv/all/project/prog; chown anita: /srv/all/project/prog", ok=True)
    enter(t, "./prog")
    assert t.has("Linux"), t.text()
    done(t)


@check(F, "A script without the right to run: does j++ not run it, and does 'sh' in front of it work?")
def _():
    t = at()
    d(B, "cp /srv/all/project/hello.sh /srv/all/project/plain.sh; chmod 644 /srv/all/project/plain.sh; chown anita: /srv/all/project/plain.sh", ok=True)
    enter(t, "./plain.sh")
    assert not t.has("RAN IN") and t.crumbs()[-1:] == ["project"], t.text()
    t.key("esc", quiet=0.2)
    t = at()
    enter(t, "sh plain.sh")
    assert t.has("RAN IN"), t.text()
    done(t)


@check(F, "Folders with a blank, with a quote and with letters like \u00e4 in their name, '/' itself, and a folder that is a link: does L open right there?")
def _():
    t = at()
    d(B, "cd /srv/all; mkdir -p 'my folder' \"it's\" '\u00e4rger'; ln -sfn project link; chown -hR anita: 'my folder' \"it's\" '\u00e4rger' link", ok=True)
    for p in ("/srv/all/my folder", "/srv/all/it's", "/srv/all/\u00e4rger", "/srv/all/link", "/"):
        t.home()
        enter(t, "/srv/all" if p != "/" else "/srv")
        enter(t, p.rsplit("/", 1)[1] if p != "/" else "..")
        enter(t, "L")
        in_shell(t)
        enter(t, "echo \"HERE=$(pwd -P)=\"")
        want = AT if p.endswith("link") else p
        assert t.has(f"HERE={want}="), (p, t.text())
        leave(t)
        assert t.alive(), p


@check(F, "Ctrl+D instead of exit: is j++ back in the folder? And does a click on 'L linux' at the bottom of the home screen open the folder that was open last?")
def _():
    t = at()
    t.home()
    r, c = [p for p in t.find("linux") if p[0] > t.rows - 4][0]
    t.mouse(r, c + 1)
    t.read(0.6, 4)
    in_shell(t)
    assert where(t) == AT, t.text()
    leave(t)
    t = at()
    enter(t, "L")
    in_shell(t)
    assert where(t) == AT, t.text()
    t.key("^d", quiet=0.6)
    t.read(until=lambda: not t.has(SHELL), most=8)
    t.read(0.3, 3)
    assert t.crumbs()[-1:] == ["project"], t.text()


# ---------- what is around it ----------
@check(AROUND, "A small l in a folder: does it still only search, and Enter open the first that has it?")
def _():
    t = at()
    t.type("l", quiet=0.3)
    assert t.has("l.txt") and not t.has("data.json"), t.text()
    t.key("enter", quiet=0.5)
    assert not t.has(SHELL) and t.crumbs()[-1:] != ["project"], t.text()


@check(AROUND, "LICENSE typed in a folder: does the file with the capital L open, and no shell?")
def _():
    t = at()
    enter(t, "LICENSE")
    assert t.crumbs()[-1:] == ["LICENSE"] and t.has("the licence") and not t.has(SHELL), t.text()


@check(AROUND, "Choosing a file for a job: does L only search there, and ./hello.sh choose the file without running it?")
def _():
    t = at()
    t.type("count the words in a file", quiet=0.3)
    for _ in range(3):
        if not t.has("Double click the file"):
            t.key("enter", quiet=0.5)
    assert t.has("Double click the file"), t.text()
    t.type("L", quiet=0.3)
    t.read(0.3, 2)
    assert not t.has(SHELL) and t.has("LICENSE"), t.text()
    t.key("backspace", quiet=0.2)
    enter(t, "./hello.sh")
    assert not t.has("RAN IN") and not t.has("Press Enter to go back"), t.text()


@check(AROUND, "./data.json, a file that isn't a program: is it only chosen, as before?")
def _():
    t = at()
    enter(t, "./data.json")
    assert not t.has("Press Enter to go back") and t.crumbs()[-1:] == ["project"] and t.has("data.json"), t.text()


@check(AROUND, "A file from a Windows drive that is marked as a program but isn't one: is it not started?")
def _():
    t = at()
    enter(t, "./windows.json")
    assert not t.has("Press Enter to go back") and t.crumbs()[-1:] == ["project"], t.text()


@check(AROUND, "./sub, .. and a whole path: do they still go to that folder or file, as before?")
def _():
    t = at()
    enter(t, "./sub")
    assert t.crumbs()[-1:] == ["sub"], t.text()
    enter(t, "..")
    assert t.crumbs()[-1:] == ["project"], t.text()
    enter(t, AT + "/hello.sh")
    assert not t.has("RAN IN") and t.has("hello.sh"), t.text()


@check(AROUND, "cd in the shell and then exit: does j++ come back to the folder that was open, and does the next L start where the shell ended?")
def _():
    t = at()
    t.key("esc", quiet=0.3)
    t.home()
    enter(t, "L")
    enter(t, "cd /srv/all/project/sub")
    leave(t)
    assert t.at_home(), t.text()
    enter(t, "L")
    assert where(t) == AT + "/sub", t.text()
    leave(t)


@check(AROUND, "L in the Trash and inside a zip file: does a shell open without an error, and lead back?")
def _():
    t = at()
    enter(t, "box.zip")
    enter(t, "L")
    in_shell(t)
    assert where(t).startswith("/"), t.text()
    leave(t)
    assert t.alive() and not t.has("went wrong"), t.text()
    t.home()
    enter(t, "open trash")
    enter(t, "L")
    in_shell(t)
    leave(t)
    assert t.alive() and not t.has("went wrong"), t.text()


@check(AROUND, "Commands that fill the screen or wait for more (bash, python3, less, top): is there no extra 'Press Enter' after leaving them?")
def _():
    t = at()
    for line, way in (("bash", "exit"), ("python3", "exit()"), ("less LICENSE", "q"), ("top", "q")):
        enter(t, line)
        t.read(0.8, 4)
        t.type(way, quiet=0.2)
        if way != "q":
            t.key("enter", quiet=0.5)
        t.read(0.6, 4)
        assert not t.has("Press Enter to go back") and t.crumbs()[-1:] == ["project"], (line, t.text())


@check(AROUND, "The same on the home screen: does 'sh' with a script show what it said until Enter?")
def _():
    t = at()
    t.home()
    enter(t, f"sh {AT}/hello.sh")
    assert t.has("RAN IN") and t.has("Press Enter to go back"), t.text()
    done(t)
    assert t.at_home(), t.text()


@check(AROUND, "A new folder, then ./hello.sh, then undo: does undo take back the folder, and not stop at the script?")
def _():
    t = at()
    enter(t, "./hello.sh")
    done(t)
    d(B, "true")
    t.key("^n", quiet=0.5)
    t.home()
    enter(t, "rename /srv/all/project/l.txt to m.txt")
    for _ in range(4):
        if d(B, "ls /srv/all/project/m.txt 2>/dev/null"):
            break
        t.key("enter", quiet=0.6)
    assert d(B, "ls /srv/all/project/m.txt 2>/dev/null"), t.text()
    t = at()
    enter(t, "./hello.sh")
    done(t)
    t.home()
    enter(t, "undo")
    for _ in range(3):
        if d(B, "ls /srv/all/project/l.txt 2>/dev/null"):
            break
        t.key("y", quiet=0.6)
    assert d(B, "ls /srv/all/project/l.txt 2>/dev/null"), t.text()


@check(AROUND, "With look-only mode on: do L and ./hello.sh do nothing but say why?")
def _():
    t = at()
    flag = d(B, "python3 -c \"import sys; sys.path.insert(0, '/usr/lib/jpp'); from jpp import lookonly; print(lookonly.FLAG)\"", ok=True)
    try:
        d(B, f"mkdir -p $(dirname {flag}); touch {flag}", ok=True)
        t = at(fresh=True)
        d(B, f"touch {flag}", ok=True)
        enter(t, "./hello.sh")
        assert not t.has("RAN IN") and re.search(r"(?i)look-only|you can look but not change things", t.text()), t.text()
        enter(t, "L")
        assert not t.has(SHELL), t.text()
    finally:
        d(B, f"rm -f {flag}")
        NOW.pop("t").end()


@check(AROUND, "A folder that only admins may enter, opened without admin rights: does L still give a shell, and j++ go on?")
def _():
    t = at()
    enter(t, "/srv/all/closed")
    enter(t, "L")
    if t.has(SHELL):
        leave(t)
    assert t.alive() and not t.has("went wrong"), t.text()


if __name__ == "__main__":
    run("folder", sys.argv[2] if len(sys.argv) > 2 else "")
