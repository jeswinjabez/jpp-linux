"""Favorites: what is pinned stays. Server f1, with j++ 0.13.0 at the start."""
from qa import *
B = sys.argv[1] if len(sys.argv) > 1 else "f1"
FAV = "Favorites"


def install(what="new"):
    return d(B, f"dpkg -i /root/{what}.deb 2>&1 | tail -3; j++ --version", ok=True)


def file(who="anita"):
    home = "/root" if who == "root" else "/home/" + who
    try:
        return json.loads(d(B, f"cat {home}/.config/jpp/settings.json")).get("favorites")
    except ValueError:
        return None


def forget(*who):
    """Everybody starts with nothing."""
    close()
    d(B, "mv /var/lib/jpp/favorites.json /tmp/old.fav 2>/dev/null; true")
    for w in who or ("anita", "boris", "clara", "root"):
        home = "/root" if w == "root" else "/home/" + w
        d(B, f"mkdir -p /tmp/was; for f in {home}/.config/jpp/settings.json {home}/.local/share/jpp/favorites.json; do [ -e $f ] && mv $f /tmp/was/{w}-$(basename $f); done; true")


def have(who, pins):
    """Somebody pinned these, in the file as j++ writes it."""
    home = "/root" if who == "root" else "/home/" + who
    d(B, f"mkdir -p {home}/.config/jpp; cat > {home}/.config/jpp/settings.json; chown -R {who}: {home}/.config", data=json.dumps({"favorites": pins}), ok=True)


def close():
    if "t" in NOW:
        NOW.pop("t").end()


def start(who="anita", **more):
    close()
    t = NOW["t"] = J(B, who=who, **more)
    return t


def box(t):
    """The names in the box Favorites on the home screen."""
    r, c = [p for p in t.find("FAVORITES") if p[0] > 3][0]
    lines = [ln.ljust(t.cols) for ln in t.lines()]
    left = lines[r].rindex("\u2502", 0, c)
    right = lines[r].index("\u2502", c)
    out = []
    for ln in lines[r + 1:]:
        if ln[left] != "\u2502":
            break
        out.append(re.sub(r"[\u2800-\u28ff]", " ", ln[left + 1:right]).strip())
    return [x for x in out if x]


def pin_by_right_click(t, name, way):
    t.home()
    t.type("open " + way)
    t.key("enter", quiet=0.4)
    r, c = [p for p in t.find(name) if p[0] > 4][0]
    t.mouse(r, c + 1, 2)
    t.read(0.2, 2)
    at = next(w for w in ("Add to Favorites", "Pin to Favorites", "Add to favorites") if t.has(w))
    t.click(at)
    t.read(0.4, 3)


@check(FAV, "Somebody new: is the box Favorites empty, with no texts about other things?")
def _():
    install()
    forget()
    t = start()
    got = " ".join(box(t))
    assert not re.search(r"(?i)firewall|logs|databases|website", got), got
    return got


@check(FAV, "Does a right click on a card, 'Add to Favorites', put it in the box on the home screen?")
def _():
    t = NOW["t"]
    pin_by_right_click(t, "Logs", "keep it running")
    t.home()
    assert "Logs" in " ".join(box(t)), t.text()
    assert file() == ["go:Keep it running/Logs"], file()


@check(FAV, "Does typing 'pin the firewall' put the firewall in the box?")
def _():
    t = NOW["t"]
    t.home()
    t.type("pin the firewall")
    t.key("enter", quiet=0.5)
    t.home()
    assert "Firewall" in " ".join(box(t)), t.text()
    return str(file())


@check(FAV, "Can a favorite be added with the mouse only: the box, 'Add a favorite', a word, a click on the line?")
def _():
    t = NOW["t"]
    t.home()
    r, c = [p for p in t.find("FAVORITES") if p[0] > 3][0]
    t.mouse(r, c + 1, count=2)
    t.read(0.3, 3)
    t.click("Add a favorite", count=2)
    t.read(0.3, 3)
    t.type("add a person")
    t.key("enter", quiet=0.5)
    r, c = [p for p in t.find("Add a person") if 3 < p[0] < t.rows - 6][0]
    t.mouse(r, c + 1)
    t.read(0.4, 3)
    t.home()
    assert "users.add" in file(), (file(), t.text())
    assert "Add a person" in " ".join(box(t)), t.text()


@check(FAV, "Does one click on a name in the box only choose the box, and a double click open it, and does Back lead Home again?")
def _():
    t = NOW["t"]
    t.home()
    r, c = [p for p in t.find("Logs") if p[0] > 15][0]
    t.mouse(r, c + 1)
    time.sleep(0.65)
    t.read(0.2, 2)
    assert t.at_home() and not t.crumbs(), t.text()
    t.mouse(r, c + 1, count=2)
    t.read(0.5, 4)
    assert t.crumbs()[-1:] == ["Logs"], t.text()
    t.click("\u25c4 Back", dx=3)
    t.read(0.3, 3)
    assert t.at_home(), t.text()


@check(FAV, "Does one click on a pinned job start nothing, a double click start it, and Back lead Home without a change?")
def _():
    t = NOW["t"]
    t.home()
    r, c = [p for p in t.find("Add a person") if p[0] > 15][0]
    t.mouse(r, c + 1)
    time.sleep(0.65)
    t.read(0.2, 2)
    assert t.at_home() and not t.crumbs(), t.text()
    t.mouse(r, c + 1, count=2)
    t.read(0.5, 4)
    assert "Add a person" in t.crumbs()[-1], t.text()
    t.click("\u25c4 Back", dx=3)
    t.read(0.3, 3)
    assert t.at_home(), t.text()


KEPT = ["go:Keep it running/Logs", "go:Security/Firewall", "users.add"]


def still(who="anita", want=KEPT, **more):
    t = start(who, **more)
    got = " ".join(box(t))
    for p in want:
        name = {"users.add": "Add a person"}.get(p, p.split("/")[-1].replace("go:", ""))
        assert name in got, f"{name} is missing: {got}\n{t.text()}"
    return got


@check(FAV, "Are they all there after closing and opening j++?")
def _():
    have("anita", KEPT)
    return still()


@check(FAV, "Are they there after an update: pinned in version 0.13.0, then the newest one installed over it?")
def _():
    forget()
    install("old")
    t = start()
    t.home()
    for what in ("pin logs", "pin the firewall", "pin add a person"):
        t.type(what)
        t.key("enter", quiet=0.5)
        t.read(0.3, 2)
        if t.crumbs():
            t.home()
    was = file()
    assert was and len(was) >= 2, (was, t.text())
    close()
    install("new")
    still(want=[])
    assert file() == was, (was, file())
    got = " ".join(box(NOW["t"]))
    assert got and not got.startswith("What"), got
    return f"{was}"


@check(FAV, "Are they there when the same version is installed again over itself?")
def _():
    forget()
    have("anita", KEPT)
    still()
    install()
    return still()


@check(FAV, "Are they there after removing j++ (apt remove) and installing it again?")
def _():
    still()
    close()
    d(B, "apt-get remove -y jpp", ok=True)
    assert "j++" not in d(B, "command -v j++; true")
    install()
    return still()


@check(FAV, "Are they there after removing j++ with everything (apt purge) and installing it again?")
def _():
    still()
    close()
    d(B, "apt-get purge -y jpp", ok=True)
    install()
    return still()


@check(FAV, "Are they there when somebody goes back to an older version and then to the new one again?")
def _():
    still()
    close()
    install("old")
    still()
    install("new")
    return still()


@check(FAV, "Does 'sudo j++' show the same Favorites as j++ without sudo?")
def _():
    return still(cmd=["sudo", "j++"])


@check(FAV, "Something pinned in 'sudo j++': is it there without sudo, too, and does the file still belong to the person?")
def _():
    t = NOW["t"]
    t.home()
    t.type("pin databases")
    t.key("enter", quiet=0.6)
    t.home()
    close()
    got = still()
    assert "Databases" in got, (got, file())
    who = d(B, "stat -c '%U %a' /home/anita/.config/jpp/settings.json /home/anita/.local/share/jpp/favorites.json").split("\n")
    assert all(w.startswith("anita") for w in who), who
    return str(who)


@check(FAV, "Installed and opened as root after 'sudo -i': does the admin still see their own Favorites?")
def _():
    forget("root")
    t = start(cmd=["sudo", "-i", "j++"])
    got = " ".join(box(t))
    assert "Logs" in got and "Firewall" in got, got
    return got


@check(FAV, "Pinned as root only, then opened as the admin of this server: are they there?")
def _():
    forget()
    t = start("root")
    for what in ("pin logs", "pin the firewall"):
        t.type(what)
        t.key("enter", quiet=0.6)
        t.home()
    close()
    got = " ".join(box(start("clara")))
    assert "Logs" in got and "Firewall" in got, got


@check(FAV, "Does a person without admin rights start with an empty box, not with those of the admin?")
def _():
    got = " ".join(box(start("boris")))
    assert "Logs" not in got and "Firewall" not in got, got
    return got


@check(FAV, "Do two people have different Favorites that don't mix?")
def _():
    forget()
    have("anita", ["go:Keep it running/Logs"])
    have("boris", ["go:Files and storage/Trash"] if d(B, "true") == "" else [])
    a = " ".join(box(start("anita")))
    b = " ".join(box(start("boris")))
    assert "Logs" in a and "Logs" not in b, (a, b)


@check(FAV, "The file with the settings is broken (half written): are the Favorites still there?")
def _():
    forget()
    t = start()
    for what in ("pin logs", "pin the firewall", "pin add a person"):
        t.type(what)
        t.key("enter", quiet=0.6)
        t.home()
    was = file()
    close()
    d(B, "f=/home/anita/.config/jpp/settings.json; head -c 20 $f > /tmp/half; cat /tmp/half > $f")
    got = " ".join(box(start()))
    assert "Logs" in got and "Firewall" in got, (was, got)


@check(FAV, "The file with the settings is gone: are they still there?")
def _():
    close()
    d(B, "mv /home/anita/.config/jpp/settings.json /tmp/gone.json")
    got = " ".join(box(start()))
    assert "Logs" in got and "Firewall" in got, got


@check(FAV, "j++ is killed in the second after pinning (like closing the WSL window): is the new one there?")
def _():
    t = NOW["t"]
    t.home()
    t.type("pin databases")
    t.key("enter", quiet=0.1, most=1)
    time.sleep(1)
    d(B, f"kill -9 {t.inside()}")
    close()
    got = " ".join(box(start()))
    assert "Databases" in got and "Logs" in got, got


@check(FAV, "The server restarts: are they there afterwards?")
def _():
    close()
    subprocess.run(["docker", "restart", "-t", "20", B], capture_output=True, timeout=120)
    time.sleep(6)
    got = " ".join(box(start()))
    assert "Databases" in got and "Logs" in got, got


@check(FAV, "j++ open in two windows, something pinned in each: are both there afterwards?")
def _():
    forget()
    have("anita", ["go:Keep it running/Logs"])
    a, b = start(), J(B, who="anita")
    a.type("pin the firewall")
    a.key("enter", quiet=0.6)
    b.type("pin databases")
    b.key("enter", quiet=0.6)
    b.end()
    got = " ".join(box(start()))
    assert all(w in got for w in ("Logs", "Firewall", "Databases")), (got, file())


@check(FAV, "Can one be removed with the right mouse button, and does it stay away after an update?")
def _():
    t = NOW["t"]
    t.home()
    r, c = [p for p in t.find("Databases") if p[0] > 15][-1]
    t.mouse(r, c + 1, 2)
    t.read(0.3, 2)
    at = next(w for w in ("Remove from Favorites", "Take out of Favorites", "Unpin") if t.has(w))
    t.click(at)
    t.read(0.4, 3)
    t.home()
    assert "Databases" not in " ".join(box(t)), t.text()
    close()
    install()
    got = " ".join(box(start()))
    assert "Databases" not in got and "Logs" in got, got


@check(FAV, "Everything taken out: does the box stay empty after an update, and nothing come back by itself?")
def _():
    t = NOW["t"]
    for what in file():
        t.home()
        t.type("remove " + what.split("/")[-1] + " from favorites")
        t.key("enter", quiet=0.5)
    t.home()
    assert file() == [], file()
    close()
    install()
    got = " ".join(box(start()))
    assert "Logs" not in got and "Firewall" not in got, got


@check(FAV, "Do they keep the order in which they were pinned?")
def _():
    forget()
    want = ["go:Security/Firewall", "go:Keep it running/Logs", "go:Network/DNS"]
    have("anita", want)
    got = " ".join(box(start()))
    assert 0 <= got.index("Firewall") < got.index("Logs") < got.index("DNS"), got


@check(FAV, "With 25 favorites: does the home screen keep its shape, and can all 25 be reached?")
def _():
    from jpp import spec
    many = [n for n in spec.JOBS if n.startswith(("users.", "disks.", "web"))][:25]
    forget()
    have("anita", many)
    t = start()
    boxes_ok(t)
    t.click("FAVORITES", count=2)
    t.read(0.4, 3)
    seen = ""
    for _ in range(14):
        seen += t.text()
        t.mouse(20, 60, 65, quiet=0.15)
    gone = [spec.JOBS[n]["label"] for n in many if spec.JOBS[n]["label"][:18] not in seen]
    assert not gone, gone


@check(FAV, "Does everything that could be pinned in version 0.13.0 still exist in the newest one?")
def _():
    from jpp import match, spec
    d(B, "mkdir -p /root/oldj; dpkg -x /root/old.deb /root/oldj")
    old = json.loads(d(B, "cd /root/oldj/usr/lib/jpp 2>/dev/null || cd $(dirname $(dirname $(find /root/oldj -name spec.py | head -1))); python3 -c \"from jpp import spec,match; import json; print(json.dumps([*spec.JOBS, *match.SCREENS]))\"").split("\n")[-1])
    gone = [o for o in old if o not in spec.JOBS and o not in match.SCREENS]
    assert not gone, gone
    return f"{len(old)} things"


@check(FAV, "The disk is full while pinning: are the older ones still there, and does j++ say what is wrong?")
def _():
    forget()
    d(B, "mountpoint -q /home/clara && umount /home/clara; mount -t tmpfs -o size=200k tmpfs /home/clara; chown clara /home/clara")
    have("clara", ["go:Keep it running/Logs"])
    start("clara")
    close()
    d(B, "head -c 400000 /dev/zero > /home/clara/big; true")
    t = start("clara")
    t.type("pin the firewall")
    t.key("enter", quiet=0.6)
    said = t.text()
    close()
    got = " ".join(box(start("clara")))
    close()
    d(B, "umount /home/clara")
    assert "Logs" in got, (got, said)
    assert re.search(r"(?i)full|no room|couldn.t|can.t be saved", said), said


if __name__ == "__main__":
    run("fav", sys.argv[2] if len(sys.argv) > 2 else "")
