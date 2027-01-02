"""More for the firewall: what this server may send out, and whole countries."""
import ipaddress
import json
import os
import re
import urllib.request

from . import match, system
from .security import SERVICES, firewall, fw_on, fw_rules, is_door, note_off
from .steps import Put, Run, action, carry_out, guided, is_address, look, need, q, read, table
from .things import Thing
from .units import UNITS, tell, timed, untimed

NEEDED = [("53", "names (DNS)"), ("67/udp", "the network address"), ("80,443/tcp", "updates and websites"), ("123/udp", "the clock"), ("22/tcp", "logging in to other servers")]
MAIL = ("25,465,587/tcp", "sending mail")


def out_rules(ui):
    return fw_rules(ui, out=True)


def strict(ui):
    ok, out = look(ui, "grep", "^DEFAULT_OUTPUT_POLICY", "/etc/default/ufw", root=True)
    return "DROP" in out or "REJECT" in out


def rule_words(rule):
    verb = "may go out" if rule.startswith("allow") else "is blocked"
    to, port = re.search(r"\bto (\S+)", rule), re.search(r"\bport (\S+)|\bout (\d[\d,:]*)", rule)
    what = f"port {port.group(1) or port.group(2)}" if port else "everything"
    note = re.search(r"comment '(.*)'", rule)
    return f"{what}{' to ' + to.group(1) if to and to.group(1) != 'any' else ''}", verb, note.group(1) if note else ""


@action("fwout.show")
def out_show(ui, target=None):
    if not firewall(ui, False):
        ui.say("There's no firewall on this server yet. Type: turn on the firewall", bad=True)
        return
    rows = out_rules(ui)
    ui.page("What may go out", ("Only what is in this list may go out." if strict(ui) else "Everything may go out" + (", except what is blocked here." if rows else ".")) + "\n\n" + table([rule_words(r) for r in rows], of=[Thing("outrule", r) for r in rows]) +
            ("" if fw_on(ui) else "\n\nThe firewall is off now, so this doesn't count yet."))


@action("fwout.mode")
@guided("What this server may send out", "What may go out", "Mail")
def out_mode(ui, w, target=None, **said):
    firewall(ui)
    now = strict(ui)
    how = w.pick("What may go out", [(k, t) for k, t in ((True, "Only what is needed, and what I allow"), (False, "Everything")) if k != now])
    if not how:
        carry_out(ui, "Let everything out again?", [Run("ufw default allow outgoing", undo="ufw default deny outgoing")], "This server may send everything out again.", ["What you blocked stays blocked."])
        return
    mail = w.yes("Mail", "This server sends mail itself", "It doesn't")
    have = [re.sub(r" comment '.*'", "", r) for r in out_rules(ui)]
    plan = []
    for ports, note in NEEDED + [MAIL] * bool(mail):
        rule = f"allow out {ports}"
        if rule not in have:
            plan.append(Run(f"ufw {rule} comment {q(note)}", undo=f"ufw delete {rule}"))
    plan.append(Run("ufw default deny outgoing", undo="ufw default allow outgoing"))
    carry_out(ui, "Only let out what is needed?", plan, "Only what is in the list may go out. To see it: what may go out", ["A program that somebody sneaked in can't send your files away on other ports, or attack others.", "Open: " + ", ".join(n for _, n in NEEDED + [MAIL] * bool(mail)) + ".",
              "Whoever is logged in stays logged in, and answers always get out. Something doesn't work any more? Type: let something out"] + note_off(ui))


@action("fwout.rule")
@guided("Block or allow something going out", "What to do", "Port", "To whom")
def out_rule(ui, w, target=None, **said):
    firewall(ui)
    words = getattr(ui, "typed", "").lower()
    verb = w.pick("What to do", [("deny", "Block it"), ("allow", "Allow it")], given="allow" if re.search(r"\b(allow|let)\b", words) else "deny" if re.search(r"\b(block|forbid|stop|no)\b", words) else None)
    text = w.ask("Port", "Which port? A number, a name like mail or website, or all:", given=said.get("port"), check=lambda t: None if t.lower() == "all" else is_door(t)).lower()
    to = w.ask("To whom", "To which address or network? Leave it empty for everybody:", given=said.get("ip"), optional=True, blank="everybody", check=lambda t: None if not t else is_address(t))
    if text == "all" and not to:
        ui.say("All ports to everybody: that is a different setting. Type: what may this server send out", bad=True)
        return
    port, kind = ("", "") if text == "all" else SERVICES.get(text) or (text.split("/")[0], text.split("/")[1] if "/" in text else "tcp")
    rule = f"{verb} out {f'proto {kind} ' if kind and to else ''}to {to}{f' port {port}' if port else ''}" if to else f"{verb} out {port}{'/' + kind if kind else ''}"
    if rule in [re.sub(r" comment '.*'", "", r) for r in out_rules(ui)]:
        ui.say("There is a rule like that already.")
        return
    who = os.environ.get("SSH_CONNECTION", "").split()
    if verb == "deny" and to and who and ipaddress.ip_address(who[0].split("%")[0]) in ipaddress.ip_network(to, strict=False) if to and who else False:
        ui.say("That is the computer you are sitting at. You would lock yourself out.", bad=True)
        return
    what = f"{'port ' + port if port else 'everything'}{' to ' + to if to else ''}"
    carry_out(ui, f"{'Block' if verb == 'deny' else 'Allow'} {what} going out?", [Run(f"ufw {'prepend ' if verb == 'deny' else ''}{rule}", undo=f"ufw delete {rule}")], f"{what[0].upper() + what[1:]} {'is blocked' if verb == 'deny' else 'may go out'}.",
              ["Connections that are open now go on until they end."] * (verb == "deny") + note_off(ui))


@action("fwout.remove")
@guided("Remove a rule for what goes out", "Which rule")
def out_remove(ui, w, target=None, **said):
    firewall(ui)
    rules = out_rules(ui)
    rule = w.pick("Which rule", [(r, "  ".join(x for x in rule_words(r) if x)) for r in rules], given=target, empty="There is no rule for what goes out.")
    short = re.sub(r" comment '.*'", "", rule)
    carry_out(ui, "Remove this rule?", [Run(f"ufw delete {short}", undo=f"ufw {'prepend ' if rule.startswith('deny') else ''}{rule}")], "The rule is gone.", ["  ".join(x for x in rule_words(rule) if x)])


# ---------- countries ----------

HOME = "/etc/jpp/countries"
CONF, RULES = f"{HOME}/countries.json", f"{HOME}/rules.nft"
UNIT = "jpp-countries"
FROM = "https://www.ipdeny.com/{}/data/aggregated/{}-aggregated.zone"
NAMES = {"af": "Afghanistan", "al": "Albania", "dz": "Algeria", "ar": "Argentina", "am": "Armenia", "au": "Australia", "at": "Austria", "az": "Azerbaijan", "bd": "Bangladesh", "by": "Belarus", "be": "Belgium", "bo": "Bolivia", "ba": "Bosnia and Herzegovina",
         "br": "Brazil", "bg": "Bulgaria", "kh": "Cambodia", "cm": "Cameroon", "ca": "Canada", "cl": "Chile", "cn": "China", "co": "Colombia", "cr": "Costa Rica", "hr": "Croatia", "cu": "Cuba", "cy": "Cyprus", "cz": "Czechia", "dk": "Denmark", "do": "Dominican Republic",
         "ec": "Ecuador", "eg": "Egypt", "ee": "Estonia", "et": "Ethiopia", "fi": "Finland", "fr": "France", "ge": "Georgia", "de": "Germany", "gh": "Ghana", "gr": "Greece", "hk": "Hong Kong", "hu": "Hungary", "is": "Iceland", "in": "India", "id": "Indonesia",
         "ir": "Iran", "iq": "Iraq", "ie": "Ireland", "il": "Israel", "it": "Italy", "jp": "Japan", "jo": "Jordan", "kz": "Kazakhstan", "ke": "Kenya", "kr": "South Korea", "kp": "North Korea", "kw": "Kuwait", "kg": "Kyrgyzstan", "lv": "Latvia", "lb": "Lebanon", "ly": "Libya",
         "lt": "Lithuania", "lu": "Luxembourg", "my": "Malaysia", "mt": "Malta", "mx": "Mexico", "md": "Moldova", "mn": "Mongolia", "me": "Montenegro", "ma": "Morocco", "mm": "Myanmar", "np": "Nepal", "nl": "Netherlands", "nz": "New Zealand", "ng": "Nigeria",
         "mk": "North Macedonia", "no": "Norway", "om": "Oman", "pk": "Pakistan", "ps": "Palestine", "pa": "Panama", "py": "Paraguay", "pe": "Peru", "ph": "Philippines", "pl": "Poland", "pt": "Portugal", "qa": "Qatar", "ro": "Romania", "ru": "Russia", "sa": "Saudi Arabia",
         "rs": "Serbia", "sg": "Singapore", "sk": "Slovakia", "si": "Slovenia", "za": "South Africa", "es": "Spain", "lk": "Sri Lanka", "sd": "Sudan", "se": "Sweden", "ch": "Switzerland", "sy": "Syria", "tw": "Taiwan", "tj": "Tajikistan", "tz": "Tanzania", "th": "Thailand",
         "tn": "Tunisia", "tr": "Turkey", "tm": "Turkmenistan", "ug": "Uganda", "ua": "Ukraine", "ae": "United Arab Emirates", "gb": "United Kingdom", "us": "United States", "uy": "Uruguay", "uz": "Uzbekistan", "ve": "Venezuela", "vn": "Vietnam", "ye": "Yemen", "zw": "Zimbabwe"}
match.SLOTS["country"] = "|".join(sorted((re.escape(n.lower()) for n in NAMES.values() if " " not in n), key=len, reverse=True)) + "|" + "|".join(n for n in NAMES.values() if " " not in n)
LOCAL4 = "127.0.0.0/8, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 100.64.0.0/10, 169.254.0.0/16"
LOCAL6 = "::1, fe80::/10, fc00::/7, ff00::/8"


def country(text):
    """The two letters of a country, from its name or letters."""
    text = text.strip().lower()
    return text if text in NAMES else {"uk": "gb", "usa": "us", "america": "us", "england": "gb", "holland": "nl", "korea": "kr", "czech republic": "cz"}.get(text) or next((k for k, n in NAMES.items() if n.lower() == text), None)


@system.aside
def ranges(code, old):
    """The address ranges of a country: (IPv4, IPv6). Keeps the old ones when the list can't be fetched."""
    out = []
    for kind, folder in (("4", "ipblocks"), ("6", "ipv6/ipaddresses")):
        url = FROM.format(folder, code)
        good = []
        try:
            with urllib.request.urlopen(url, timeout=30) as f:
                for ln in f.read(20_000_000).decode("ascii", "replace").split():
                    try:
                        net = ipaddress.ip_network(ln)
                        good += [str(net)] if net.version == int(kind) and net.prefixlen > 3 else []
                    except ValueError:
                        pass
        except OSError:
            pass
        out.append(good or old.get(code, {}).get(kind, []))
    return out


def rules_text(conf, lists):
    """What nft loads: one table of its own, next to the firewall."""
    only = conf["mode"] == "only"
    v4 = sorted({r for c in conf["codes"] for r in lists[c]["4"]})
    v6 = sorted({r for c in conf["codes"] for r in lists[c]["6"]})

    def one(name, kind, rows):
        return f"  set {name} {{\n    type {kind}_addr\n    flags interval\n    auto-merge\n" + (f"    elements = {{ {', '.join(rows)} }}\n" if rows else "") + "  }\n"
    verdict = [f"    ip saddr {'!= ' if only else ''}@land4 counter drop", f"    ip6 saddr {'!= ' if only else ''}@land6 counter drop"]
    if only and not v6:
        verdict.pop()
    return ("#!/usr/sbin/nft -f\n# Written by j++. Countries: " + " ".join(conf["codes"]) + "\ntable inet jpp_countries\ndelete table inet jpp_countries\ntable inet jpp_countries {\n" + one("land4", "ipv4", v4) + one("land6", "ipv6", v6) +
            "  chain input {\n    type filter hook input priority -10; policy accept;\n    ct state established,related accept\n    iif lo accept\n"
            f"    ip saddr {{ {LOCAL4} }} accept\n    ip6 saddr {{ {LOCAL6} }} accept\n" + "\n".join(verdict) + "\n  }\n"
            "  chain forward {\n    type filter hook forward priority -10; policy accept;\n    ct state established,related accept\n"
            f"    ip saddr {{ {LOCAL4} }} accept\n    ip6 saddr {{ {LOCAL6} }} accept\n" + "\n".join(verdict) + "\n  }\n}\n")


def background(args):
    """--countries: fetch the lists again, once a week."""
    with open(CONF) as f:
        conf = json.load(f)
    lists = {}
    for c in conf["codes"]:
        lists[c] = dict(zip(("4", "6"), ranges(c, conf.get("lists", {}))))
        if not lists[c]["4"]:
            print(f"There is no list for {c}.")
            raise SystemExit(1)
        print(f"{NAMES.get(c, c)}: {len(lists[c]['4'])} and {len(lists[c]['6'])} ranges")
    conf["lists"] = lists
    fresh = rules_text(conf, lists)
    with open(RULES + ".new", "w") as f:
        f.write(fresh)
    code, out = system.run(["nft", "-c", "-f", RULES + ".new"], timeout=120)
    if code != 0:
        tell("Blocked countries", "The new lists don't work, so the old ones stay: " + out[-300:])
        raise SystemExit(1)
    os.replace(RULES + ".new", RULES)
    with open(CONF, "w") as f:
        json.dump(conf, f)
    code, out = system.run(["nft", "-f", RULES], timeout=120)
    print(out)
    raise SystemExit(code)


def conf_now(ui):
    try:
        return json.loads(read(ui, CONF) or "null")
    except ValueError:
        return None


@action("fwland.show")
def land_show(ui, target=None):
    conf = conf_now(ui)
    if not conf:
        ui.say("No country is blocked. Type: block a country")
        return
    ok, out = look(ui, "nft", "list", "chain", "inet", "jpp_countries", "input", root=True)
    n = sum(int(x) for x in re.findall(r"counter packets (\d+) bytes \d+ drop", out))
    ui.page("Countries", ("Only these countries get in, and your own network:" if conf["mode"] == "only" else "These countries don't get in:") + "\n\n" + table([(NAMES.get(c, c), f"{len(conf['lists'][c]['4']) + len(conf['lists'][c]['6'])} ranges") for c in conf["codes"]],
            of=[Thing("country", c, title=NAMES.get(c, c), only=conf["mode"] == "only") for c in conf["codes"]]) + (f"\n\n{n} tries were turned away since the last start." if ok else "\n\nIt doesn't work right now. Type: update the lists of countries") +
            "\n\nThe lists come from ipdeny.com, once a week. They are good, but not perfect, and somebody can use a server in another country.")


def set_countries(ui, mode, codes, title, done, lines=()):
    here = system.client_ip()
    if not need(ui, "nftables", "nftables turns whole lists of addresses away. ufw goes on as before.", "nft", lean=True):
        return
    old = conf_now(ui) or {}
    lists = {}
    for c in codes:
        ui.say(f"Getting the addresses of {NAMES[c]}…")
        v4, v6 = ranges(c, old.get("lists", {}))
        if not v4:
            ui.say(f"I couldn't get the addresses of {NAMES[c]} from ipdeny.com. Can this server reach it?", bad=True)
            return
        lists[c] = {"4": v4, "6": v6}
    conf = {"mode": mode, "codes": codes, "lists": lists}
    if here:
        me = ipaddress.ip_address(here.split("%")[0])
        inside = any(me in ipaddress.ip_network(r) for c in codes for r in lists[c][str(me.version)])
        if me.is_global and inside == (mode == "block"):
            ui.say(f"Your own address {here} would be blocked, and you couldn't log in again.", bad=True)
            return
    unit = f"# Made with j++.\n[Unit]\nDescription=Countries that don't get in (j++)\nBefore=network-pre.target\nWants=network-pre.target\nDefaultDependencies=no\nAfter=local-fs.target\n\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/usr/sbin/nft -f {RULES}\nExecStop=/usr/sbin/nft delete table inet jpp_countries\n\n[Install]\nWantedBy=multi-user.target\n"
    plan = [Run(f"install -d -m 755 {HOME}"), Put(CONF, json.dumps(conf), "644"), Put(RULES, rules_text(conf, lists), "644"), Run(f"nft -c -f {RULES}", timeout=120), Put(f"{UNITS}/{UNIT}.service", unit, "644"),
            *timed(f"{UNIT}-lists", "Gets the addresses of countries again", "--countries", calendar="Sun *-*-* 04:17"), Run(f"systemctl enable -q {UNIT} && systemctl restart {UNIT}", undo=f"systemctl restart {UNIT} 2>/dev/null || true" if old else f"systemctl disable -q --now {UNIT}", show=f"systemctl enable --now {UNIT}")]
    carry_out(ui, title, plan, done, list(lines))


def ask_countries(w, given=None):
    text = w.ask("Which countries", "Which countries? Names or their two letters, with commas between them, like: china, russia", given=given, check=lambda t: next((f"I don't know the country {x.strip()}. Its two letters work too, like cn." for x in t.split(",") if not country(x)), None) if t.strip() else "At least one.")
    return list(dict.fromkeys(country(x) for x in text.split(",")))


@action("fwland.block")
@guided("Block whole countries", "How", "Which countries")
def land_block(ui, w, target=None, **said):
    words = getattr(ui, "typed", "").lower()
    mode = w.pick("How", [("block", "These don't get in"), ("only", "Only these get in, and my own network")], given="only" if re.search(r"\bonly\b", words) else "block" if re.search(r"\bblock|\bban\b", words) else None)
    said_ones = ", ".join(n for n in NAMES.values() if re.search(rf"\b{n.lower()}\b", words))
    codes = ask_countries(w, target or said_ones or None)
    old = conf_now(ui)
    lines = ["Nobody from there can open a website, log in or try passwords here. This server can still reach out, and gets its answers."] if mode == "block" else ["Everybody else is turned away. Let's Encrypt checks from many countries, so a free certificate can't be renewed then."]
    if old and old["mode"] == mode:
        codes = list(dict.fromkeys(old["codes"] + codes))
    elif old:
        lines.append("What you had set before no longer counts.")
    names = " and ".join(NAMES[c] for c in codes)
    set_countries(ui, mode, codes, f"Block {names}?" if mode == "block" else f"Only let {names} in?", f"{names} {'doesn’t get in any more' if mode == 'block' and len(codes) == 1 else 'don’t get in any more' if mode == 'block' else 'gets in, and nobody else' if len(codes) == 1 else 'get in, and nobody else'}.".replace("’", "'"), lines)


@action("fwland.free")
@guided("Let a country in again", "Which country")
def land_free(ui, w, target=None, **said):
    conf = conf_now(ui)
    if not conf:
        ui.say("No country is blocked.")
        return
    words = getattr(ui, "typed", "").lower()
    code = w.pick("Which country", [(c, NAMES[c]) for c in conf["codes"]] + ([("all", "All of them: no rules for countries any more")] if len(conf["codes"]) > 1 or conf["mode"] == "only" else []), given=target or next((c for c in conf["codes"] if NAMES[c].lower() in words), None))
    left = [c for c in conf["codes"] if c != code]
    if code == "all" or not left:
        plan = [Run(f"systemctl disable -q --now {UNIT}", undo=f"systemctl enable -q --now {UNIT}"), *untimed(f"{UNIT}-lists"), Run(f"mv {CONF} {CONF}.off", undo=f"mv {CONF}.off {CONF}")]
        carry_out(ui, "No rules for countries any more?", plan, "Every country gets in again, as far as the firewall lets it.")
        return
    set_countries(ui, conf["mode"], left, f"Take {NAMES[code]} out?", f"{NAMES[code]} {'gets in again' if conf['mode'] == 'block' else 'no longer gets in'}.")


@action("fwland.update")
def land_update(ui, target=None):
    if not conf_now(ui):
        ui.say("No country is blocked.")
        return
    carry_out(ui, "Get the lists of countries again?", [Run(f"systemctl start {UNIT}-lists.service", timeout=600), Run(f"systemctl restart {UNIT}")], "The lists are fresh.", undoable=False)
