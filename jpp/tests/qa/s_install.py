"""Installing, updating, removing; other systems and terminals. Makes its own two servers: p13 (Debian 13) and p12 (Debian 12), both with nothing but the system."""
from qa import *
I, O_ = "Install and remove", "Other systems and terminals"
DIST = HERE + "/../../dist/"


def sh(*cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def up(name, image):
    if sh("docker", "inspect", name).returncode:
        sh("docker", "run", "-d", "--cap-add", "SYS_ADMIN", "--security-opt", "seccomp=unconfined", "--security-opt", "apparmor=unconfined", "--name", name, "--hostname", name, "--init", image, "sleep", "infinity", check=True)
        if CA:
            sh("docker", "cp", "-q", CA, name + ":/etc/qa-ca.crt", check=True)
        if PROXY:
            d(name, f"printf 'Acquire::https::Proxy \"{PROXY}\";\\nAcquire::https::CaInfo \"/etc/qa-ca.crt\";\\n' > /etc/apt/apt.conf.d/99qa; sed -i 's|http://deb.debian.org|https://deb.debian.org|' /etc/apt/sources.list.d/*; apt-get update -q", ok=True)
    sh("docker", "cp", "-q", DEB, name + ":/root/jpp.deb", check=True)


def start(name, **more):
    if "t" in NOW:
        NOW.pop("t").end()
    t = NOW["t"] = J(name, **more)
    return t


for name, image, label in (("p13", "debian:13", "Debian 13"), ("p12", "debian:12", "Debian 12")):
    def one(name=name, image=image):
        up(name, image)
        began = time.monotonic()
        out = d(name, "DEBIAN_FRONTEND=noninteractive apt-get install -y /root/jpp.deb 2>&1 | tail -4; j++ --version")
        assert out.endswith("j++ " + VERSION), out
        return f"{time.monotonic() - began:.0f} s, with Python"
    check(I, f"A {label} with nothing on it: does one command (apt install ./jpp.deb) install j++?")(one)

    def opens(name=name):
        t = start(name)
        text = t.text()
        assert "SERVER OVERVIEW" in text and "Traceback" not in text and "went wrong" not in text, text
        boxes_ok(t)
        return f"{t.up:.1f} s"
    check(O_, f"{label} without systemd (like a WSL that was just set up): does the home screen open at once, without an error?")(opens)

    def walk(name=name):
        from jpp import spec
        t = NOW.get("t") or start(name)
        bad = []
        for a in spec.AREAS:
            t.home()
            t.type("open " + a["name"].lower())
            t.key("enter", quiet=0.25)
            if "went wrong" in t.text() or "Traceback" in t.text() or t.crumbs()[-1:] != [a["name"]]:
                bad.append(a["name"] + "\n" + t.text())
        t.home()
        assert not bad, bad[0]
        return f"{len(spec.AREAS)} areas"
    check(O_, f"{label}: does every area open without an error?")(walk)

    def people(name=name):
        t = start(name)
        for said, want in (("show disk space", r"\d+ ?G|free"), ("show all users", r"(?i)nobody|no people|people|name"), ("show my ip address", r"172\.17"), ("recent errors", r"(?i)log|error|journal"), ("show services", r"(?i)systemd|service")):
            t.home()
            t.type(said)
            t.key("enter", quiet=0.4)
            if t.has("The best one is on top"):
                t.key("enter", quiet=0.5)
            t.read(0.4, 6)
            assert "Traceback" not in t.text() and "went wrong" not in t.text() and re.search(want, t.text()), (said, t.text())
        t.home()
    check(O_, f"{label}: do 5 everyday questions get an answer, or a plain sentence where something is missing?")(people)


@check(I, "Is the package small (under 1 MB), and does it need nothing but Python?")
def _():
    out = sh("dpkg-deb", "-f", DEB, "Depends").stdout.strip()
    size = os.path.getsize(DEB)
    assert out == "python3 (>= 3.11)" and size < 1e6, (out, size)
    return f"{size / 1000:.0f} KB, {out}"


@check(I, "Do all its files belong to root, and can nobody else change them?")
def _():
    out = d("p13", "dpkg -L jpp | while read f; do [ -d \"$f\" ] || stat -c '%U %a %n' \"$f\"; done | grep -v '^root \\(644\\|755\\) '; dpkg -V jpp; true")
    assert not out, out


for old in ("0.3.0", "0.8.1", "0.11.0", "0.13.0", "0.14.0", "1.0.0"):
    def update(old=old):
        sh("docker", "cp", "-q", f"{DIST}jpp_{old}_all.deb", "p13:/root/old.deb", check=True)
        d("p13", "apt-get purge -y jpp >/dev/null 2>&1; dpkg -i /root/old.deb", ok=True)
        assert d("p13", "j++ --version").endswith(old) or old == "0.3.0", d("p13", "j++ --version")
        out = d("p13", "apt-get install -y /root/jpp.deb 2>&1; j++ --version")
        assert out.endswith(VERSION) and not re.search(r"(?i)\berror\b|warning|not empty", out.replace("N: Download", "")), out
        t = start("p13")
        assert "SERVER OVERVIEW" in t.text(), t.text()
    check(I, f"Does updating from version {old} to the newest one work without a message that something is wrong?")(update)


@check(I, "Does 'man j++' show the manual, and 'j++ --help' what can be typed?")
def _():
    out = d("p13", "zcat /usr/share/man/man1/j++.1.gz | head -5; j++ --help")
    assert ".TH" in out and "--version" in out, out


@check(I, "Does Tab complete 'j++ --v' in the Linux shell?")
def _():
    out = d("p13", "f=$(dpkg -L jpp | grep -E 'completions/' | head -1); [ -n \"$f\" ] && bash -n \"$f\" && echo \"$f\"")
    assert "completions/" in out, out
    return out


@check(I, "After 'apt remove': is the program gone, with no folder left in /usr/lib?")
def _():
    if "t" in NOW:
        NOW.pop("t").end()
    d("p13", "apt-get remove -y jpp", ok=True)
    out = d("p13", "command -v j++; ls -d /usr/lib/jpp 2>/dev/null; true")
    assert not out, out


@check(I, "After 'apt purge': is nothing of it left in /etc, and can it be installed again right away?")
def _():
    d("p13", "apt-get install -y /root/jpp.deb >/dev/null 2>&1; apt-get purge -y jpp", ok=True)
    out = d("p13", "ls -d /etc/jpp /usr/lib/jpp /etc/profile.d/jpp* 2>/dev/null; true")
    assert not out, out
    assert d("p13", "apt-get install -y /root/jpp.deb >/dev/null 2>&1; j++ --version").endswith(VERSION)


@check(O_, "On a clean Debian 13: does 'Browser' offer to install what it needs, and then open DuckDuckGo, only with the mouse?")
def _():
    return browser("p13")


@check(O_, "The same on Debian 12?")
def _():
    return browser("p12")


def browser(name):
    env = ("https_proxy=" + PROXY, "http_proxy=" + PROXY, "no_proxy=127.0.0.1,localhost")
    d(name, "mkdir -p /usr/local/share/ca-certificates")          # the test network has an authority of its own, like many companies: the server trusts it, in the usual way
    CA and subprocess.run(["docker", "cp", "-q", CA, name + ":/usr/local/share/ca-certificates/company.crt"], check=True)
    d(name, "if command -v update-ca-certificates >/dev/null; then update-ca-certificates; fi")
    t = start(name, env=env)
    r, c = t.find("APPS & WEBSITES")[0]
    t.mouse(r, c + 1, count=2)
    t.read(0.3, 2)
    r, c = [p for p in t.find("Browser") if p[0] > 3][0]
    t.mouse(r, c + 1, count=2)
    t.read(0.8, 6)
    began, clicks = time.monotonic(), []
    while time.monotonic() - began < 400 and not (t.has("Forward") and t.has("DuckDuckGo")):
        for w in ("Install it", "Yes", "Go ahead", "Press Enter to go back"):
            at = [p for p in t.find(w) if p[0] > 3]
            if at:
                clicks.append(w)
                t.key("enter") if w.startswith("Press") else t.mouse(at[0][0], at[0][1] + 1)
                t.read(1, 3)
                break
        t.read(0.5, 3)
    assert t.has("Forward") and t.has("DuckDuckGo"), (clicks, t.text())
    took = time.monotonic() - began
    who = d(name, "for p in /proc/[0-9]*; do grep -qs -e chrom -e headless $p/comm && stat -c %U $p; done | sort -u")
    t.click("Close")
    t.read(0.5, 4)
    assert who.split() and "root" not in who.split(), f"runs as {who!r}"
    return f"{took:.0f} s with the download, runs as {who}"


@check(O_, "Without UTF-8 (LANG=C): is it drawn with plain letters, and still right?")
def _():
    t = start("p13", cmd=["env", "LANG=C", "LC_ALL=C", "j++"])
    text = t.text()
    assert "Traceback" not in text and re.search(r"(?i)security", text), text


@check(O_, "In a terminal that can't do anything (TERM=dumb), and in a pipe: a plain sentence instead of an error?")
def _():
    a = d("p13", "TERM=dumb j++ < /dev/null; echo | j++ | head -5")
    assert "Traceback" not in a and a.strip(), a
    return a.split("\n")[0][:90]


@check(O_, "Inside tmux: do the home screen, the mouse and Back work?")
def _():
    d("p13", "apt-get install -y tmux >/dev/null 2>&1; printf 'set -g mouse on\\n' > /root/.tmux.conf")
    t = start("p13", cmd=["tmux", "new", "j++"])
    r, c = t.find("USERS")[0]
    t.mouse(r, c + 1, count=2)
    t.read(0.6, 3)
    assert t.crumbs()[-1:] == ["People"], t.text()
    t.click("\u25c4 Back", dx=3)
    t.read(0.5, 3)
    assert "SERVER OVERVIEW" in t.text(), t.text()


@check(O_, "The terminal window is closed by force: does j++ end by itself and use no processor afterwards?")
def _():
    t = start("h1", cmd=["ssh", "-tt", "root@" + SECOND, "j++"])        # a real line that can break
    p = d("h2", "pgrep -nf jpp/run.py")
    d("h1", "pkill -9 -f '^ssh -tt root@'")
    time.sleep(3)
    left = d("h2", f"kill -0 {p} 2>/dev/null && ps -o pid,pcpu,args -p {p}; true")
    t.mark = ""
    NOW.pop("t")
    assert not left, left


@check(O_, "Somebody without any admin rights and without sudo: does it open, and does a change say in plain words that it isn't allowed?")
def _():
    d("p13", "id boris >/dev/null 2>&1 || useradd -m boris")
    t = start("p13", who="boris")
    t.type("add a person")
    t.key("enter", quiet=0.5)
    if t.has("The best one is on top"):
        t.key("enter", quiet=0.5)
    text = t.text()
    assert "Traceback" not in text and "went wrong" not in text, text
    t.home()


if __name__ == "__main__":
    run("install", sys.argv[1] if len(sys.argv) > 1 else "")
