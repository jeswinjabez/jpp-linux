"""More about people: a code from the phone at login, login only at certain hours, how much memory and processor a person
may use, recording what is typed, and environment variables."""
import json
import os
import pwd
import re
import time

from . import folders, places, system
from .steps import folder, group_gone, Put, Run, action, carry_out, guided, is_number, lines_of, look, need, q, read, table
from .things import Thing

SSHD = "/etc/ssh/sshd_config.d"
PAM = "/etc/pam.d/sshd"


def people():
    return [p for p in pwd.getpwall() if 1000 <= p.pw_uid < 60000]


def who(ui, w, given, empty="There is nobody here.", among=None, name="Who", every=False):
    rows = [p.pw_name for p in people() if among is None or p.pw_name in among]
    return w.pick(name, [(n, n) for n in rows] + ([("", "Everybody")] if every else []), given=given, empty=empty)


# ---------- a code from the phone ----------

LINE = "auth required pam_google_authenticator.so nullok   # j++: a code from the phone"
KBD = "# Written by j++: login asks for the password and then for the code\nKbdInteractiveAuthentication yes\nUsePAM yes\n"


def with_codes(ui):
    ok, out = look(ui, "sh", "-c", "for h in $(getent passwd | awk -F: '$3>=1000 && $3<60000 || $3==0 {print $1\":\"$6}'); do [ -s \"${h#*:}/.google_authenticator\" ] && echo \"${h%%:*}\"; done; true", root=True)
    return out.split()


def is_on(ui):
    return "pam_google_authenticator" in (read(ui, PAM) or "")


@action("twostep.list")
def twostep_list(ui, target=None):
    if not is_on(ui):
        ui.say("Nobody needs a second step yet. Type: turn on two-step login")
        return
    has = with_codes(ui)
    ui.page("Two-step login", table([(p.pw_name, "password and code" if p.pw_name in has else "only the password") for p in people()], ["Person", "Login"], of=[Thing("person", p.pw_name, about="twostep") for p in people()]) + "\n\nA login with a key asks for no code: the key is something that only this person has.")


@action("twostep.on")
@guided("Two-step login", "Who")
def twostep_on(ui, w, target=None, **said):
    has = with_codes(ui)
    name = who(ui, w, said.get("person") or target or (system.me() if system.me() != "root" else None))
    if name in has and w.pick("What now", [("new", "Make a new code. The old one on the phone doesn't work any more"), ("off", "Turn it off for this person")]) == "off":
        off(ui, name)
        return
    if not need(ui, "libpam-google-authenticator qrencode", "It checks the codes that an app on the phone shows.", "google-authenticator", lean=True):
        return
    p = pwd.getpwnam(name)
    file = f"{p.pw_dir}/.google_authenticator"
    plan = [Run(f"runuser -u {name} -- google-authenticator -t -d -f -r 3 -R 30 -w 3 -Q none -C >/dev/null", undo=f"rm -f {q(file)}" if name not in has else None, show=f"(as {name}) google-authenticator --time-based   (makes the secret)")]
    first = not is_on(ui)
    if first:
        text = read(ui, PAM) or ""
        plan += [Put(PAM, re.sub(r"(?m)^(@include common-auth.*)$", rf"\1\n{LINE}", text, count=1)), Put(f"{SSHD}/40-jpp-twostep.conf", KBD, "644"), Run("sshd -t"), Run("systemctl reload ssh", undo="systemctl reload ssh")]
    if not carry_out(ui, f"Ask {name} for a code from the phone at login?", plan, f"{name} needs a code from the phone now, besides the password.",
                     ["Others log in as before, until you turn it on for them too.", "A login with a key asks for no code.", "Keep this window open, and try a second login first."]):
        return
    text = read(ui, file) or ""
    if not text:
        ok, text = look(ui, "cat", file, root=True)
    secret = text.split("\n")[0]
    host = system.run(["hostname"])[1].strip()
    ok, code = look(ui, "qrencode", "-t", "UTF8", "-m", "2", "-l", "L", data=f"otpauth://totp/{name}@{host}?secret={secret}&issuer={host}")
    spare = re.findall(r"(?m)^(\d{8})$", text)
    ui.page(f"The code for {name}", f"Scan this with an app like Aegis, Google Authenticator or Microsoft Authenticator:\n\n{code}\nOr type this into the app: {secret}\n\nWithout the phone, each of these works once. Write them down:\n\n   {'  '.join(spare)}")


ASKS = f"{SSHD}/40-jpp-twostep.conf"


def off(ui, name):
    p = pwd.getpwnam(name)
    file = f"{p.pw_dir}/.google_authenticator"
    plan = [Run(f"mv {q(file)} {q(file + '.off')}", undo=f"mv {q(file + '.off')} {q(file)}")]
    if with_codes(ui) == [name]:
        plan += [Put(PAM, "".join(ln for ln in (read(ui, PAM) or "").splitlines(True) if "pam_google_authenticator" not in ln)), Run(f"[ ! -e {ASKS} ] || mv -f {ASKS} {ASKS}.off", undo=f"[ ! -e {ASKS}.off ] || mv -f {ASKS}.off {ASKS}", show=f"mv {ASKS} {ASKS}.off"), Run("systemctl reload ssh", undo="systemctl reload ssh")]
    carry_out(ui, f"Ask {name} for no code any more?", plan, f"{name} logs in with only the password again.")


@action("twostep.off")
@guided("Turn off two-step login", "Who")
def twostep_off(ui, w, target=None, **said):
    off(ui, who(ui, w, said.get("person") or target, "Nobody needs a second step.", with_codes(ui)))


# ---------- login only at certain hours ----------

TIME, HOURS = "/etc/security/time.conf", "account required pam_time.so   # j++: login only at certain hours"
DAYS = [("Wk", "Monday to Friday"), ("Al", "Every day"), ("Wd", "Saturday and Sunday")]
MINE = re.compile(r"(?m)^sshd\|login;\*;(\S+);(\w\w)(\d{4})-(\d{4})   # j\+\+$")


@action("hours.set")
@guided("Login only at certain hours", "Who", "Days", "From", "Until")
def hours(ui, w, target=None, **said):
    text = read(ui, TIME) or ""
    now = {m.group(1): m for m in MINE.finditer(text)}
    name = who(ui, w, said.get("person") or target)
    day = w.pick("Days", DAYS + ([("", "Always again. No limit any more")] if name in now else []))
    new = "".join(ln + "\n" for ln in text.splitlines() if not re.match(rf"sshd\|login;\*;{re.escape(name)};.*# j\+\+$", ln))
    if day:
        clock = lambda t: None if re.fullmatch(r"([01]?\d|2[0-3]):?[0-5]\d", t) else "A time like 8:00"  # noqa: E731
        a = w.ask("From", "From when?", "8:00", check=clock)
        b = w.ask("Until", "Until when?", "18:00", check=clock)
        span = "-".join(t.replace(":", "").zfill(4) for t in (a, b))
        new += f"sshd|login;*;{name};{day}{span}   # j++\n"
    plan = [Put(TIME, new, "644")]
    for f in (PAM, "/etc/pam.d/login"):
        pam = read(ui, f) or ""
        if pam and "pam_time.so" not in re.sub(r"(?m)^\s*#.*$", "", pam):
            plan.append(Put(f, re.sub(r"(?m)^(@include common-account.*)$", rf"{HOURS}\n\1", pam, count=1)))
    if name == system.me() and day and not ui.sure("This is your own login. Really limit it?", [f"Outside {a} to {b}, you can't log in yourself."], 1):
        return
    carry_out(ui, f"Let {name} log in only {dict(DAYS)[day].lower()} from {a} to {b}?" if day else f"Let {name} log in at any time?", plan, f"{name} can log in {dict(DAYS)[day].lower() + f' from {a} to {b}' if day else 'at any time'}.", ["Somebody who is logged in already isn't thrown out at the end."] if day else [])


@action("hours.list")
def hours_list(ui, target=None):
    rows = [(m.group(1), dict(DAYS).get(m.group(2), m.group(2)), f"{m.group(3)[:2]}:{m.group(3)[2:]} to {m.group(4)[:2]}:{m.group(4)[2:]}") for m in MINE.finditer(read(ui, TIME) or "")]
    ui.page("Login hours", table(rows, ["Person", "Days", "Hours"], of=[Thing("person", r[0], about="hours") for r in rows]) + "\n\nEverybody else can log in at any time." if rows else "Everybody can log in at any time. Type: login hours of a person")


# ---------- how much a person may use ----------

def slice_file(uid):
    return f"/etc/systemd/system/user-{uid}.slice.d/50-jpp.conf"


def limits_of(ui, uid):
    return dict(re.findall(r"(?m)^(MemoryMax|CPUQuota|TasksMax)=(.+)$", read(ui, slice_file(uid)) or ""))


@action("limits.list")
def limits_list(ui, target=None):
    rows, all_ = [], list(people())
    for p, v in zip(all_, system.show_units([f"user-{p.pw_uid}.slice" for p in all_], "MemoryCurrent", "TasksCurrent")):
        mem = int(v["MemoryCurrent"]) if v.get("MemoryCurrent", "").isdigit() else 0
        have = limits_of(ui, p.pw_uid)
        rows.append((p.pw_name, system.gigabytes(mem) if mem else "-", v.get("TasksCurrent", "-") if v.get("TasksCurrent", "").isdigit() else "-", "; ".join(f"{t} {have[k]}" for k, t in (("MemoryMax", "memory"), ("CPUQuota", "processor"), ("TasksMax", "programs")) if k in have) or "no limit"))
    ui.page("What each person uses, and may use", table(rows, ["Person", "Memory", "Programs", "Limit"], of=[Thing("person", r[0], about="limits") for r in rows]))


@action("limits.set")
@guided("Limit what a person may use", "Who", "Memory", "Processor", "Programs")
def limits(ui, w, target=None, **said):
    name = who(ui, w, said.get("person") or target)
    uid = pwd.getpwnam(name).pw_uid
    if uid == 0:
        ui.say("Root can't be limited. That would break the server.", bad=True)
        return
    now = limits_of(ui, uid)
    total = int(re.search(r"MemTotal:\s+(\d+)", open("/proc/meminfo").read()).group(1)) // 1024
    size = lambda t: None if t == "0" or re.fullmatch(r"\d+(\.\d+)?\s*[MG]B?", t, re.I) else "Like 2G or 500M, or 0 for no limit"  # noqa: E731
    mem = w.ask("Memory", f"How much memory? Like 2G. 0 means no limit. This server has {total} MB.", now.get("MemoryMax", "0"), given=said.get("size"), check=size)
    cpus = os.cpu_count() or 1
    cpu = w.ask("Processor", f"How much of the processor, in percent? 100 is one core, this server has {cpus}. 0 means no limit.", now.get("CPUQuota", "0").rstrip("%"), check=is_number(0, cpus * 100))
    tasks = w.ask("Programs", "How many programs at the same time? 0 means no limit.", now.get("TasksMax", "0"), check=is_number(0, 100000))
    new = {}
    if mem != "0":
        new["MemoryMax"] = re.sub(r"\s|B", "", mem.upper())
    if cpu != "0":
        new["CPUQuota"] = cpu + "%"
    if tasks != "0":
        new["TasksMax"] = str(max(10, int(tasks)))
    file = slice_file(uid)
    again = "systemctl daemon-reload"
    if new:
        text = f"# Written by j++: limits for {name}\n[Slice]\n" + "".join(f"{k}={v}\n" for k, v in new.items())
        carry_out(ui, f"Limit what {name} may use?", [Put(file, text, "644"), Run(again, undo=again)], f"{name} has limits now: {', '.join(new.values())}.", ["It counts for everything this person runs, also what runs already.", "When the memory is full, one of this person's programs is ended. The rest of the server isn't touched."] if "MemoryMax" in new else ["It counts for everything this person runs, also what runs already."])
    elif now:
        carry_out(ui, f"Take the limits of {name} away?", [Run(f"mv {file} {file}.off", undo=f"mv {file}.off {file}"), Run(again, undo=again)], f"{name} has no limits any more.")
    else:
        ui.say(f"{name} has no limits. Nothing was changed.")


# ---------- recording ----------

GROUP, STORE, KEEP = "jpp-recorded", "/var/log/sessions", 90
MATCH = f"# Written by j++: what these people do is recorded\nMatch Group {GROUP}\n    ForceCommand /usr/bin/python3 -I /usr/lib/jpp/jpp/record.py\nMatch all\n"
SOCKET = "[Unit]\nDescription=Takes the recordings of sessions (j++)\n\n[Socket]\nListenStream=/run/jpp-record.sock\nSocketMode=0666\nAccept=yes\nMaxConnections=500\n\n[Install]\nWantedBy=sockets.target\n"
TAKER = f"[Unit]\nDescription=One recorded session (j++)\n\n[Service]\nStandardInput=socket\nStandardOutput=journal\nUMask=0077\nExecStart=/bin/sh -c 'i=%i; n=$$(getent passwd $${{i##*-}} | cut -d: -f1 | tr / _); mkdir -p {STORE} && exec cat > {STORE}/$$(date +%%Y%%m%%d-%%H%%M%%S)-%i-$$n.cast'\nNoNewPrivileges=yes\nProtectHome=yes\nPrivateNetwork=yes\nLimitFSIZE=2G\n"


def recorded():
    import grp
    try:
        return sorted(grp.getgrnam(GROUP).gr_mem)
    except KeyError:
        return []


@action("record.on")
@guided("Record what somebody types", "Who")
def record_on(ui, w, target=None, **said):
    done = set(recorded())
    name = who(ui, w, said.get("person") or target, among=[p.pw_name for p in people() if p.pw_name not in done], empty="Everybody is recorded already.")
    files = {"/etc/systemd/system/jpp-record.socket": SOCKET, "/etc/systemd/system/jpp-record@.service": TAKER, f"{SSHD}/60-jpp-record.conf": MATCH,
             "/etc/tmpfiles.d/jpp-record.conf": f"# Written by j++: recordings are deleted after {KEEP} days\nd {STORE} 0700 root root {KEEP}d\n"}
    plan = [Run(f"getent group {GROUP} >/dev/null || groupadd --system {GROUP}", undo=group_gone(GROUP)), *(Put(f, t, "644") for f, t in files.items() if read(ui, f) != t)]
    plan += [folder(STORE, "700"), Run("systemctl daemon-reload && systemctl enable -q --now jpp-record.socket", undo=None if system.is_active("jpp-record.socket") == "active" else "systemctl disable -q --now jpp-record.socket"), Run("sshd -t"), Run("systemctl reload ssh", undo="systemctl reload ssh"), Run(f"usermod -aG {GROUP} {name}", undo=f"gpasswd -d {name} {GROUP}")]
    carry_out(ui, f"Record what {name} does over SSH?", plan, f"From the next login on, everything {name} sees and types on the screen is recorded.",
              ["At login, a line says so. In many countries people must know when they are recorded.", "Passwords aren't in it, because they don't show on the screen.", f"The recordings are in {STORE}, only root can read them, and they are deleted after {KEEP} days."])


@action("record.off")
@guided("Stop recording somebody", "Who")
def record_off(ui, w, target=None, **said):
    name = who(ui, w, said.get("person") or target, "Nobody is recorded.", recorded())
    carry_out(ui, f"Record {name} no longer?", [Run(f"gpasswd -d {name} {GROUP}", undo=f"usermod -aG {GROUP} {name}")], f"{name} isn't recorded any more. The recordings stay for {KEEP} days.")


def whose(file):
    """Who was recorded: DATE-TIME-N-PROCESS-NUMBER-NAME.cast. The number says the kernel, not the recording. The name was written
    down that day, because Linux gives the number of a deleted account to the next new one. (Before 1.0 there was only the number.)"""
    m = re.match(r"\d+-\d+-\d+-\d+-(\d+)(?:-(.*))?\.cast$", file)
    if not m or m.group(2):
        return m.group(2) if m else "?"
    try:
        return pwd.getpwuid(int(m.group(1))).pw_name
    except KeyError:
        return m.group(1)


def casts(ui):
    """[(file, person, when, minutes, size)]"""
    ok, out = look(ui, "sh", "-c", f"cd {STORE} 2>/dev/null && for f in $(ls -1r *.cast 2>/dev/null | head -300); do printf '%s\\t%s\\t%s\\t' \"$f\" \"$(stat -c %s \"$f\")\" \"$(tail -n 1 \"$f\" | cut -c1-20)\"; head -n 1 \"$f\"; done", root=True, timeout=60)
    rows = []
    for ln in out.splitlines():
        c = ln.split("\t", 3)
        try:
            head = json.loads(c[3])
        except (IndexError, ValueError):
            continue
        last = re.match(r"\[([\d.]+)", c[2])
        rows.append((c[0], whose(c[0]), head.get("timestamp", 0), float(last.group(1)) if last else 0, int(c[1]), head.get("title", "")))
    return rows


@action("record.list")
def record_list(ui, target=None):
    rows = casts(ui)
    if rows:
        folders.listed(ui, places.Saved("Recorded sessions", lambda ui: [folders.Tile(f, "live", size, path=f"{STORE}/{f}", note=f"{time.strftime('%d %b %H:%M', time.localtime(t))}   {int(s // 60)}:{int(s % 60):02d} long", more=f"{n}: {what}" if what else n,
                                                                                      thing=Thing("recording", f, person=n)) for f, n, t, s, size, what in casts(ui)], "Nothing is recorded yet.", ("People and access", "Limits and sessions"), where=STORE, wide=34,
                                        says=lambda tiles: f"Recorded: {', '.join(recorded())}" if recorded() else "Nobody is recorded now"))
        return
    text = table([(time.strftime("%d %b %H:%M", time.localtime(t)), n, f"{int(s // 60)}:{int(s % 60):02d}", system.gigabytes(size), what[:40]) for _, n, t, s, size, what in rows], ["When", "Who", "Long", "", ""], of=[Thing("recording", r[0], person=r[1]) for r in rows])
    now = recorded()
    ui.page("Recorded sessions", (f"Recorded: {', '.join(now)}\n\n" if now else "Nobody is recorded. Type: record a person\n\n") + (text or ("" if not now else "Nothing yet. It starts with the next login.")))


@action("record.play")
@guided("Play a recorded session", "Which one", "How")
def play(ui, w, target=None, **said):
    rows = casts(ui)
    name = w.pick("Which one", list(zip([r[0] for r in rows], lines_of([(time.strftime("%d %b %H:%M", time.localtime(r[2])), r[1], f"{int(r[3] // 60)}:{int(r[3] % 60):02d}", r[5][:40]) for r in rows]))), given=target, empty="Nothing is recorded yet.")
    how = w.pick("How", [("text", "As text, to read and search"), ("1", "Like a film, breaks shortened"), ("4", "Like a film, four times as fast")])
    if how != "text":
        ui.interactive(f"python3 -I /usr/lib/jpp/jpp/record.py --play {q(f'{STORE}/{name}')} {how}", root=True, note="Ctrl+C stops it.")
        return
    ok, out = look(ui, "cat", f"{STORE}/{name}", root=True, timeout=60)
    ui.page("Recorded session", as_text(out) or "It is empty.")


def as_text(cast):
    """What was on the screen, without colours and moves."""
    out = []
    for ln in cast.splitlines()[1:]:
        try:
            _, kind, text = json.loads(ln)
        except ValueError:
            continue
        if kind == "o":
            out.append(text)
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Z0-9]|\x1b[=>78DEHMc]", "", "".join(out)).replace("\r\n", "\n")
    lines = []
    for ln in text.split("\n"):
        while re.search(r"[^\x08]\x08", ln):
            ln = re.sub(r"[^\x08]\x08(?: \x08)?", "", ln, count=1)
        lines.append(re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", ln.split("\r")[-1] if ln.endswith("\r") is False and "\r" in ln and ln.split("\r")[-1] else ln))
    return "\n".join(lines).strip()


# ---------- environment variables ----------

ENV = "/etc/environment"


def everybody(ui):
    out = {}
    for ln in (read(ui, ENV) or "").splitlines():
        m = re.match(r"\s*(?:export\s+)?([A-Za-z_]\w*)=(.*)$", ln)
        if m:
            out[m.group(1)] = m.group(2).strip("\"'")
    return out


def of_services(ui):
    """{service: {name: value}} that j++ set."""
    import glob
    out = {}
    for f in glob.glob("/etc/systemd/system/*.service.d/60-jpp-env.conf"):
        out[f.split("/")[-2][:-10]] = dict(re.findall(r'(?m)^Environment="([A-Za-z_]\w*)=(.*)"$', read(ui, f) or ""))
    return out


@action("env.list")
def env_list(ui, target=None):
    rows = [("everybody", k, v) for k, v in everybody(ui).items()] + [(s, k, hidden(k, v)) for s, d in of_services(ui).items() for k, v in d.items()]
    ui.page("Environment variables", table(rows, ["For", "Name", "Value"], of=[Thing("envvar", r[1], whose=r[0]) for r in rows]) or "None are set. Type: set an environment variable")


def hidden(name, value):
    return "(hidden)" if re.search(r"PASS|SECRET|TOKEN|KEY", name, re.I) else value


@action("env.set")
@guided("Set an environment variable", "For whom", "Name", "Value")
def env_set(ui, w, target=None, **said):
    whose = w.pick("For whom", [("all", "Everybody who logs in"), ("service", "One service, like nginx")], given="service" if said.get("service") else "all" if said.get("everybody") else None)
    service = w.ask("Service", "Which service?", given=said.get("service"), check=lambda t: None if system.unit_exists(t) else f"There is no service {t}.") if whose == "service" else ""
    name = w.ask("Name", "Its name, like LANG or HTTP_PROXY:", given=said.get("name") if re.fullmatch(r"[A-Za-z_]\w*", said.get("name") or "") else None, check=lambda t: None if re.fullmatch(r"[A-Za-z_]\w*", t) else "Letters, digits and _, not starting with a digit.")
    old = (of_services(ui).get(service, {}) if service else everybody(ui)).get(name)
    value = w.ask("Value", f"Its value{f' (now: {hidden(name, old)})' if old is not None else ''}:", check=lambda t: "Without quotes, please." if '"' in t or "\n" in t else None)
    if service:
        f = f"/etc/systemd/system/{service}.service.d/60-jpp-env.conf"
        have = {**of_services(ui).get(service, {}), name: value}
        safe = lambda v: v.replace("%", "%%")  # noqa: E731
        text = "# Written by j++\n[Service]\n" + "".join(f'Environment="{k}={v if k != name else safe(v)}"\n' for k, v in have.items())
        carry_out(ui, f"Set {name} for {service}?", [Put(f, text, "600", secret=any(hidden(k, "") for k in have)), Run("systemctl daemon-reload", undo="systemctl daemon-reload"), Run(f"systemctl try-restart {service}", undo=f"systemctl try-restart {service}")], f"{service} has {name} now.", [f"{service} restarts for this."])
        return
    text = read(ui, ENV) or ""
    line = f'{name}="{value}"' if re.search(r"[\s#']", value) else f"{name}={value}"
    new = re.sub(rf"(?m)^\s*(?:export\s+)?{name}=.*$", lambda m: line, text) if old is not None else text.rstrip("\n") + ("\n" if text.strip() else "") + line + "\n"
    carry_out(ui, f"Set {name} for everybody?", [Put(ENV, new, "644")], f"{name} is set. It counts from the next login on.", ["Services don't get it. For those, choose \"One service\"."])


@action("env.remove")
@guided("Remove an environment variable", "Which one")
def env_remove(ui, w, target=None, **said):
    rows = [("", k) for k in everybody(ui) if k != "PATH"] + [(s, k) for s, d in of_services(ui).items() for k in d]
    s, name = w.pick("Which one", [((s, k), f"{k}   {s or 'everybody'}") for s, k in rows], given=next((r for r in rows if r[1] == (said.get("name") or target)), None), empty="None are set.")
    if s:
        f = f"/etc/systemd/system/{s}.service.d/60-jpp-env.conf"
        plan = [Put(f, "".join(ln for ln in (read(ui, f) or "").splitlines(True) if not ln.startswith(f'Environment="{name}=')), "600", secret=any(hidden(k, "") for k in of_services(ui).get(s, {}))), Run("systemctl daemon-reload", undo="systemctl daemon-reload"), Run(f"systemctl try-restart {s}", undo=f"systemctl try-restart {s}")]
    else:
        plan = [Put(ENV, "".join(ln for ln in (read(ui, ENV) or "").splitlines(True) if not re.match(rf"\s*(?:export\s+)?{name}=", ln)), "644")]
    carry_out(ui, f"Remove {name}?", plan, f"{name} is gone" + (f" for {s}." if s else ". It counts from the next login on."))
