"""The Browser. Server br1, where Chromium is installed already, with the test websites on port 8099 and the person anita."""
from qa import *
B = sys.argv[1] if len(sys.argv) > 1 else "br1"
BR, SITES = "Browser", "Browser: real websites"
L = "http://127.0.0.1:8099/"
ENV = ("https_proxy=" + PROXY, "http_proxy=" + PROXY, "no_proxy=127.0.0.1,localhost")
LOCAL = ("no_proxy=127.0.0.1,localhost",)


def start(who="anita", size=(124, 42), **more):
    if "t" in NOW:
        NOW["t"].end()
    t = NOW["t"] = J(B, who=who, size=size, env=ENV, **more)
    return t


def go(url, text, most=12):
    """Any address, from wherever this is."""
    t = NOW.get("t")
    if t is None or not t.alive():
        t = start()
    if not t.has("Close") or not t.has("Forward"):
        t.home()
        t.type(url)
        t.key("enter")
    else:
        t.mouse(t.rows - 3, 30)
        t.type(url)
        t.key("enter")
    began = time.monotonic()
    got = t.wait(text, most)
    assert got is not None, f"{text!r} didn't come\n{t.text()}"
    NOW["took"] = time.monotonic() - began
    return t


def light(c):
    def f(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])


def contrast(a, b):
    a, b = sorted((light(a), light(b)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def clear(t, text, least=7):
    """How well a text can be read: 21 is black on white, 4.5 is the least that is asked from websites."""
    r, c = t.find(text)[-1]
    found = [contrast(*t.colours(r, c + i)) for i in range(len(text)) if text[i] != " "]
    assert min(found) >= least, f"{text!r}: {min(found):.1f}\n{t.text()}"
    return f"contrast {min(found):.1f} : 1"


@check(BR, "Does 'Browser' in Apps and websites open with the mouse, and is DuckDuckGo (lite) the first page?")
def _():
    t = start()
    r, c = t.find("APPS & WEBSITES")[0]
    t.mouse(r, c + 1, count=2)
    t.read(0.3, 2)
    r, c = [p for p in t.find("Browser") if p[0] > 3][0]
    began = time.monotonic()
    t.mouse(r, c + 1, count=2)
    t.read(until=lambda: t.has("DuckDuckGo") and not t.has("Opening"), most=15)
    took = time.monotonic() - began
    assert t.has("lite.duckduckgo.com") and t.has("DuckDuckGo"), t.text()
    assert took < 6, took
    return f"{took:.1f} s"


@check(BR, "Can something be typed in the search field of DuckDuckGo at once, and is it easy to read (dark on light)?")
def _():
    t = NOW.get("t") or start()
    t.read(0.5, 3)
    t.type("debian linux")
    assert t.wait("debian linux", 3) is not None, t.text()
    return clear(t, "debian linux")


@check(BR, "Does Enter show the results within 5 seconds?")
def _():
    t = NOW.get("t") or start()
    began = time.monotonic()
    t.key("enter")
    assert t.wait("debian.org", 10) is not None, t.text()
    took = time.monotonic() - began
    assert took < 5, took
    return f"{took:.1f} s"


@check(BR, "Does one click on a result open that website?")
def _():
    t = NOW.get("t") or start()
    t.read(0.5, 3)
    was = t.lines()[0:6]
    at = [(r, c) for r, c in t.find("Debian") if r > 8 and t.colours(r, c)[0][0] > 200 and t.colours(r, c)[0][2] < 120]
    assert at, t.text()
    t.mouse(at[0][0], at[0][1] + 1)
    t.read(until=lambda: "duckduckgo" not in "\n".join(t.lines()[-6:] + t.lines()[:5]).lower(), most=15)
    t.read(0.5, 5)
    assert "duckduckgo.com/lite" not in t.text(), (was, t.text())


@check(BR, "Does a click on Back show the results again, and Forward the website again?")
def _():
    t = NOW.get("t") or start()
    t.click("\u25c4 Back", dx=3)
    assert t.wait("debian.org", 8) is not None and t.has("DuckDuckGo") or t.wait("debian linux", 5) is not None, t.text()
    t.click("Forward")
    t.read(0.6, 6)
    assert "lite.duckduckgo.com" not in t.text(), t.text()


@check(BR, "Does the button 'Start page' lead to DuckDuckGo again from anywhere?")
def _():
    t = NOW.get("t") or start()
    t.click("Start page")
    t.read(until=lambda: t.has("lite.duckduckgo.com") and not t.has("Opening"), most=10)
    assert t.has("lite.duckduckgo.com"), t.text()


@check(BR, "Are Back, Forward, Reload, Start page and Close there as buttons, Back and Close in orange?")
def _():
    t = NOW.get("t") or start()
    for w in ("Back", "Forward", "Reload", "Start page", "Close"):
        assert t.has(w), (w, t.text())
    for w in ("\u25c4 Back", "Close"):
        r, c = t.find(w)[0]
        both = t.colours(r, c + 2)
        assert any(x[0] > 180 and x[2] < 110 and x[0] > x[1] + 50 for x in both), (w, both)


@check(BR, "Does one click on Close leave the Browser within 1 second, back to where it was opened?")
def _():
    t = NOW.get("t") or start()
    began = time.monotonic()
    t.click("Close", quiet=0.05, most=0.2)
    t.read(until=lambda: t.crumbs() == ["Home", "Apps and websites"], most=8)
    took = time.monotonic() - began
    assert t.crumbs() == ["Home", "Apps and websites"] and took < 1, (took, t.text())
    return f"{took:.2f} s"


@check(BR, "Does Esc leave the Browser, too?")
def _():
    t = NOW.get("t") or start()
    t.home()
    go(L + "search.html", "Second point")
    t = NOW.get("t") or start()
    t.key("esc", quiet=0.4)
    t.read(0.3, 3)
    assert t.at_home(), t.text()


@check(BR, "Opened from Home by typing an address: does Close lead Home?")
def _():
    t = go(L + "search.html", "Second point")
    t.click("Close")
    t.read(0.4, 4)
    assert t.at_home(), t.text()


@check(BR, "Does no Chromium stay behind after Close?")
def _():
    time.sleep(3)
    left = d(B, "pgrep -a -u anita chrom | grep -v type=zygote | head -3; true")
    assert not left, left


def walk(question, url=None, first=None):
    """One step on the test websites. url: starts there."""
    def keep(fn):
        def run_it():
            t = go(L + url, first) if url else NOW["t"]
            return fn(t)
        CHECKS.append((BR, question, run_it))
        return fn
    return keep


def must(t, text, most=5):
    assert t.wait(text, most) is not None, f"{text!r} isn't there\n{t.text()}"


@walk("Is a typed word shown in the field of a website while typing?", "search.html", "Second point")
def _(t):
    t.type("debian linux")
    must(t, "debian linux")
    return clear(t, "debian linux")


@walk("Do the arrows move the pointer inside a field, and does Backspace delete there?")
def _(t):
    t.key("left", "left", "backspace")
    must(t, "debian liux")


@walk("Does Enter send a form?")
def _(t):
    t.key("enter")
    must(t, "You searched for: debian liux")


@walk("Does one click on a link open it?")
def _(t):
    t.click("Debian: the universal")
    must(t, "I agree")


@walk("Does a click into a field put the cursor there, and is a name typed there dark on light?")
def _(t):
    r, c = t.find("Name")[0]
    t.mouse(r, c + 8)
    t.type("Anita")
    must(t, "Anita")
    return clear(t, "Anita")


@walk("Does Tab go to the next field, and is a password shown as dots only?")
def _(t):
    t.key("tab")
    t.type("secret")
    must(t, "\u2022\u2022\u2022\u2022\u2022\u2022")
    assert not t.has("secret"), t.text()


@walk("Does a list to choose from open with one click, and take the choice with the next one?")
def _(t):
    t.click("Small")
    must(t, "Medium")
    clear(t, "Medium", 4.5)
    t.click("Medium")
    t.read(0.5, 2)
    assert t.has("Medium") and not t.has("Small"), t.text()


@walk("Does a box to tick get its mark with one click, and lose it with the next?")
def _(t):
    t.click("[ ]")
    must(t, "[x]")
    t.click("[x]")
    must(t, "[ ]")
    t.click("[ ]")
    must(t, "[x]")


@walk("Does a round choice (one of several) work with a click?")
def _(t):
    t.click("( )", 1)
    must(t, "(*)")


@walk("Does a message of a website show, and close with a click?")
def _(t):
    t.click("Say hello")
    must(t, "Hello from the page")
    word = next(w for w in ("OK", "Close it", "Go on", "Yes") if t.has(w))
    t.click(word)
    t.read(0.5, 3)
    assert not t.has("Hello from the page"), t.text()


@walk("Does a question of a website (yes or no) work with the mouse?")
def _(t):
    t.click("Ask me")
    must(t, "Really?")
    word = next(w for w in ("OK", "Yes", "Go on") if t.has(w))
    t.click(word)
    must(t, "Said yes")


@walk("Does a field with several lines take more text?")
def _(t):
    t.click("Two")
    t.key("end")
    t.type(" more")
    must(t, "Two more")
    return clear(t, "Two more")


@walk("Does a text that can be edited right in the page (like in a mail program) take letters?")
def _(t):
    t.click("Edit me")
    t.key("end")
    t.type("!")
    must(t, "Edit me!")


@walk("Does the button 'Send it' send the whole form, with everything that was typed and chosen?")
def _(t):
    t.click("Send it")
    must(t, "Done")
    must(t, "name=Anita")
    text = t.text()
    for w in ("Two", "more"):
        assert w in text, text


@walk("Does Back (mouse) go back page by page?")
def _(t):
    t.click("\u25c4 Back", dx=3)
    must(t, "I agree")
    t.click("\u25c4 Back", dx=3)
    must(t, "You searched for")


@walk("Does a link that opens a new window work, and does Back close that window again?")
def _(t):
    t.click("Opens in a new window")
    must(t, "Second point")
    t.click("\u25c4 Back", dx=3)
    must(t, "You searched for")


@walk("Does Back on the very first page lead out of the Browser?")
def _(t):
    for _ in range(8):
        if not t.has("Forward"):
            break
        t.click("\u25c4 Back", dx=3)
        t.read(0.6, 4)
    assert t.at_home(), t.text()


@walk("Does a website inside a website (frame) show?", "frames.html", "Inner page")
def _(t):
    pass


@walk("Can a window of a website that lies over the page (cookies) be closed with one click?")
def _(t):
    t.click("Accept")
    t.read(0.6, 3)
    assert not t.has("We use cookies") and t.has("Hidden under"), t.text()


@walk("Can something be typed and pressed in the website inside the website?")
def _(t):
    t.click("Inner field")
    t.type("hi")
    t.click("Press")
    must(t, "Inner says hi")


@walk("Does a very long page (20,000 lines) open within 6 seconds?", "heavy.html", "Line 3 ")
def _(t):
    assert NOW["took"] < 6, NOW["took"]
    return f"{NOW['took']:.1f} s"


@walk("Does Page down on it take less than 1.5 seconds?")
def _(t):
    t.read(0.5, 3)
    began = time.monotonic()
    t.key("pgdn", quiet=0.02, most=0.05)
    must(t, "Line 30 ")
    took = time.monotonic() - began
    assert took < 1.5, took
    return f"{took:.2f} s"


@walk("Does the mouse wheel scroll, and Page up go up again?")
def _(t):
    was = t.text()
    for _ in range(3):
        t.mouse(20, 20, 65, quiet=0.3)
    assert t.text() != was, t.text()
    t.key("pgup", "pgup", "pgup", quiet=0.5)
    must(t, "Line 3 ")


@walk("Does Ctrl+F find a word far down in the page?")
def _(t):
    t.key("^f")
    t.type("Line 15000")
    t.key("enter")
    must(t, "Line 15000 ", 6)
    t.key("esc")


@walk("An address that doesn't exist: does a plain sentence say so, and is Back or Close still there?")
def _(t):
    go("nothing.invalid", "nothing.invalid")
    t.read(1, 8)
    text = t.text()
    assert "ERR_" not in text and re.search(r"(?i)no (web)?site|doesn.t exist|can.t be found|nobody knows|isn.t known|no such|doesn.t let this website through", text), text
    assert t.has("Close") and t.has("Back"), text


@walk("A server that doesn't answer at that port: a plain sentence, too?")
def _(t):
    go("http://127.0.0.1:8098/", "8098")
    t.read(1, 8)
    assert "ERR_" not in t.text() and t.has("Close"), t.text()


@walk("Typed words that are no address (how to cook rice): are they searched with DuckDuckGo?")
def _(t):
    go("how to cook rice", "rice")
    t.read(until=lambda: "duckduckgo" in t.text().lower() and not t.has("Opening"), most=10)
    t.read(0.5, 3)
    assert "duckduckgo" in t.text().lower() and t.text().lower().count("rice") > 3, t.text()


@walk("Does ^L (and a click on the address) let another address be typed?")
def _(t):
    t.key("^l")
    t.type(L + "done.html?x=1")
    t.key("enter")
    must(t, "Done", 8)


@walk("Does Reload load the page again?")
def _(t):
    t.click("Reload")
    t.read(0.6, 5)
    must(t, "Done")


@walk("Can a file be downloaded, and is it then in the Downloads folder?")
def _(t):
    d(B, "head -c 300000 /dev/urandom > /root/pages/thing.zip; rm -f /home/anita/Downloads/thing*.zip; true")
    t.mouse(39, 30)
    t.type(L + "thing.zip")
    t.key("enter")
    for _ in range(40):
        t.read(0.2, 0.5)
        if d(B, "cmp /root/pages/thing.zip /home/anita/Downloads/thing.zip && echo same") == "same":
            return
        for w in ("Save", "Yes", "Keep"):
            if t.has(w) and not t.has("Saved"):
                t.click(w)
    raise AssertionError(t.text() + d(B, "ls -la /home/anita/Downloads"))


@walk("Can a file be sent to a website (upload), chosen with the mouse?")
def _(t):
    d(B, "cat > /root/pages/up.html; echo hello > /home/anita/letter.txt; chown anita /home/anita/letter.txt", data="<title>Up</title><h1>Upload</h1><form action=done.html><input type=file name=f id=f><p id=o>none</p></form><script>f.onchange=()=>{o.textContent='Got '+f.files[0].name}</script>", ok=True)
    go(L + "up.html", "Upload")
    at = next(w for w in ("Choose a file", "Choose File", "Choose file", "No file chosen") if t.has(w))
    t.click(at)
    t.read(0.6, 4)
    r, c = t.find("letter.txt")[0]
    t.mouse(r, c + 1, count=2)
    must(t, "Got letter.txt")


@walk("Do pictures of a website show as pictures (dots and colours), not as empty space?")
def _(t):
    import zlib, struct
    W = 160
    raw = b"".join(b"\0" + bytes(v for x in range(W) for v in ((220, 30, 30) if x < W // 2 else (30, 60, 220))) for _ in range(96))
    part = lambda n, x: struct.pack(">I", len(x)) + n + x + struct.pack(">I", zlib.crc32(n + x))
    png = b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", W, 96, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(raw)) + part(b"IEND", b"")
    import base64
    d(B, f"echo {base64.b64encode(png).decode()} | base64 -d > /root/pages/flag.png; echo '<title>P</title><h1>Picture page</h1><img src=flag.png width=160 height=96>' > /root/pages/pic.html")
    go(L + "pic.html", "Picture page")
    t.read(1, 4)
    seen = [t.colours(r, c) for r in range(6, 30) for c in range(0, 40)]
    red = sum(any(x[0] > 150 and x[2] < 90 and x[1] < 90 for x in p) for p in seen)
    blue = sum(any(x[2] > 150 and x[0] < 90 for x in p) for p in seen)
    assert red > 10 and blue > 10, (red, blue, t.text())


@walk("Is a website with light grey text on white still easy to read in j++?")
def _(t):
    d(B, "echo '<title>G</title><body style=\"background:#fff;color:#ddd\"><h1>Pale page</h1><p>Hardly readable words</p><input style=\"color:#222;background:#111\" value=\"dark field\">' > /root/pages/pale.html")
    go(L + "pale.html", "Hardly readable words")
    a = clear(t, "Hardly readable words", 4.5)
    b = clear(t, "dark field", 7)
    return f"text {a}, field {b}"


@walk("Does a website without an answer not block: does Close work at once while it loads?")
def _(t):
    d(B, "cat > /root/slow.py <<'P'\nimport socket,time\ns=socket.socket(); s.setsockopt(1,2,1); s.bind(('127.0.0.1',8097)); s.listen(5)\nkeep=[]\nwhile 1: keep.append(s.accept())\nP\nnohup timeout 900 python3 /root/slow.py >/dev/null 2>&1 &")
    time.sleep(0.7)
    t.mouse(39, 30)
    t.type("http://127.0.0.1:8097/")
    t.key("enter")
    t.read(1, 2)
    began = time.monotonic()
    t.click("Close", quiet=0.05, most=0.3)
    t.read(until=lambda: t.at_home(), most=10)
    took = time.monotonic() - began
    assert took < 1.5, (took, t.text())
    return f"{took:.2f} s"


@walk("Does it stay signed in: is a cookie of a website still there after closing and opening the Browser?")
def _(t):
    d(B, "echo '<title>C</title><h1>Cookie page</h1><p id=o></p><script>var n=(document.cookie.match(/n=(\\d+)/)||[0,0])[1]*1+1;document.cookie=\"n=\"+n+\";max-age=99999\";document.getElementById(\"o\").textContent=\"Visit \"+n</script>' > /root/pages/cookie.html")
    go(L + "cookie.html", "Visit ")
    a = int(re.search(r"Visit (\d+)", t.text()).group(1))
    t.read(1.5, 3)
    t.click("Close")
    t.read(0.5, 4)
    time.sleep(3)
    go(L + "cookie.html", "Visit ")
    b = int(re.search(r"Visit (\d+)", NOW["t"].text()).group(1))
    assert b == a + 1, (a, b)


@walk("Can it be used in two j++ windows at the same time?")
def _(t):
    u = J(B, who="anita", env=ENV)
    u.type(L + "search.html")
    u.key("enter")
    got = u.wait("Second point", 15)
    text = u.text()
    u.end()
    assert got is not None, text


for size in ((80, 24), (100, 30)):
    def small(size=size):
        t = start(size=size)
        go(L + "forms.html", "I agree")
        assert t.has("Back") and t.has("Close"), t.text()
        for ln in t.lines():
            assert len(ln) <= size[0], ln
        t.key("pgdn", quiet=0.5)
        t.click("Close")
        t.read(0.5, 3)
        assert t.at_home(), t.text()
    check(BR, f"Does it work in a window of {size[0]} x {size[1]}, with Back and Close visible?")(small)


@check(BR, "Does it also work for root (sudo j++), without Chromium ever running as root?")
def _():
    t = start(who="root")
    go(L + "search.html", "Second point")
    users = set(d(B, "ps -eo user,comm | awk '$2 ~ /chrom|headless/ {print $1}'").split())
    assert users and "root" not in users, users
    t.end()
    NOW.pop("t")
    return ", ".join(users)


@check(BR, "Is j++ closed by force while the Browser is open: does nothing stay behind?")
def _():
    t = start()
    go(L + "search.html", "Second point")
    d(B, f"kill -9 {t.inside()}")
    time.sleep(3)
    left = d(B, "pgrep -a -u anita chrom | head; true")
    NOW.pop("t").end()
    assert not left, left


@check(BR, "Does no other program on the server get a way into the Browser (no open port)?")
def _():
    t = start()
    go(L + "search.html", "Second point")
    found = d(B, "ss -Hltnp | grep -i chrom; true")
    assert not found, found


WEB = [("www.google.com", "Google"), ("google.com", "Google"), ("duckduckgo.com", "DuckDuckGo"), ("www.youtube.com", "YouTube"), ("en.wikipedia.org/wiki/Debian", "Debian"), ("en.wikipedia.org/wiki/Main_Page", "Wikipedia"), ("www.debian.org", "Debian"),
       ("news.ycombinator.com", "Hacker News"), ("www.amazon.com", "mazon"), ("github.com", "GitHub"), ("github.com/torvalds/linux", "linux"), ("gitlab.com/explore", "GitLab"), ("bitbucket.org", "itbucket"), ("sourceforge.net", "SourceForge"),
       ("pypi.org", "Python"), ("nodejs.org", "Node.js"), ("crates.io", "crates"), ("rubygems.org", "RubyGems"), ("packagist.org", "Packagist"), ("hex.pm", "Hex"), ("pub.dev", "packages"), ("www.ubuntu.com", "Ubuntu"), ("search.nixos.org", "Nix"),
       ("archive.apache.org/dist/", "Parent Directory"), ("hackage.haskell.org", "Hackage")]
for url, word in WEB:
    def real(url=url, word=word):
        if "t" not in NOW or not NOW["t"].alive():
            start()
        t = go("https://" + url, url.split("/")[0].replace("www.", "")[:12], 20)
        began = time.monotonic()
        t.read(until=lambda: not t.has("Opening") and word.lower() in "\n".join(t.lines()[2:-5]).lower(), most=25)
        t.read(1, 6)
        text = "\n".join(t.lines()[2:-5])
        t.shot(O + "web-" + re.sub(r"\W+", "-", url) + ".png")
        assert word.lower() in text.lower(), t.text()
        assert not re.search(r"(?i)update your browser|browser (is|isn.t) (not|no longer) supported|isn.t supported|unsupported browser|enable javascript", text), t.text()
        assert NOW["took"] + time.monotonic() - began < 25
        return f"{time.monotonic() - began - 1:.1f} s"
    check(SITES, f"Does {url} open, with its text, and without a message like 'Update your browser'?")(real)


@check(SITES, "Is a website opened when only its name is typed at Home: google.com, hex.pm, crates.io, lite.duckduckgo.com?")
def _():
    bad = []
    for url in ("google.com", "hex.pm", "crates.io", "lite.duckduckgo.com"):
        t = NOW["t"]
        t.home()
        t.type(url)
        t.key("enter")
        if t.wait("Forward", 15) is None:
            bad.append(url)
    assert not bad, bad


@check(SITES, "Is a word typed into the search field of google.com readable?")
def _():
    t = go("www.google.com", "Google", 20)
    t.read(1, 5)
    t.type("debian")
    assert t.wait("debian", 4) is not None, t.text()
    return clear(t, "debian")


@check(SITES, "Does a search on Wikipedia work, from the field to the article?")
def _():
    t = go("en.wikipedia.org/wiki/Main_Page", "Wikipedia", 20)
    t.read(1, 6)
    at = next((w for w in ("Search Wikipedia", "Search") if t.has(w)), None)
    assert at, t.text()
    t.click(at)
    t.read(0.5, 3)
    t.type("Linux kernel")
    t.key("enter")
    assert t.wait("Torvalds", 15) is not None, t.text()


if __name__ == "__main__":
    d(B, "systemctl is-active docker >/dev/null; id anita >/dev/null; ss -ltn | grep -q ':8099 ' || (nohup python3 -m http.server 8099 -d /root/pages >/dev/null 2>&1 &)")
    run("browser", sys.argv[2] if len(sys.argv) > 2 else "")
