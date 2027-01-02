"""The Linux commands of what was done in j++: they stand above the Linux shell, and the Up arrow brings them. Server h1 (and h2)."""
from qa import *
import shlex
B = sys.argv[1] if len(sys.argv) > 1 else "h1"
C, SAFE, AROUND = "Commands of what was done", "Commands of what was done: secrets", "Commands of what was done: what is around it"
SHELL = "Linux shell. Type exit"
SECRET = "Zebra-Kettle-77"


def j(who="root", fresh=True, **more):
    t = NOW.get("t")
    if fresh or t is None or not t.alive() or NOW.get("who") != who:
        if t:
            t.end()
        d(B, "true > ~/.bash_history", who=who)
        t, NOW["who"] = J(B, who=who, **more), who
        NOW["t"] = t
    t.home()
    return t


def enter(t, line, quiet=0.5, most=8):
    t.type(line, quiet=0.2)
    t.key("enter", quiet=quiet, most=most)


def go(t, sentence, *more):
    """A sentence on the home screen, the best job, and the keys after it."""
    t.home()
    enter(t, sentence)
    t.read(until=lambda: not t.at_home(), most=4)           # a busy server needs a moment for the list
    t.read(0.3, 2)
    if t.has("The best one is on top") or t.has("This one fits"):
        t.key("enter", quiet=0.6)
    for k in more:
        t.key(k, quiet=0.6) if k in ("enter", "esc", "y", "tab", "down") else enter(t, k)


def shell(t, home=True):
    """Opens the shell. What stands above its first line."""
    if home:
        t.home()
    t.type("L")
    t.key("enter", quiet=0.8)
    t.read(until=lambda: t.has(SHELL), most=8)
    assert t.has(SHELL), t.text()
    text = t.text()
    return text[:text.index(SHELL)]


def out(t):
    t.key("^c", quiet=0.2)
    enter(t, "exit")
    t.read(until=lambda: t.at_home(), most=8)


def remembered(t):
    """The list that the Up arrow goes through, one command in each line. The shell is open."""
    enter(t, "history > /tmp/hist.txt; chmod 666 /tmp/hist.txt")
    return [re.sub(r"^\s*\d+\*?\s+", "", ln) for ln in d(B, "cat /tmp/hist.txt").splitlines()]


@check(C, "A folder opened with the mouse, then L: does 'cd' to that folder stand there, and is the shell in it?")
def _():
    t = j()
    enter(t, "/etc")
    r, c = [p for p in t.find("apt") if p[0] > 4][0]
    t.mouse(r, c + 1, count=2)
    t.read(0.5, 4)
    assert t.crumbs()[-1:] == ["apt"], t.text()
    above = shell(t, home=False)
    assert re.search(r"\$ cd /etc/apt\b", above), t.text()
    enter(t, "echo HERE=$(pwd)")
    assert t.has("HERE=/etc/apt"), t.text()
    out(t)


@check(C, "Something only looked at (open ports): does the command that shows it stand above the shell?")
def _():
    t = j()
    go(t, "open ports")
    above = shell(t)
    assert re.search(r"\$ (sudo )?ss -\w+", above), t.text()
    out(t)


@check(C, "A service restarted: is it there once, with exactly the command that ran?")
def _():
    t = j()
    go(t, "restart nginx")
    t.read(until=lambda: re.search(r"(?i)restarted nginx", t.text()) is not None, most=15)
    above = shell(t)
    assert len(re.findall(r"systemctl restart nginx", above)) == 1, t.text()
    out(t)


@check(C, "In the shell, the Up arrow: does it bring the last command of j++, ready to run again or change?")
def _():
    t = j()
    go(t, "restart nginx")
    t.read(until=lambda: re.search(r"(?i)restarted nginx", t.text()) is not None, most=15)
    shell(t)
    t.key("up", quiet=0.4)
    assert re.search(r"(?m)^\(L\).*systemctl restart nginx$", t.text()), t.text()
    out(t)


@check(C, "Every action of a short tour (folder, file, service, ports, people, disks): is there a line for each, in the order in which they were done?")
def _():
    t = j()
    t.home()
    enter(t, "/etc/hosts")
    for what in ("open ports", "who is logged in", "disk space"):
        go(t, what)
    go(t, "restart nginx")
    t.read(until=lambda: re.search(r"(?i)restarted nginx", t.text()) is not None, most=15)
    shell(t)
    got = "\n".join(remembered(t))
    at = [re.search(p, got) for p in (r"/etc/hosts", r"\bss -", r"\bwho\b|loginctl", r"\bdf\b|findmnt|lsblk", r"systemctl restart nginx")]
    assert all(at), (at, got)
    assert [m.start() for m in at] == sorted(m.start() for m in at), got
    out(t)


@check(C, "Is every command in the list a real one: can bash read it, and does its program exist here?")
def _():
    t = j()
    for what in ("open ports", "who is logged in", "disk space", "all services", "recent errors", "people", "firewall rules", "updates", "memory"):
        go(t, what)
    shell(t)
    got = [ln for ln in remembered(t) if not ln.startswith(("#", "history", "exit"))]
    assert len(got) > 5, got
    for ln in got:
        assert not d(B, "bash -n", data=ln + "\n"), ln
        first = next(w for w in shlex.split(ln.replace("&&", " ").split("|")[0]) if w != "sudo" and "=" not in w)
        assert d(B, f"type {shlex.quote(first)} >/dev/null 2>&1 && echo yes") == "yes", (first, ln)
    return f"{len(got)} commands"


@check(C, "Who is connected to a database: does the question that j++ asked the database stand there, as a command that works in the shell?")
def _():
    t = j()
    go(t, "who is connected to the database")
    for _ in range(3):
        if t.has("Which database server"):
            t.key("enter", quiet=0.8)
    assert t.has("Connected to the database now"), t.text()
    shell(t)
    got = [ln for ln in remembered(t) if re.match(r"(sudo )?(mariadb|-u postgres psql)|sudo -u postgres psql", ln)]
    assert got, t.text()
    for ln in got:
        enter(t, "clear; " + ln.replace("psql ", "psql -P pager=off ") + " > /dev/null; echo CODE=$?", quiet=0.8)
        assert t.has("CODE=0"), (ln, t.text())
    out(t)


@check(C, "A text file changed and saved in j++: does a command to edit that file stand there?")
def _():
    t = j()
    d(B, "echo one > /root/note.txt")
    enter(t, "/root/note.txt")
    t.type("two ")
    t.key("^s", quiet=0.6)
    if t.has("Go ahead"):
        t.key("enter", quiet=0.6)
    assert "two" in d(B, "cat /root/note.txt"), t.text()
    above = shell(t)
    assert re.search(r"\$ (sudo )?nano /root/note.txt", above), t.text()
    out(t)


@check(C, "Live view open for 10 seconds: is it there once, and not once for every refresh?")
def _():
    t = j()
    go(t, "live view")
    t.read(10, 10.5)
    shell(t)
    got = remembered(t)
    assert sum(bool(re.match(r"(sudo )?top\b", ln)) for ln in got) == 1, got
    assert len(got) < 5, got
    out(t)


@check(C, "The details of a program, opened in the Live view: does the command that shows them stand there after the one of the Live view?")
def _():
    t = j()
    go(t, "live view")
    t.read(1.5, 3)
    t.key("down", quiet=0.4)
    t.key("enter", quiet=0.8)
    assert t.crumbs()[-1].startswith("The program"), t.text()
    shell(t)
    got = remembered(t)
    at = [n for n, ln in enumerate(got) if re.fullmatch(r"ps -fp \d+", ln)]
    assert len(at) == 1 and got.index("top") < at[0], got
    out(t)


@check(C, "The log that comes in right now, open for 8 seconds: is it there once?")
def _():
    t = j()
    go(t, "live logs")
    t.read(8, 8.5)
    shell(t)
    got = remembered(t)
    assert sum("journalctl" in ln and "-f" in ln for ln in got) == 1, got
    out(t)


@check(C, "The home screen only stands there for 15 seconds: does what it measures by itself stay out of the list?")
def _():
    t = j()
    t.read(15, 15.5)
    above = shell(t)
    assert "$ " not in above, t.text()
    got = remembered(t)
    assert len(got) <= 1, got
    out(t)


@check(C, "A form left with Esc, and a question answered with no: does nothing stand there for it?")
def _():
    t = j()
    go(t, "add a person", "esc", "esc")
    go(t, "restart the server", "esc", "esc")
    above = shell(t)
    assert not re.search(r"useradd|adduser|reboot|shutdown", above), t.text()
    got = "\n".join(remembered(t))
    assert not re.search(r"useradd|adduser|reboot|shutdown", got), got
    out(t)


FILES = [("a copy", "copy /srv/w/a.txt to /srv/w/b.txt", r"\bcp\b.*/srv/w/a\.txt", "ls /srv/w/b.txt"), ("a move", "move /srv/w/a.txt to /srv/w/sub", r"\bmv\b.*/srv/w/a\.txt", "ls /srv/w/sub/a.txt"),
         ("a new name", "rename /srv/w/a.txt to c.txt", r"\bmv\b.*c\.txt", "ls /srv/w/c.txt"), ("something deleted", "delete /srv/w/a.txt", r"\b(mv|rm|gio)\b.*/srv/w/a\.txt", "test -e /srv/w/a.txt || echo gone"),
         ("a new folder", "create folder /srv/w/neu", r"\bmkdir\b.*/srv/w/neu", "ls -d /srv/w/neu"), ("other rights", "make /srv/w/a.txt private", r"\bchmod\b.*a\.txt", "stat -c %a /srv/w/a.txt | grep 600")]
for name, sentence, want, look in FILES:
    def file_job(sentence=sentence, want=want, look=look):
        d(B, "rm -rf /srv/w; mkdir -p /srv/w/sub; echo a > /srv/w/a.txt")
        t = j()
        go(t, sentence)
        for _ in range(6):
            if d(B, look + " 2>/dev/null"):
                break
            t.key("y" if t.has("(y/n)") else "enter", quiet=0.7)
        assert d(B, look + " 2>/dev/null"), t.text()
        shell(t)
        got = remembered(t)
        assert sum(bool(re.search(want, ln)) for ln in got) == 1, got
        out(t)
    check(C, f"Files, {name} ('{sentence}'): does the matching Linux command stand there once?")(file_job)


@check(C, "Copy and paste with Ctrl+C and Ctrl+V in a folder: does 'cp' stand there?")
def _():
    d(B, "rm -rf /srv/w; mkdir -p /srv/w/sub; echo a > /srv/w/a.txt")
    t = j()
    enter(t, "/srv/w/a.txt") if False else enter(t, "/srv/w")
    t.click("a.txt")
    t.key("^c", quiet=0.3)
    enter(t, "/srv/w/sub")
    t.key("^v", quiet=0.8)
    for _ in range(3):
        if d(B, "ls /srv/w/sub/a.txt 2>/dev/null"):
            break
        t.key("enter", quiet=0.7)
    assert d(B, "ls /srv/w/sub/a.txt 2>/dev/null"), t.text()
    shell(t)
    got = remembered(t)
    assert any(re.search(r"\bcp\b.*a\.txt", ln) for ln in got), got
    out(t)


@check(C, "A text file only read: does a command that shows it stand there?")
def _():
    t = j()
    enter(t, "/etc/hosts")
    assert t.crumbs()[-1:] == ["hosts"], t.text()
    above = shell(t)
    assert re.search(r"\$ less /etc/hosts", above), t.text()
    out(t)


@check(C, "Undo in j++: does the command that took it back stand there, too?")
def _():
    d(B, "rm -rf /srv/w; mkdir -p /srv/w; echo a > /srv/w/a.txt")
    t = j()
    go(t, "rename /srv/w/a.txt to c.txt")
    for _ in range(4):
        if d(B, "ls /srv/w/c.txt 2>/dev/null"):
            break
        t.key("enter", quiet=0.6)
    t.home()
    enter(t, "undo")
    for _ in range(3):
        if d(B, "ls /srv/w/a.txt 2>/dev/null"):
            break
        t.key("y", quiet=0.6)
    assert d(B, "ls /srv/w/a.txt 2>/dev/null"), t.text()
    shell(t)
    got = [ln for ln in remembered(t) if "/srv/w/" in ln and "mv" in ln]
    assert len(got) == 2 and got[1].rstrip().endswith("a.txt"), got
    out(t)


@check(C, "A Linux command typed in j++ (df -h / | tail -1): does it stand there word for word?")
def _():
    t = j()
    enter(t, "df -h / | tail -1")
    t.key("enter", quiet=0.5)
    shell(t)
    assert "df -h / | tail -1" in remembered(t)
    out(t)


@check(C, "A job that fails (a service that can't start): does its command stand there just the same?")
def _():
    d(B, "printf '[Service]\\nExecStart=/bin/false\\nType=oneshot\\n' > /etc/systemd/system/broken.service; systemctl daemon-reload", ok=True)
    t = j()
    go(t, "start broken")
    t.read(1.5, 10)
    shell(t)
    got = remembered(t)
    assert sum("systemctl start broken" in ln for ln in got) == 1, got
    out(t)


@check(C, "Something from a right-click menu (a service, Restart): does its command stand there?")
def _():
    t = j()
    go(t, "all services")
    t.read(1, 6)
    t.type("nginx", quiet=0.5)
    r, c = [p for p in t.find("nginx") if p[0] > 4][0]
    t.mouse(r, c + 1, button=2)
    t.read(0.5, 3)
    t.click("Restart", count=2)
    t.read(until=lambda: re.search(r"(?i)restarted nginx", t.text()) is not None, most=15)
    shell(t)
    got = remembered(t)
    assert sum("systemctl restart nginx" in ln for ln in got) == 1, got
    out(t)


@check(C, "As a person who needs sudo: do the commands have sudo in front where it is needed, so they work in the shell?")
def _():
    t = j(who="jo")
    go(t, "restart nginx")
    t.read(until=lambda: re.search(r"(?i)restarted nginx", t.text()) is not None, most=15)
    shell(t)
    assert "sudo systemctl restart nginx" in remembered(t), t.text()
    out(t)


@check(C, "The same thing opened three times in a row: does it stand there once?")
def _():
    t = j()
    for _ in range(3):
        go(t, "open ports")
    shell(t)
    got = remembered(t)
    assert sum(bool(re.search(r"\bss -", ln)) for ln in got) == 1, got
    out(t)


@check(C, "Folders walked through (four, one into the other): are all four there in order, and the shell in the last? And after Esc back to Home, is the shell in the folder that the last 'cd' names?")
def _():
    t = j()
    for p in ("/usr", "/usr/share", "/usr/share/doc", "/usr/share/doc/bash"):
        enter(t, p)
    shell(t, home=False)
    got = [ln for ln in remembered(t) if ln.startswith("cd ")]
    assert got == ["cd /usr", "cd /usr/share", "cd /usr/share/doc", "cd /usr/share/doc/bash"], got
    enter(t, "echo HERE=$(pwd)")
    assert t.has("HERE=/usr/share/doc/bash"), t.text()
    t.key("^c", quiet=0.2)
    enter(t, "exit")
    t.read(until=lambda: not t.has(SHELL), most=8)
    shell(t)                                                # Esc goes back through the folders, and the last one on the screen counts
    got = [ln for ln in remembered(t) if ln.startswith("cd ")]
    enter(t, "clear; echo HERE=$(pwd)")
    assert t.has("HERE=" + got[-1][3:]), (got, t.text())
    out(t)


@check(C, "Settings and pages without a Linux command (help, actions, Favorites): do they bring no made-up command?")
def _():
    t = j()
    enter(t, "?")
    t.home()
    t.click("actions")
    t.read(0.3, 2)
    t.home()
    enter(t, "pin the firewall")
    shell(t)
    got = [ln for ln in remembered(t) if not ln.startswith("history")]
    assert not got, got
    out(t)


@check(C, "L opened by a click at the bottom and in the middle of another box: is the list the same as from Home?")
def _():
    t = j()
    go(t, "open ports")
    enter(t, "L", quiet=0.8)
    assert t.has(SHELL), t.text()
    assert any(re.search(r"\bss -", ln) for ln in remembered(t)), t.text()
    out_ = t.key("^d", quiet=0.6)
    t.read(0.5, 4)
    assert t.alive() and not t.has(SHELL), t.text()


# ---------- secrets ----------
TYPED = ["mysql -p{s} -e 'select 1'", "curl -s -u anita:{s} http://127.0.0.1/", "echo {s} | sudo -S true", "redis-cli -a {s} ping", "echo 'nobody-here:{s}' | sudo chpasswd", "PGPASSWORD={s} true", "env API_TOKEN={s} true", "echo nothing --password {s}",
         "curl -s -H 'Authorization: Bearer {s}' http://127.0.0.1/", "curl -s 'http://127.0.0.1/?token={s}'", "curl -s http://anita:{s}@127.0.0.1/", "smbclient //127.0.0.1/x -U anita%{s} -c ls", "openssl enc -pass pass:{s} -aes256 -in /dev/null -out /dev/null",
         "docker login -u anita -p {s} 127.0.0.1:1", "htpasswd -nb anita {s}", "sshpass -p {s} true", "true passwd={s}", "cat <<< {s} | sudo -S true", "useradd -p {s} nobody"]


@check(SAFE, "Nineteen ways to type a password in a Linux command: does the password never stand above the shell or in its list?")
def _():
    t = j()
    for line in TYPED:
        t.home()
        enter(t, line.format(s=SECRET), quiet=0.4)
        t.read(until=lambda: t.has("Press Enter to go back") or t.at_home(), most=10)
        if t.has("Press Enter to go back"):
            t.key("enter", quiet=0.3)
    above = shell(t)
    got = "\n".join(remembered(t))
    assert SECRET not in got, [ln for ln in got.splitlines() if SECRET in ln]
    assert SECRET not in above[above.index("What j++ ran"):], above
    assert got.count("[removed]") >= 12, got
    out(t)


@check(SAFE, "A person added with a password in the form: is the password nowhere afterwards (screen, list, files of j++, .bash_history, the temporary folders)?")
def _():
    word = "Otter-Ladder-58"                                # not the one of the commands typed before: History keeps those as they were typed
    d(B, "userdel -r paula 2>/dev/null; true")
    t = j()
    go(t, "add a person")
    for _ in range(14):
        if d(B, "id paula 2>/dev/null"):
            break
        if t.has("Go ahead"):
            t.key("enter", quiet=1.2)
        elif re.search(r"(?i)password", t.lines()[t.screen.cursor.y] + "".join(t.lines()[max(0, t.screen.cursor.y - 2):t.screen.cursor.y])):
            enter(t, word)
        elif t.has("paula"):
            t.key("enter", quiet=0.6)
        else:
            enter(t, "paula")
    assert d(B, "id paula 2>/dev/null"), t.text()
    above = shell(t)
    got = "\n".join(remembered(t))
    assert "paula" in got and word not in got and word not in above, (above, got)
    out(t)
    assert not d(B, f"grep -rl {word} /root/.cache /root/.local /root/.bash_history /tmp /var/tmp 2>/dev/null"), "in a file"


@check(SAFE, "A command with a hidden password brought back with the Up arrow: is it only a note (#), so that Enter runs nothing wrong?")
def _():
    t = j()
    t.home()
    enter(t, f"PGPASSWORD={SECRET} true")
    t.key("enter", quiet=0.5)
    shell(t)
    got = [ln for ln in remembered(t) if "[removed]" in ln]
    assert got and all(ln.startswith("#") for ln in got), got
    out(t)


@check(SAFE, "May only the person themself read the list while the shell is open, and is no file of it left afterwards?")
def _():
    t = j()
    go(t, "open ports")
    shell(t)
    bad = d(B, "grep -rl 'ss -' /root/.cache/jpp 2>/dev/null")              # bash has read it, and it is gone already
    assert not bad, bad
    out(t)
    left = d(B, "grep -rl 'ss -' /root/.cache/jpp 2>/dev/null")
    assert not left, left


# ---------- what is around it ----------
@check(AROUND, "Does ~/.bash_history get only what was typed in the shell, and not the commands of j++?")
def _():
    d(B, "true > /root/.bash_history")
    t = j()
    go(t, "restart nginx")
    shell(t)
    enter(t, "echo typed-by-hand")
    out(t)
    got = d(B, "cat /root/.bash_history")
    assert "typed-by-hand" in got and "systemctl restart nginx" not in got, got


@check(AROUND, "A second L: are the commands from before still there once, with the new ones after them?")
def _():
    t = j()
    go(t, "restart nginx")
    shell(t)
    out(t)
    go(t, "open ports")
    shell(t)
    got = remembered(t)
    assert sum("systemctl restart nginx" in ln for ln in got) == 1 and any(re.search(r"\bss -", ln) for ln in got), got
    out(t)


@check(AROUND, "History in j++: does it still show only what was changed, without everything that was looked at?")
def _():
    t = j()
    go(t, "open ports")
    enter(t, "/etc")
    n = int(d(B, "wc -l < /root/.local/share/jpp/history.jsonl") or 0)
    go(t, "disk space")
    enter(t, "/var")
    assert int(d(B, "wc -l < /root/.local/share/jpp/history.jsonl") or 0) == n


@check(AROUND, "undo after only looking at things: does it still take back the last change?")
def _():
    d(B, "rm -rf /srv/u; mkdir -p /srv/u; touch /srv/u/a.txt")
    t = j()
    t.home()
    enter(t, "rename /srv/u/a.txt to b.txt")
    for _ in range(4):
        if d(B, "ls /srv/u/b.txt 2>/dev/null"):
            break
        t.key("enter", quiet=0.6)
    assert d(B, "ls /srv/u/b.txt 2>/dev/null"), t.text()
    go(t, "open ports")
    t.home()
    enter(t, "undo")
    for _ in range(3):
        if d(B, "ls /srv/u/a.txt 2>/dev/null"):
            break
        t.key("y", quiet=0.6)
    assert d(B, "ls /srv/u/a.txt 2>/dev/null"), t.text()
    shell(t)
    assert any("b.txt" in ln for ln in remembered(t))
    out(t)


@check(AROUND, "The log of the server (journalctl -t jpp-audit): does looking at something still write nothing there?")
def _():
    t = j()
    n = d(B, "journalctl -t jpp-audit --no-pager -q | wc -l")
    go(t, "open ports")
    t.home()
    enter(t, "/etc")
    assert d(B, "journalctl -t jpp-audit --no-pager -q | wc -l") == n


@check(AROUND, "File names with quotes, line breaks, colours and '$(...)' in them: is nothing of them run, and the screen stays clean?")
def _():
    d(B, r"""rm -rf /srv/odd; mkdir -p /srv/odd; cd /srv/odd; mkdir "it's" '$(touch pwned)' $'two\nlines' $'\e[31mred' '; touch pwned'""", ok=True)
    t = j()
    for n in range(1, 6):
        t.home()
        enter(t, "/srv/odd")
        t.key(*["right"] * n, quiet=0.1)
        t.key("enter", quiet=0.5)
    above = shell(t)
    got = remembered(t)
    enter(t, "true")
    assert not d(B, "find /srv /root /tmp -name pwned"), got
    assert "\x1b" not in above + "".join(got), got
    for ln in got:
        assert not d(B, "bash -n", data=ln + "\n"), ln
    out(t)


@check(AROUND, "The own settings of bash (aliases, HISTSIZE, HISTCONTROL, PROMPT_COMMAND): do they still count in the shell?")
def _():
    d(B, "cp /root/.bashrc /root/.bashrc.was; printf 'alias hallo=\"echo ALIAS-WORKS\"\\nHISTSIZE=77\\nHISTCONTROL=ignoreboth\\nPROMPT_COMMAND=\"PC=works\"\\n' >> /root/.bashrc")
    try:
        t = j()
        go(t, "open ports")
        shell(t)
        enter(t, "hallo; echo $HISTSIZE $HISTCONTROL $PC")
        assert t.has("ALIAS-WORKS") and t.has("77 ignoreboth works"), t.text()
        enter(t, "j++")
        t.read(until=lambda: t.at_home(), most=8)
        assert t.at_home(), t.text()
    finally:
        d(B, "mv /root/.bashrc.was /root/.bashrc")


@check(AROUND, "Two people with j++ open at the same time: does each see only their own commands?")
def _():
    a, b = J(B, who="anita"), J(B, who="jo")
    try:
        enter(a, "/srv")
        enter(b, "/usr")
        ta = shell(a)
        tb = shell(b)
        assert "cd /srv" in ta and "cd /usr" not in ta and "cd /usr" in tb and "cd /srv" not in tb, (ta, tb)
    finally:
        a.end()
        b.end()


@check(AROUND, "Something opened from Favorites, from the search and by a double click on the home screen: is it in the list just the same?")
def _():
    t = j()
    t.home()
    r, c = [p for p in t.find("PORTS") if p[0] > 20][0]
    t.mouse(r, c + 1, count=2)
    t.read(0.6, 4)
    enter(t, "open ports")
    if t.has("The best one is on top"):
        t.key("enter", quiet=0.6)
    shell(t)
    assert any(re.search(r"\bss -", ln) for ln in remembered(t)), t.text()
    out(t)


@check(AROUND, "SQL typed inside an opened database: does it stay out of the list as a Linux command?")
def _():
    d(B, "systemctl start mariadb; mariadb -e 'create database if not exists shop; create table if not exists shop.orders (id int)'", ok=True)
    t = j()
    go(t, "open database shop")
    t.read(1, 5)
    enter(t, "select * from orders", quiet=1)
    shell(t)
    got = [ln for ln in remembered(t) if re.search(r"(?i)^(sudo )?(mariadb: )?select\b", ln)]
    assert not got, got
    out(t)


@check(AROUND, "With 150 folders opened one after the other: does L still open in under a second, and are all of them in the list?")
def _():
    t = j()
    many = d(B, "ls -d /usr/share/*/ /usr/lib/*/ | sed 's:/$::' | head -150").splitlines()
    for p in many:
        t.raw(p + "\r")
        t.read(0.03, 1)
    t.read(0.5, 4)
    t.type("L")
    began = time.monotonic()
    t.key("enter", quiet=0.05, most=0.1)
    t.read(until=lambda: re.search(r"(?m)^\(L\)", t.text()) is not None, most=10)
    took = time.monotonic() - began
    got = remembered(t)
    assert took < 1 and sum(f"cd {p}" in got for p in many) >= len(many) - 2, (took, len(many), len(got))
    out(t)
    return f"{took:.2f} s, {len(many)} folders"


@check(AROUND, "Does a folder still open as quickly as before (30 folders one after the other, each in under 0.3 seconds)?")
def _():
    t = j()
    took = []
    for n in range(15):
        for p in ("/etc", "/usr"):
            t.type(p, quiet=0.05)
            began = time.monotonic()
            t.key("enter", quiet=0.02, most=0.05)
            t.read(until=lambda: t.crumbs()[-1:] == [p[1:]], most=5)
            took.append(time.monotonic() - began)
    took.sort()
    assert took[15] < 0.3, took
    return f"middle {took[15]:.2f} s, slowest {took[-1]:.2f} s"


@check(AROUND, "j++ closed and opened again, and nothing done yet: does the shell open without a list?")
def _():
    t = j()
    above = shell(t)
    assert "What j++ ran" not in above, t.text()
    out(t)


@check(AROUND, "The report for an expert: does it still have only the changes, and none of the things that were looked at?")
def _():
    t = j()
    go(t, "open ports")
    d(B, "rm -rf /root/jpp-reports")
    go(t, "create a report", "enter", "enter")
    t.read(until=lambda: d(B, "ls /root/jpp-reports 2>/dev/null") != "", most=40)
    t.read(1, 8)
    text = d(B, "cat /root/jpp-reports/*")
    assert text and "What j++ ran" not in text and "cd /etc" not in text, text[-600:]


if __name__ == "__main__":
    run("commands", sys.argv[2] if len(sys.argv) > 2 else "")
