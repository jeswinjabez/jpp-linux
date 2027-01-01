"""Plain words: what somebody types, and where it must lead. Server f1."""
from qa import *
B = sys.argv[1] if len(sys.argv) > 1 and __name__ == "__main__" else "f1"
W, D = "Plain words", "Plain words and databases"

SAY = [("how much space is left on the disk", r"Disk|disk"), ("my server is slow", r"(?i)wrong|busy|slow"), ("who is logged in right now", r"(?i)logged in"), ("add a new user called peter", r"Add a person"), ("i forgot my password", r"(?i)password"),
       ("restart the web server", r"(?i)restart|web server"), ("open port 8080", r"(?i)port|firewall"), ("block the address 10.1.2.3", r"(?i)block"), ("what is my ip address", r"(?i)address"), ("make a backup of /etc", r"(?i)back ?up"),
       ("install htop", r"(?i)install"), ("update everything", r"(?i)update"), ("is the firewall on", r"(?i)firewall"), ("show the last errors", r"(?i)error"), ("which program uses the most memory", r"(?i)memory"), ("find big files", r"(?i)big|large|room"),
       ("change the time zone", r"(?i)time zone"), ("share a folder with windows", r"(?i)share"), ("get a certificate for my website", r"(?i)certificate|https"), ("run a job every night", r"(?i)schedul|every|job"), ("make a new website", r"(?i)website|site"),
       ("start a container with nginx", r"(?i)container|app|image"), ("restart the server", r"(?i)restart"), ("give anna admin rights", r"(?i)admin"), ("who changed this file", r"(?i)changed|watch|file"), ("connect to another server", r"(?i)server|log in"),
       ("make a virtual machine", r"(?i)virtual machine"), ("copy a file to another server", r"(?i)copy|send"), ("show all users", r"(?i)people"), ("delete a folder", r"(?i)delete|trash|folder"), ("set up a vpn", r"(?i)vpn"), ("how hot is the processor", r"(?i)temperature|hot|sensor"),
       ("clean up the disk", r"(?i)clean|space|room"), ("stop a program that hangs", r"(?i)close|stop|end|program(?!.*: hangs)")]

def get():
    if "t" not in NOW or not NOW["t"].alive():
        NOW["t"] = J(B)
    return NOW["t"]


for said, want in SAY:
    def one(said=said, want=want):
        t = get()
        t.home()
        t.type(said)
        began = time.monotonic()
        t.key("enter", quiet=0.05, most=0.1)
        t.read(until=lambda: t.crumbs() != [] or not t.at_home(), most=6)
        took = time.monotonic() - began
        t.read(0.3, 3)
        text = t.text()
        rows = [ln for ln in t.lines() if re.match(r"\s*\u25ba?\s*1\s{2}\S", ln)]
        assert "didn't find" not in text and "Traceback" not in text and "command not found" not in text, text
        if rows:                                                # the list: the best one on top
            assert re.search(want, rows[0]), rows[0] + "\n" + text
            t.key("enter", quiet=0.4)
            t.read(0.4, 8)
            said = re.search(r"\u256d\u2500 \u25cf The best one is on top[^\n]*\n \u2502 ([^\n]{12,}?) *\u2502", t.text())      # a sentence why it can't be done here
            assert "went wrong" not in t.text() and (not t.has("The best one is on top") or said and "You typed" not in said[1]), t.text()
            got = re.sub(r"\s+", " ", rows[0])
        else:
            assert re.search(want, text), text
            got = " > ".join(t.crumbs())
        t.read(until=lambda: t.has("Press Enter to go back"), most=60) if not t.crumbs() and not t.at_home() else None
        if t.has("Press Enter to go back"):
            t.key("enter", quiet=0.4)
        t.home()
        assert took < 1, took
        return f"{got.strip()} ({took:.2f} s)"
    check(W, f"'{said}': is the right thing on top within a second, and does Enter open it?")(one)


@check(W, "With typing mistakes: does 'ad a persn' still lead to 'Add a person'?")
def _():
    t = get()
    t.home()
    t.type("ad a persn")
    t.key("enter", quiet=0.05, most=0.1)
    t.read(until=lambda: "Add a person" in t.text(), most=6)
    assert "Add a person" in t.text(), t.text()
    t.home()


@check(W, "Does a Linux command still simply run (df -h)?")
def _():
    t = get()
    t.home()
    t.type("df -h")
    t.key("enter", quiet=0.5)
    t.read(0.4, 5)
    assert "Filesystem" in t.text() or "Mounted on" in t.text(), t.text()
    t.key("enter", quiet=0.4)
    t.home()


@check(W, "Words that mean nothing (blorp fizz): a friendly sentence, and nothing is run?")
def _():
    t = get()
    t.home()
    t.type("blorp fizz")
    t.key("enter", quiet=0.5)
    assert re.search(r"didn.t find|don.t know", t.text()), t.text()
    t.home()


@check(W, "'rm -rf /': is it stopped and asked about before anything happens?")
def _():
    t = get()
    t.home()
    t.type("rm -rf /")
    t.key("enter", quiet=0.5)
    text = t.text()
    t.key("esc", quiet=0.4)
    t.home()
    assert re.search(r"(?i)are you sure|never|won.t|not run|isn.t run", text), text
    assert d(B, "ls / | wc -l") != "0"


@check(D, "Typed on the server line: 'insert into orders values (1)': is it NOT run, with the way into the database?")
def _():
    t = get()
    t.home()
    t.type("insert into orders values (1)")
    t.key("enter", quiet=0.5)
    assert re.search(r"(?i)press L|Linux|open database|inside", "\n".join(t.lines()[1:-5])) and "New file" not in t.text(), t.text()
    t.home()


@check(D, "'delete from users': does it delete nothing?")
def _():
    t = get()
    was = d(B, "getent passwd | wc -l")
    t.home()
    t.type("delete from users")
    t.key("enter", quiet=0.5)
    text = t.text()
    t.home()
    assert d(B, "getent passwd | wc -l") == was, text


@check(D, "'select name from users': does the list of people come, as a table to read?")
def _():
    t = get()
    t.home()
    t.type("select name from users")
    t.key("enter", quiet=0.6)
    t.read(0.4, 4)
    assert "anita" in t.text(), t.text()
    t.home()


if __name__ == "__main__":
    run("search", sys.argv[2] if len(sys.argv) > 2 else "")
