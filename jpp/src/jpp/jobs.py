"""Scheduled jobs. New ones are systemd timers called jpp-job-NAME, with their command in
/etc/jpp/jobs. Jobs from cron and other timers are shown too, and can be run, changed or paused."""
import glob
import os
import pwd
import re
import time

from . import people as folk
from . import system
from .form import kept
from .steps import Put, Run, Stop, action, carry_out, guided, is_name, is_number, lines_of, look, menu, q, read
from .things import Thing

HOME = "/etc/jpp/jobs"
UNITS = "/etc/systemd/system"
RELOAD = Run("systemctl daemon-reload", undo="systemctl daemon-reload")
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# ---------- when ----------

def clock(text):
    """"3am", "3:30 pm", "15.30" or "midnight" as 15:30."""
    t = text.strip().lower().replace(".", ":").replace("noon", "12:00").replace("midnight", "00:00")
    m = re.fullmatch(r"(\d{1,2})(?::(\d\d))?(?::\d\d)?\s*(am|pm)?(?: o'?clock)?", t)
    if not m:
        return None
    h, minute = int(m.group(1)), int(m.group(2) or 0)
    if m.group(3):
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if m.group(3) == "pm" else 0)
    return f"{h:02d}:{minute:02d}" if h < 24 and minute < 60 else None


def is_clock(text):
    return None if clock(text) else "Write a time like 03:00 or 3pm."


class When:
    """A plan of times: for systemd (calendar), for cron (cron) and for people (words)."""

    def __init__(self, calendar, cron, words):
        self.calendar, self.cron, self.words = calendar, cron, words


def ask_when(w, given=None, at="03:00", said_at=None):
    """Ask how often and at what time. What was said already, like "every sunday at 3", isn't asked again."""
    typed, told_at = getattr(w.ui, "typed", "").lower(), said_at
    named = next((d for d in DAYS if re.search(rf"\b(?:every|on) {d.lower()}s?\b", typed)), None)
    said_at = re.search(r"\bat (\d{1,2}(?:[:.]\d\d)?\s*(?:am|pm)?|midnight|noon)\b(?! (?:minutes|hours|days))", typed)
    if not given:
        given = "week" if named or re.search(r"every week|weekly", typed) else "hour" if re.search(r"every hour|hourly", typed) else "month" if re.search(r"every month|monthly", typed) else "work" if "working day" in typed or "weekday" in typed else \
            "day" if re.search(r"every (?:night|day|morning|evening)|nightly|daily", typed) else None
    often = w.pick("How often", [("day", "Every day"), ("week", "Every week"), ("month", "Every month"), ("work", "Every working day   (Monday to Friday)"), ("hour", "Every hour"), ("minutes", "Every few minutes"),
                                 ("cron", "Another way   (as in cron, like 0 6 1,15 * *)")], given=given)
    if often == "minutes":
        n = w.ask("Minutes", "Every how many minutes?", "5", check=is_number(1, 59))
        return When(f"*:0/{n}", f"*/{n} * * * *", f"every {n} minutes")
    if often == "hour":
        n = int(w.ask("Minute", "At which minute of the hour?", "0", check=is_number(0, 59)))
        return When(f"*:{n:02d}", f"{n} * * * *", f"every hour at :{n:02d}")
    if often == "cron":
        line = w.ask("Times", "Minute, hour, day, month and weekday:", check=lambda t: None if to_calendar(t) else "Five parts, like: 0 6 1,15 * *")
        return When(to_calendar(line), line, cron_words(line))
    day = ""
    if often == "week":
        day = w.pick("Day", DAYS, given=named)
    elif often == "month":
        day = w.ask("Day of the month", "On which day of the month? (1 to 28)", "1", check=is_number(1, 28))
    hhmm = clock(w.ask("Time", "At what time?", at, check=is_clock, given=told_at or (said_at.group(1) if said_at and clock(said_at.group(1)) else None)))
    h, m = (int(x) for x in hhmm.split(":"))
    if often == "week":
        return When(f"{day[:3]} *-*-* {hhmm}", f"{m} {h} * * {(DAYS.index(day) + 1) % 7}", f"every {day} at {hhmm}")
    if often == "month":
        return When(f"*-*-{int(day):02d} {hhmm}", f"{m} {h} {day} * *", f"on day {day} of every month at {hhmm}")
    if often == "work":
        return When(f"Mon..Fri *-*-* {hhmm}", f"{m} {h} * * 1-5", f"on working days at {hhmm}")
    return When(f"*-*-* {hhmm}", f"{m} {h} * * *", f"every day at {hhmm}")


SHORT = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *", "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *"}


def to_calendar(line):
    """Cron's five parts as a systemd calendar, or None when it can't be."""
    p = SHORT.get(line.strip(), line).split()
    if len(p) != 5:
        return None
    limits = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
    out = []
    for text, (low, high) in zip(p, limits):
        parts = []
        for x in text.split(","):
            m = re.fullmatch(r"(\*|\d+(?:-\d+)?)(?:/(\d+))?", x)
            if not m:
                return None
            nums = [int(n) for n in re.findall(r"\d+", m.group(1))]
            if any(not low <= n <= high for n in nums) or m.group(2) == "0":
                return None
            step = f"/{m.group(2)}" if m.group(2) else ""
            if low == 0 and high == 7:
                if step:
                    return None
                names = [DAYS[(n + 6) % 7][:3] for n in nums]
                parts.append("" if m.group(1) == "*" else "..".join(names))
            else:
                parts.append(m.group(1).replace("-", "..") if not step else f"{low if m.group(1) == '*' else m.group(1).replace('-', '..')}{step}")
        out.append(",".join(parts))
    minute, hour, day, month, week = out
    return f"{week + ' ' if week else ''}*-{month}-{day} {hour}:{minute}"


def cron_words(line):
    """Cron's five parts in plain words, for the usual ones."""
    p = SHORT.get(line.strip(), line).split()
    if line.strip() == "@reboot":
        return "at every start"
    if len(p) != 5:
        return line
    minute, hour, day, month, week = p
    if month != "*" or not re.fullmatch(r"\d+|\*/\d+|\*", minute):
        return line
    if hour == day == week == "*":
        return "every minute" if minute in ("*", "*/1") else f"every {minute[2:]} minutes" if minute.startswith("*/") else f"every hour at :{int(minute):02d}"
    if not minute.isdigit():
        return line
    if re.fullmatch(r"\*/\d+", hour) and day == week == "*":
        return f"every {hour[2:]} hours"
    if not hour.isdigit():
        return line
    at = f"at {int(hour):02d}:{int(minute):02d}"
    if day == week == "*":
        return f"every day {at}"
    if day == "*":
        if week == "1-5":
            return f"on working days {at}"
        return f"every {DAYS[(int(week) + 6) % 7]} {at}" if week.isdigit() and int(week) < 8 else line
    return f"on day {day} of every month {at}" if week == "*" and day.isdigit() else line


# ---------- all jobs ----------

def calendar_words(text):
    """A systemd calendar in plain words, for the usual ones."""
    t = text.strip()
    names = {"hourly": "every hour", "daily": "every day at 00:00", "weekly": "every Monday at 00:00", "monthly": "on day 1 of every month at 00:00"}
    if t in names:
        return names[t]
    m = re.fullmatch(r"\*-\*-\* \*:(\d+)(?:/(\d+))?(?::0?0)?", t)
    if m and m.group(2) and int(m.group(1)) == 0:
        return "every minute" if int(m.group(2)) == 1 else f"every {int(m.group(2))} minutes"
    if m and not m.group(2):
        return "every hour" if int(m.group(1)) == 0 else f"every hour at minute {int(m.group(1))}"
    m = re.fullmatch(r"(?:(\w{3}) )?\*-\*-(\*|\d+) ([\d,]+):(\d\d)(?::00)?", t)
    if not m:
        return t
    at = "at " + " and ".join(f"{int(h):02d}:{m.group(4)}" for h in m.group(3).split(","))
    if m.group(2) != "*":
        return f"on day {int(m.group(2))} of every month {at}" if not m.group(1) else t
    day = next((d for d in DAYS if m.group(1) and d.startswith(m.group(1))), None)
    return f"every {day} {at}" if day else f"every day {at}"


class Job:
    """kind: "jpp", "cron" or "timer"."""

    def __init__(self, kind, name, when="", on=True, person="root", command="", unit="", file="", line=0, next_=0, last=0, good=None):
        self.kind, self.name, self.when, self.on, self.person, self.command = kind, name, when, on, person, command
        self.unit, self.file, self.line, self.next, self.last, self.good = unit, file, line, next_, last, good


def cron_jobs(ui):
    found = []
    files = [("/etc/crontab", None)] + [(f, None) for f in sorted(glob.glob("/etc/cron.d/*")) if not os.path.basename(f).startswith(".")]
    ok, out = look(ui, "find", "/var/spool/cron/crontabs", "-type", "f", root=True)
    files += [(f, os.path.basename(f)) for f in out.split() if f.startswith("/")] if ok else []
    for path, person in files:
        for n, ln in enumerate((read(ui, path) or "").splitlines()):
            off = re.match(r"#\s*j\+\+ off:\s*", ln)
            text = ln[off.end():] if off else ln
            m = re.match(r"\s*(@\w+|(?:[\d*,/a-zA-Z-]+\s+){4}[\d*,/a-zA-Z-]+)\s+(.*)", text)
            if not m or text.lstrip().startswith("#") or re.match(r"\s*\w+\s*=", text):
                continue
            who, command = (person, m.group(2)) if person else (m.group(2).split(None, 1) + ["", ""])[:2]
            if re.search(r"run-parts|/etc/cron\.(hourly|daily|weekly|monthly)|\[ -x /usr/lib/|/run/systemd/system", command):
                continue                                   # the system's own, which are timers as well
            words = [os.path.basename(x) for x in re.findall(r"[\w./-]+", command) if not x.startswith("-") and x not in ("cd", "test", "sh", "bash", "sudo", "php", "python3", "usr", "bin")]
            found.append(Job("cron", (next((x for x in words if re.search(r"\w", x)), "job")) if person else os.path.basename(path), cron_words(m.group(1)), not off, who, command, file=path, line=n))
    return found


def timers(ui):
    found = []
    units = system.unit_files("timer")
    if not units:
        return []
    names = ["Id", "ActiveState", "UnitFileState", "NextElapseUSecRealtime", "LastTriggerUSec", "Unit", "Description", "TimersCalendar", "FragmentPath"]
    code, out = system.run(["systemctl", "show", "--timestamp=unix", *units] + [f"-p{n}" for n in names], plain=True)
    if code != 0:
        code, out = system.run(["systemctl", "show", *units] + [f"-p{n}" for n in names], plain=True)
    every_ = [p for p in system.blocks(out) if p.get("Id") and p.get("FragmentPath")]
    services = [p.get("Unit") or p["Id"][:-6] + ".service" for p in every_]
    asked = system.show_units(services, "Result", "ActiveState", "User", "ExecMainStartTimestampMonotonic")
    for p, service, s in zip(every_, services, asked):
        unit = p["Id"]
        ran = s.get("ExecMainStartTimestampMonotonic", "0") != "0" or p.get("LastTriggerUSec", "n/a") not in ("", "0", "n/a", "@0")
        good = None if not ran else s.get("ActiveState") != "failed" and s.get("Result", "success") == "success"
        ours = unit.startswith("jpp-job-")
        name = unit[8:-6] if ours else unit[:-6]
        text = read(ui, p["FragmentPath"]) or ""
        m = re.search(r"(?m)^# When: (.*)$", text)
        calendar = re.search(r"OnCalendar=([^;}]*)", p.get("TimersCalendar", ""))
        script = read(ui, f"{HOME}/{name}.sh") if ours else None
        command = "\n".join(ln for ln in (script or "").splitlines() if not ln.startswith("#")).strip() if ours else p.get("Description", "")
        found.append(Job("jpp" if ours else "timer", name, m.group(1) if m else calendar_words(calendar.group(1)) if calendar else "now and then", p.get("ActiveState") == "active", s.get("User") or "root", command, service,
                         p["FragmentPath"], next_=stamp(p.get("NextElapseUSecRealtime")), last=stamp(p.get("LastTriggerUSec")), good=good))
    return found


def stamp(text):
    """@1790000000, or a date as systemd writes it, in seconds."""
    m = re.match(r"@(\d+)", text or "")
    if m:
        return int(m.group(1))
    m = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", text or "")
    return time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")) if m else 0


@kept
def every(ui):
    order = {"jpp": 0, "cron": 1, "timer": 2}
    return sorted(cron_jobs(ui) + timers(ui), key=lambda j: (order[j.kind], j.name))


def row(j):
    def day(s):
        return time.strftime("%d %b %H:%M", time.localtime(s)) if s else "-"
    return (j.name, "off" if not j.on else "FAILED" if j.good is False else "on", j.when, day(j.next) if j.on else "-", day(j.last), j.person)


def pick(ui, w, given=None, only=None, name="Which job", empty="There are no jobs yet. Type: add a job"):
    jobs = [j for j in every(ui) if not only or only(j)]
    hit = [j for j in jobs if j.name == given]
    texts = lines_of([row(j) for j in jobs])
    n = w.pick(name, list(zip([str(i) for i in range(len(jobs))], texts)), given=str(jobs.index(hit[0])) if len(hit) == 1 else given, empty=empty, hint="Name, state, when, next, last, person")
    return jobs[int(n)]


@action("jobs.list")
def show(ui, target=None):
    jobs = every(ui)
    heads, seen = {}, None
    for n, j in enumerate(jobs):
        if j.kind != seen:
            heads[n] = {"jpp": "Made with j++", "cron": "From cron", "timer": "The system's own"}[j.kind]
            seen = j.kind
    if not jobs:
        ui.say("There are no jobs yet. Type: add a job")
        return
    bad = sum(1 for j in jobs if j.good is False)
    i = ui.choose("Scheduled jobs", lines_of([row(j) for j in jobs]), heads=heads, things=[job_thing(j) for j in jobs], hint="Name, state, when, next, last, person", status=[(f"{bad} failed the last time" if bad else "All jobs are fine", "bad" if bad else "ok")])
    if i is None:
        return
    j = jobs[i]
    acts = [("Last result", lambda: result_of(ui, j)), ("Run it now", lambda: run_job(ui, j)), ("Turn it off" if j.on else "Turn it on", lambda: toggle_job(ui, j))]
    if j.kind != "timer":
        acts += [("Change when it runs", lambda: edit(ui, None, chosen=j)), ("Remove it", lambda: remove_job(ui, j))]
    menu(ui, f"{j.name}: {j.when}", acts, about=job_thing(j), status=[((j.command.splitlines() or ["-"])[0][:150], "plain")])


def job_thing(j):
    return Thing("task", j.name, title=f"{j.name}: {j.when}"[:60], job=j)


def units(name, when, person, what):
    """The two unit files of a job."""
    service = f"# Made with j++.\n[Unit]\nDescription=Job {name} (made with j++)\nAfter=network-online.target\nWants=network-online.target\nStartLimitIntervalSec=0\n\n[Service]\nType=oneshot\nUser={person}\nExecStart={what}\n"
    timer = (f"# Made with j++.\n# When: {when.words}\n[Unit]\nDescription=Starts the job {name}\n\n[Timer]\nOnCalendar={when.calendar}\nAccuracySec=1s\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n")
    return service, timer


@action("jobs.add")
@guided("Add a job", "Command", "Name", "How often", "Time", "Runs as")
def add(ui, w, target=None, **said):
    command = w.ask("Command", "Which command or script? Like /srv/scripts/cleanup.sh:", given=said.get("text") or said.get("path"))
    guess = re.sub(r"[^a-zA-Z0-9_-]", "-", os.path.splitext(os.path.basename((command.split() or [""])[0]))[0]).strip("-") or command and "job"
    name = w.ask("Name", "Name for the job:", guess if not os.path.exists(f"{UNITS}/jpp-job-{guess}.timer") else "",
                 check=lambda t: is_name(t) or (f"There's already a job called {t}." if os.path.exists(f"{UNITS}/jpp-job-{t}.timer") else None))
    when = ask_when(w)
    me = os.environ.get("SUDO_USER") or system.me()
    names = [me] + [p[0] for p in folk.people() if p[0] != me] + [n for n in ("root", "www-data") if n != me and system.run(["id", n])[0] == 0]
    who = w.pick("Runs as", list(zip(names, [n + ("   (admin: may do everything)" if n == "root" else "   (you)" if n == me else "") for n in names])))
    group = pwd.getpwnam(who).pw_gid
    script = f"{HOME}/{name}.sh"
    service, timer = units(name, when, who, f"/bin/bash {script}")
    ok, out = look(ui, "systemd-analyze", "calendar", when.calendar)
    next_ = re.search(r"Next elapse: (.*)", out)
    if not ok:
        ui.fail("Linux doesn't understand that time", out)
        return
    carry_out(ui, f"Add the job {name}?", [Run(f"install -d -m 755 {HOME}"), Put(script, f"#!/bin/bash\n# The job {name}, made with j++.\n{command}\n", "640"), Run(f"chgrp {group} {script}"),
                                           Put(f"{UNITS}/jpp-job-{name}.service", service, "644"), Put(f"{UNITS}/jpp-job-{name}.timer", timer, "644"), RELOAD,
                                           Run(f"systemctl enable --now jpp-job-{name}.timer", undo=f"systemctl disable --now jpp-job-{name}.timer")], f"The job {name} runs {when.words}.",
              [f"{command}", f"It runs {when.words}, as {who}." + (f" The next time: {next_.group(1)}." if next_ else ""), "If the server is off at that time, it runs right after the next start."])


def run_job(ui, j):
    if j.kind == "cron":
        if not ui.confirm(f"Run {j.name} now?", [f"    {j.command}", "", f"It runs as {j.person}."], 1):
            return
        code = ui.interactive(f"runuser -u {q(j.person)} -- sh -c {q(j.command)}" if j.person != system.me() else j.command, root=j.person != system.me())
        ui.say(f"{j.name} is done." if code == 0 else f"{j.name} ended with a problem (code {code}).", bad=code != 0)
        return
    if not carry_out(ui, f"Run {j.name}", [Run(f"systemctl start --no-block {q(j.unit)}")], f"{j.name} runs now.", ask=False):
        return
    for _ in range(60):
        system.rest(0.5)
        p = system.show_unit(j.unit, "ActiveState", "Result", "ExecMainStatus")
        if p.get("ActiveState") not in ("activating", "active", "reloading"):
            j.good = p.get("Result") == "success"
            ui.say(f"{j.name} is done, and it worked." if j.good else f"{j.name} ended with a problem. Type: job result", bad=not j.good)
            if not j.good:
                result_of(ui, j)
            return
        ui.say(f"{j.name} is running...")
    ui.say(f"{j.name} is still running. To see how it ended, later type: did job {j.name} work")


@action("jobs.run")
@guided("Run a job now", "Which job")
def run_now(ui, w, target=None, **said):
    run_job(ui, pick(ui, w, said.get("job") or target))


def cron_change(ui, j, change):
    """The cron file with one line changed (None: without it)."""
    lines = (read(ui, j.file) or "").splitlines(True)
    if change is None:
        del lines[j.line]
    else:
        lines[j.line] = change(lines[j.line].rstrip("\n")) + "\n"
    refresh = "systemctl try-reload-or-restart cron"
    return [Put(j.file, "".join(lines)), Run(refresh, undo=refresh)]


def toggle_job(ui, j):
    if j.kind == "cron":
        plan = cron_change(ui, j, (lambda ln: "# j++ off: " + ln) if j.on else lambda ln: re.sub(r"^#\s*j\+\+ off:\s*", "", ln))
    else:
        t = os.path.basename(j.file) if j.file.endswith(".timer") else j.unit.replace(".service", ".timer")
        a, b = f"systemctl enable --now {t}", f"systemctl disable --now {t}"
        plan = [Run(b if j.on else a, undo=a if j.on else b)]
    carry_out(ui, f"Turn the job {j.name} {'off' if j.on else 'on'}?", plan, f"The job {j.name} is {'off' if j.on else 'on'}.", [f"It {'does not run any more, until you turn it on again' if j.on else 'runs ' + j.when}."] +
              (["Careful: this one belongs to the system."] if j.kind == "timer" and j.on else []))


@action("jobs.toggle")
@guided("Turn a job on or off", "Which job")
def toggle(ui, w, target=None, **said):
    words = getattr(ui, "typed", "").lower()
    only = (lambda j: not j.on) if "turn on" in words else (lambda j: j.on) if re.search(r"turn off|pause", words) else None
    toggle_job(ui, pick(ui, w, said.get("job") or target, only))


def result_of(ui, j):
    if j.kind == "cron":
        ok, out = look(ui, "journalctl", "-q", "--no-pager", "-t", "CRON", "-n", "50", "-g", re.escape(j.command[:60]), root=True)
        ui.page(f"Job {j.name}", (out.strip() or "Cron didn't start it lately.") + "\n\nCron only notes when it starts a job, not how it ended. Jobs made in j++ keep everything they said.")
        return
    p = system.show_unit(j.unit, "Result", "ExecMainStatus", "ActiveState")
    ok, out = look(ui, "journalctl", "-q", "--no-pager", "-o", "short", "-n", "200", "-u", j.unit, root=True)
    from .app import meaning
    from .upkeep import clean_log
    code = p.get("ExecMainStatus", "0")
    if p.get("ActiveState") == "activating":
        state = "It is running right now."
    elif not j.last and not out.strip():
        state = "It didn't run yet."
    elif p.get("Result") == "success":
        state = "The last time it worked."
    else:
        state = f"The last time it didn't work: {meaning(int(code)) if code.isdigit() and code != '0' else p.get('Result')}."
    ui.page(f"Job {j.name}", f"{state}\nIt runs {j.when}.\n\n## What it said\n{clean_log(out).strip() or 'Nothing.'}", status=[(state, "bad" if "didn't work" in state else "ok")])


@action("jobs.result")
@guided("Last result of a job", "Which job")
def result(ui, w, target=None, **said):
    result_of(ui, pick(ui, w, said.get("job") or target))


@action("jobs.failed")
def failed(ui, target=None):
    bad = [j for j in every(ui) if j.good is False]
    if not bad:
        ui.say("No job failed the last time it ran.")
        return
    i = ui.choose("Jobs that failed", lines_of([row(j) for j in bad]), things=[job_thing(j) for j in bad])
    if i is not None:
        result_of(ui, bad[i])


@action("jobs.edit")
@guided("Change when a job runs", "Which job", "How often", "Time")
def change(ui, w, target=None, **said):
    j = said.get("chosen") or pick(ui, w, said.get("job") or target, lambda j: j.kind != "timer")
    when = ask_when(w)
    if j.kind == "cron":
        plan = cron_change(ui, j, lambda ln: re.sub(r"^((?:#\s*j\+\+ off:\s*)?)\s*(@\w+|(?:\S+\s+){4}\S+)", lambda m: m.group(1) + when.cron, ln))
    else:
        text = re.sub(r"(?m)^# When: .*$", f"# When: {when.words}", re.sub(r"(?m)^OnCalendar=.*$", f"OnCalendar={when.calendar}", read(ui, j.file) or ""))
        refresh = f"systemctl daemon-reload && systemctl restart {os.path.basename(j.file)}"
        plan = [Put(j.file, text)] + ([Run(refresh, undo=refresh)] if j.on else [RELOAD])
    carry_out(ui, f"Change when {j.name} runs?", plan, f"{j.name} runs {when.words}.", [f"Until now: {j.when}."])


def edit(ui, w, chosen):
    change(ui, None, chosen=chosen)


def remove_job(ui, j):
    if j.kind == "cron":
        carry_out(ui, f"Remove the job {j.name}?", cron_change(ui, j, None), f"The job {j.name} is removed.", [f"    {j.command}"])
        return
    files = [f"{UNITS}/jpp-job-{j.name}.timer", f"{UNITS}/jpp-job-{j.name}.service", f"{HOME}/{j.name}.sh"]
    old = f"{HOME}/removed"
    carry_out(ui, f"Remove the job {j.name}?", [Run(f"systemctl disable --now jpp-job-{j.name}.timer", undo=f"systemctl daemon-reload; systemctl enable --now jpp-job-{j.name}.timer"),
                                                Run(f"mkdir -p {old} && mv {' '.join(files)} {old}/", undo="; ".join(f"mv {old}/{os.path.basename(f)} {f}" for f in files)), RELOAD,
                                                Run(f"systemctl reset-failed jpp-job-{j.name}.service", fine=True)], f"The job {j.name} is removed.",
              [f"    {j.command.splitlines()[0] if j.command else ''}", "It doesn't run any more. The program itself stays."])


@action("jobs.remove")
@guided("Remove a job", "Which job")
def remove(ui, w, target=None, **said):
    j = pick(ui, w, said.get("job") or target, lambda j: j.kind != "timer")
    if j is None:
        raise Stop
    remove_job(ui, j)


