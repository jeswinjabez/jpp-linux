"""Printers, with CUPS. New printers in the network and at USB need no driver: they say themselves what they can do."""
import os
import re
import time

from . import network, router, system
from .steps import Run, Stop, action, carry_out, guided, is_host, lines_of, look, need, q, table
from .things import Thing

PAPERS = [("A4", "A4"), ("A5", "A5"), ("A3", "A3"), ("Letter", "Letter (USA)"), ("Legal", "Legal (USA)")]


# after a new setting CUPS restarts by itself, a second later
GONE = "for i in $(seq 20); do lpstat -o 2>/dev/null | grep -q -e '%s' || exit 0; sleep 0.5; done"            # a job that is being printed needs a moment to stop
AGAIN = "; sleep 2; for i in $(seq 150); do lpstat -r 2>/dev/null | grep -q 'is running' && exit 0; sleep 1; done; exit 1"


def cups(ui):
    """Is CUPS there? Offers to install it."""
    return need(ui, "cups cups-client cups-ipp-utils cups-filters avahi-daemon libnss-mdns", "CUPS prints: it keeps the queue of each printer, and gives the printers to other computers.", "lpadmin", lean=True)


def here(ui):
    if system.have("lpstat"):
        return True
    ui.say("There are no printers on this server yet. Type: add a printer")
    return False


def printers(ui):
    """[{name, uri, state, on, takes, default, jobs, shared, why}]"""
    if not system.have("lpstat"):
        return []

    def ask(seconds):
        ok, out = look(ui, "lpstat", "-l", "-p", "-d", "-v", "-a", "-o", timeout=seconds)
        return out if ok or re.search(r"(?m)^printer |No destinations", out) else None

    out = ask(20)
    if out is None and look(ui, "systemctl", "is-active", "cups")[1].strip() in ("active", "activating", "reloading"):
        ui.say("The print service (CUPS) is busy. j++ waits for it, up to two minutes...")          # it can wait for others itself, or start again after a crash
        end = time.monotonic() + 120
        while out is None and time.monotonic() < end:
            system.rest(1)
            out = ask(max(5, int(end - time.monotonic())))
        ui.say("")
    if out is None:
        ui.say("The print service (CUPS) doesn't answer just now. Try again in a minute, or type: what's wrong with cups", bad=True)
        raise Stop
    rows, now = {}, None
    default = (re.findall(r"(?m)^system default destination: (\S+)", out) or [""])[0]
    for ln in out.splitlines():
        m = re.match(r"printer (\S+) (.*)", ln)
        if m:
            now = m.group(1)
            state = m.group(2)
            rows[now] = {"name": now, "on": "disabled" not in state, "state": "prints" if "now printing" in state else "ready" if "is idle" in state else "stopped" if "disabled" in state else "waits", "uri": "", "jobs": 0, "takes": True, "default": now == default, "why": ""}
        elif now and ln.startswith("\t") and not re.match(r"\t[A-Z][\w ]+:", ln) and ln.strip() and not rows[now]["why"]:
            rows[now]["why"] = ln.strip()
    for name, uri in re.findall(r"(?m)^device for (\S+): (\S+)", out):
        rows.get(name, {})["uri"] = uri
    for name in re.findall(r"(?m)^(\S+) not accepting requests", out):
        rows.get(name, {})["takes"] = False
    for name in re.findall(r"(?m)^(\S+)-\d+ +\S+ +\d+ ", out):
        if name in rows:
            rows[name]["jobs"] += 1
    return list(rows.values())


def where(uri):
    m = re.match(r"(\w+)://([^/:?]+)", uri)
    return "at USB" if uri.startswith("usb:") else re.sub(r"%20", " ", m.group(2)) if m else uri


def pick(ui, w, given=None, name="Which printer", rows=None):
    rows = printers(ui) if rows is None else rows
    n = w.pick(name, list(zip([p["name"] for p in rows], lines_of([(p["name"], p["state"], where(p["uri"])) for p in rows]))), given=given, empty="There are no printers on this server yet. Type: add a printer")
    return next(p for p in rows if p["name"] == n)


@action("printer.list")
def show(ui, target=None):
    if not here(ui):
        return
    rows = printers(ui)
    text = table([(p["name"], p["state"], where(p["uri"]), system.many(p["jobs"], "job") + " waiting" if p["jobs"] else "", "the usual one" if p["default"] else "", p["why"][:60] if not p["on"] else "") for p in rows], ["Printer", "", "Where", "", "", ""],
                 of=[Thing("printer", p["name"], on=p["on"], waiting=p["jobs"]) for p in rows])
    ui.page("Printers", text or "There are no printers on this server yet. Type: add a printer")


_FOUND = [0, []]           # when, and what: a form asks for it again after every answer, and it takes some seconds


def found(ui):
    """[(address for CUPS, what it is)] of printers in the network and at USB that have no queue yet."""
    if time.time() - _FOUND[0] > (60 if _FOUND[1] else 15):
        ui.say("Looking for printers...")
        _FOUND[1] = search(ui)
        ui.say("")
    _FOUND[0] = time.time()         # as long as somebody is filling in the form
    return _FOUND[1]


def search(ui):
    ok, out = look(ui, "lpinfo", "-l", "--timeout", "8", "-v", root=True, timeout=30)
    if "class = network\n" not in out or "://" not in out:         # a slow network, or a slow server
        ok, out = look(ui, "lpinfo", "-l", "--timeout", "20", "-v", root=True, timeout=40)
    rows, have = [], [p["uri"] for p in printers(ui)]
    for part in re.split(r"(?m)^Device: ", out)[1:]:
        uri = (re.findall(r"uri = (\S+)", part) or [""])[0]
        info = (re.findall(r"info = (.+)", part) or [""])[0].strip()
        kind = (re.findall(r"class = (\S+)", part) or [""])[0]
        if "://" in uri and uri not in have and (kind in ("network", "direct")) and not uri.startswith(("cups-pdf", "file")):
            rows.append((uri, f"{info or uri}   {where(uri)}"))
    return rows


def is_printer(text):
    return None if re.fullmatch(r"[\w-]{1,60}", text) else "Letters, digits, - and _ please, without spaces."


@action("printer.add")
@guided("Add a printer", "Which printer", "Name", "For the whole network")
def add(ui, w, target=None, **said):
    if not cups(ui):
        return
    ip = said.get("ip")
    rows = [] if ip else found(ui)
    uri = "other" if ip else w.pick("Which printer", rows + [("other", "Another one, at an address in the network")])
    model = "everywhere"
    if uri == "other":
        ip = w.ask("Its address", "The address of the printer. You find it on its display, under Network:", given=ip, check=is_host)
        how = w.pick("How to talk to it", [("ipp", "It is from 2012 or newer (it works without a driver)"), ("raw", "It is older, or that didn't work: I pick a driver")])
        host = f"[{ip}]" if ":" in ip and ip.count(":") > 1 else ip
        uri = f"ipp://{host}/ipp/print" if how == "ipp" else f"socket://{host}:9100"
    if not uri.startswith(("ipp", "ipps", "dnssd", "implicitclass")):
        if not system.installed("foomatic-db-compressed-ppds"):
            need(ui, "foomatic-db-compressed-ppds printer-driver-all", "Older printers need a driver. These are the free ones from Debian.", "foomatic-ppdfile")
        word = w.ask("Brand and model", "Which printer is it? Like: HP LaserJet 1320")
        ok, out = look(ui, "lpinfo", "--make-and-model", word, "-m", root=True, timeout=60)
        fits = [ln.split(" ", 1) for ln in out.splitlines() if re.match(r"\S*[:/.]\S* ", ln)][:200]         # without what it says when it knows none
        words = word.lower().split()
        fits = [(a, b) for a, b in fits if all(x in b.lower() for x in words)] or fits
        model = w.pick("Driver", [(a, b) for a, b in fits[:60]] + [("drv:///sample.drv/generpcl.ppd", "A simple one that fits many printers (PCL)"), ("drv:///sample.drv/generic.ppd", "A simple one for PostScript printers")])
    rows = printers(ui)
    have = [p["name"] for p in rows]
    name = w.ask("Name", "A short name for it, like Office:", default=None if "Printer" in have else "Printer", check=lambda t: is_printer(t) or (f"There is a printer {t} already." if t in have else None))
    share = w.yes("For the whole network", "Yes, other computers may print on it through this server", "No, only this server")
    plan = [Run(["lpadmin", "-p", name, "-E", "-v", uri, "-m", model, "-o", f"printer-is-shared={'true' if share else 'false'}"], undo=f"lpadmin -x {q(name)}", timeout=90, explain=why_not)]
    if not any(p["default"] for p in rows):                 # CUPS can have made others by itself
        plan.append(Run(["lpadmin", "-d", name]))
    if share:
        plan += open_up(ui)
    if carry_out(ui, f"Add the printer {name}?", plan, f"The printer {name} is ready. Next: print a test page", [f"It is at {where(uri)}."] + (["Computers in the network find it by themselves."] if share else [])):
        _FOUND[0] = 0


def why_not(out):
    if re.search(r"(?i)unable to (connect|open)|not found|timed out|No route|refused|IPP Everywhere|Unable to create PPD", out):
        return "The printer doesn't answer, or it is too old to work without a driver. Is it on? Then try again with \"It is older\"."
    return None


def open_up(ui):
    """Steps that let the network print on this server."""
    ok, out = look(ui, "cupsctl", root=True)
    first = [] if "_share_printers=1" in out else [Run("cupsctl --share-printers" + AGAIN, undo="cupsctl --no-share-printers" + AGAIN, show="cupsctl --share-printers   (CUPS restarts, that can take a minute)", timeout=200)]
    return first + ([Run("systemctl enable -q --now avahi-daemon", fine=True)] if system.unit_exists("avahi-daemon") else []) + router.allow(ui, "allow 631/tcp", "allow 5353/udp")


@action("printer.share")
@guided("Share a printer in the network", "Which printer")
def share(ui, w, target=None, **said):
    if not here(ui):
        return
    p = pick(ui, w, said.get("name") or target)
    ok, out = look(ui, "lpoptions", "-p", p["name"])
    on = "printer-is-shared=true" in out
    want = not on
    line = f"lpadmin -p {q(p['name'])} -o printer-is-shared="
    if want:
        carry_out(ui, f"Let the whole network print on {p['name']}?", [Run(line + "true", undo=line + "false"), *open_up(ui)], f"Other computers can print on {p['name']} now. Most find it by themselves.",
                  ["Windows, Mac, Linux and phones can use it, without a driver of their own.", f"If one doesn't find it, its address is ipp://{address(ui)}/printers/{p['name']}"])
    else:
        carry_out(ui, f"Stop sharing {p['name']}?", [Run(line + "false", undo=line + "true")], f"Only this server prints on {p['name']} now.")


def address(ui):
    return next((a["local"] for c in network.cards(ui) for a in c.get("addr_info", []) if a.get("family") == "inet" and a.get("scope") == "global"), "this-server")


@action("printer.test")
@guided("Print a test page", "Which printer")
def test(ui, w, target=None, **said):
    if not here(ui):
        return
    p = pick(ui, w, said.get("name") or target)
    page = next((f for f in ("/usr/share/cups/data/default-testpage.pdf", "/usr/share/cups/data/testprint") if os.path.exists(f)), "/etc/hostname")
    carry_out(ui, f"Print a test page on {p['name']}?", [Run(["lp", "-d", p["name"], "-t", "Test page", page], root=False)], f"The test page is on its way to {p['name']}. Nothing comes out? Type: why doesn't it print")


@action("printer.print")
@guided("Print a file", "Which file", "Which printer", "Copies")
def print_(ui, w, target=None, **said):
    if not here(ui):
        return
    path = w.path("Which file", "Which file? PDF, pictures and plain text work.", "file", given=said.get("path") or target)
    rows = printers(ui)
    p = pick(ui, w, said.get("name") or (next((r["name"] for r in rows if r["default"]), None) if len(rows) == 1 else None), rows=rows)
    n = w.ask("Copies", "How many times?", "1", check=lambda t: None if re.fullmatch(r"[1-9]\d{0,2}", t) else "A number, please.")
    if re.search(r"\.(docx?|xlsx?|odt|ods|pptx?)$", path, re.I):
        ui.say("Save that as PDF first. A printer can't read files of office programs.", bad=True)
        return
    carry_out(ui, f"Print {os.path.basename(path)} on {p['name']}?", [Run(["lp", "-d", p["name"], "-n", n, path], root=False)], f"{os.path.basename(path)} is on its way to {p['name']}.")


def jobs(ui):
    """[(number, printer, who, size, when)]"""
    ok, out = look(ui, "lpstat", "-o", timeout=20)
    return [(m.group(2), m.group(1), m.group(3), system.gigabytes(int(m.group(4))), m.group(5)) for m in re.finditer(r"(?m)^(\S+)-(\d+) +(\S+) +(\d+) +(.*)$", out)]


@action("printer.queue")
def queue(ui, target=None):
    if not here(ui):
        return
    rows = jobs(ui)
    ui.page("Waiting to be printed", table(rows, ["Job", "Printer", "Who", "Size", "Since"], of=lambda r: Thing("printjob", r[0], printer=r[1])) or "Nothing waits. Everything was printed.")


@action("printer.cancel")
@guided("Delete a print job", "Which job")
def cancel(ui, w, target=None, **said):
    if not here(ui):
        return
    rows = jobs(ui)
    which = w.pick("Which job", ([(None, f"All {len(rows)} jobs")] if len(rows) > 1 else []) + list(zip([r[0] for r in rows], lines_of([(f"job {r[0]}", *r[1:]) for r in rows]))), given=target, empty="Nothing waits to be printed.")
    carry_out(ui, "Delete all waiting jobs?" if which is None else f"Delete job {which}?", [Run("cancel -a" if which is None else ["cancel", which]), Run(GONE % ("." if which is None else f"-{which} "), show="(wait until the printer let go of it)", fine=True)], "They won't be printed." if which is None else f"Job {which} won't be printed.", ["To print them, somebody has to send them again."])


@action("printer.toggle")
@guided("Pause a printer, or let it go on", "Which printer")
def toggle(ui, w, target=None, **said):
    if not here(ui):
        return
    p, words = pick(ui, w, said.get("name") or target), getattr(ui, "typed", "").lower()
    want = True if re.search(r"\b(resume|start|go on|enable|continue)", words) else False if re.search(r"\b(pause|stop|disable)", words) else not p["on"]
    if want == p["on"]:
        ui.say(f"{p['name']} is {'on' if want else 'paused'} already.")
        return
    line = {True: f"cupsenable {q(p['name'])}", False: f"cupsdisable {q(p['name'])}"}
    carry_out(ui, f"{'Let' if want else 'Pause'} {p['name']}{' go on' if want else ''}?", [Run(line[want], undo=line[not want])], f"{p['name']} {'prints again' if want else 'is paused. New jobs wait'}.")


@action("printer.why")
@guided("Why doesn't it print?", "Which printer")
def why(ui, w, target=None, **said):
    if not here(ui):
        return
    p = pick(ui, w, said.get("name") or target)
    out = []
    if system.is_active("cups") != "active":
        out.append("The print service (cups) is off. Type: start cups")
    if not p["on"]:
        out.append(f"The printer is stopped{': ' + p['why'] if p['why'] else ''}. When it is fine again, type: resume printer {p['name']}")
    if not p["takes"]:
        out.append(f"It takes no jobs. This command changes that: sudo cupsaccept {p['name']}")
    m = re.match(r"(\w+)://([^/:?]+)(?::(\d+))?", p["uri"])
    if m and m.group(1) in ("ipp", "ipps", "socket", "lpd", "http"):
        port = m.group(3) or {"socket": "9100", "lpd": "515"}.get(m.group(1), "631")
        ok, _ = look(ui, "timeout", "5", "bash", "-c", 'exec 3<>"/dev/tcp/$0/$1"', m.group(2), port)
        out.append(f"The printer {'answers' if ok else 'DOES NOT answer'} at {m.group(2)}, port {port}." + ("" if ok else " Is it on, and in the same network? Did its address change?"))
    ok, log = look(ui, "journalctl", "-u", "cups", "-n", "200", "-o", "cat", "--no-pager", root=True)
    ok, text = look(ui, "grep", "-E", "^[EW] ", "/var/log/cups/error_log", root=True)
    last = [re.sub(r"^[EW] \[(\S+) (\S+) [^\]]*\] ", "", ln) for ln in text.splitlines()][-8:]
    ui.page(f"Why doesn't {p['name']} print?", "\n".join(out or ["I see nothing wrong. Is paper in it?"]) + (("\n\n## The last messages\n\n" + "\n".join(last)) if last else ""))


@action("printer.default")
@guided("The usual printer", "Which printer")
def default(ui, w, target=None, **said):
    if not here(ui):
        return
    rows = printers(ui)
    p, old = pick(ui, w, said.get("name") or target, rows=rows), next((r["name"] for r in rows if r["default"]), None)
    if p["default"]:
        ui.say(f"{p['name']} is the usual printer already.")
        return
    carry_out(ui, f"Make {p['name']} the usual printer?", [Run(["lpadmin", "-d", p["name"]], undo=f"lpadmin -d {q(old)}" if old else None)], f"{p['name']} is the usual printer now.")


@action("printer.options")
@guided("Paper and two sides", "Which printer", "Paper", "Two sides", "Colour")
def options(ui, w, target=None, **said):
    if not here(ui):
        return
    p = pick(ui, w, said.get("name") or target)
    ok, out = look(ui, "lpoptions", "-p", p["name"], "-l")
    can = {m.group(1): m.group(2).split() for m in re.finditer(r"(?m)^(\w+)/[^:]*: (.*)$", out)}

    def now(key):
        return next((v[1:] for v in can.get(key, []) if v.startswith("*")), "")

    def has(key):
        return [v.lstrip("*") for v in can.get(key, [])]
    new = {}
    papers = [(v, dict(PAPERS).get(v, v) + ("   (as now)" if v == now("PageSize") else "")) for v in sorted(has("PageSize"), key=lambda v: (v not in dict(PAPERS), v)) if v in dict(PAPERS)] or [(v, v) for v in has("PageSize")[:20]]
    if papers:
        new["PageSize"] = w.pick("Paper", papers)
    if len(has("Duplex")) > 1:
        words = {"None": "One side", "DuplexNoTumble": "Both sides, turned like a book", "DuplexTumble": "Both sides, turned like a calendar"}
        new["Duplex"] = w.pick("Two sides", [(v, words.get(v, v) + ("   (as now)" if v == now("Duplex") else "")) for v in has("Duplex")])
    if len(has("ColorModel")) > 1:
        words = {"RGB": "Colour", "Gray": "Black and white", "FastGray": "Black and white, quick", "DeviceGray": "Black and white", "CMYK": "Colour (CMYK)"}
        new["ColorModel"] = w.pick("Colour", [(v, words.get(v, v) + ("   (as now)" if v == now("ColorModel") else "")) for v in has("ColorModel")])
    change = {k: v for k, v in new.items() if v != now(k)}
    if not change:
        ui.say("Nothing was changed.")
        return
    line = "lpadmin -p " + q(p["name"]) + "".join(f" -o {q(k + '=' + '%s')}" for k in change)
    carry_out(ui, f"Change how {p['name']} prints?", [Run(line % tuple(change.values()), undo=line % tuple(now(k) for k in change))], f"{p['name']} prints like that from now on.")


@action("printer.remove")
@guided("Remove a printer", "Which printer")
def remove(ui, w, target=None, **said):
    if not here(ui):
        return
    p = pick(ui, w, said.get("name") or target)
    model = f"/etc/cups/ppd/{p['name']}.ppd"
    back = f"lpadmin -p {q(p['name'])} -E -v {q(p['uri'])} " + (f"-P {q(model + '.jpp')}" if os.path.exists(model) else "-m everywhere") + (f" && lpadmin -d {q(p['name'])}" if p["default"] else "")
    carry_out(ui, f"Remove the printer {p['name']}?", ([Run(f"cp -p {q(model)} {q(model + '.jpp')}")] if os.path.exists(model) else []) + [Run(["lpadmin", "-x", p["name"]], undo=back)], f"The printer {p['name']} is gone.", [f"{system.many(p['jobs'], 'job')} waiting there are deleted."] if p["jobs"] else [])


