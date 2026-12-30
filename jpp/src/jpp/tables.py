"""The tables that a question in the search box can read (query.py). They exist only while one question is answered:
j++ looks at the server the way its lists do, and fills them. Never a password or a key, and never what is in a
database: only that a password is set, or that it isn't."""
import glob
import json
import os
import pwd
import stat
import time

from . import files, history, jobs, network, people, security, servers, system, upkeep
from .steps import look
from .things import Thing

SECONDS = 10                # looking through folders stops after this
MOST_FILES = 400000
MOST_LOGS = 20000
NOT_FILES = ("/proc", "/sys", "/dev", "/run")
LEVELS = ("emergency", "alert", "critical", "error", "warning", "notice", "info", "debug")


class Table:
    """columns: "name:type said, said too". Types: text, size, number, percent, time, yes. usual: the columns without a
    SELECT. home: the job whose place on the screen fits. jobs: the jobs that change it."""

    def __init__(self, name, said, columns, usual, home, fill, **jobs_):
        self.name, self.said, self.usual, self.home, self.fill, self.jobs = name, {name, *said.split()}, usual.split(), home, fill, {k: v.split() for k, v in jobs_.items()}
        self.types, self.words = {}, {}
        for line in columns.strip().split("\n"):
            head, _, also = line.strip().partition(" ")
            column, kind = head.split(":")
            self.types[column] = kind
            self.words.update({w: column for w in [column, column.replace("_", ""), *also.split()]})

    def column(self, word, exact=False):
        """The column that was meant, or None."""
        from .query import near
        return self.words.get(word.lower()) if exact else near(word, self.words, 3)

    def load(self, ui, q, notes):
        """([{column: value}], [Thing or None])"""
        got = list(self.fill(ui, q, notes, q.used.get(self.name) or set(self.usual)))
        return [r for r, _ in got], [t for _, t in got]


def yes(value):
    return "yes" if value else "no"


# ---------- people ----------

def _people(ui, q, notes, want):
    last = people.last_logins(ui) if "last_login" in want else {}
    state = people.shadow(ui) if "password" in want else {}
    admins = system.admins() if "admin" in want else ()
    for name, full, home, shell in people.people():
        try:
            number = pwd.getpwnam(name).pw_uid
        except KeyError:
            number = None
        yield {"name": name, "full_name": full, "admin": yes(name in admins), "last_login": last.get(name), "home": home, "shell": shell, "number": number,
               "password": people.password_state(state.get(name)) if state else None,
               "groups": " ".join(g for g in people.groups_of(name) if g != name) if "groups" in want else None}, \
            Thing("person", name, locked=people.locked(state.get(name)) if state else None)


def _groups(ui, q, notes, want):
    for name, members in people.groups():
        yield {"name": name, "people": " ".join(members), "members": len(members), "meaning": people.MEANS.get(name, "")}, Thing("group", name)


def _logins(ui, q, notes, want):
    rows = [(t, who, ip, how, "yes") for t, who, ip, how in people.logins(ui, most=5000)]
    if "worked" in want:
        rows += [(r[0], r[1], r[2], r[3], "no") for r in security.failed_logins(ui)]
    else:
        notes.append("Only logins that worked: add the column worked to see the others too.")
    for t, who, ip, how, good in sorted(rows, reverse=True):
        yield {"time": t, "person": who, "address": ip, "how": how, "worked": good}, security.login_line(who, ip, people.day(t), who, ip, how)


# ---------- what runs ----------

def _services(ui, q, notes, want):
    from .actions import DOING
    boot, memory = {}, {}
    if "at_start" in want:
        _, out = system.run(["systemctl", "list-unit-files", "--type=service", "--no-legend", "--no-pager"], plain=True)
        boot = {ln.split()[0].removesuffix(".service"): ln.split()[1] for ln in out.splitlines() if len(ln.split()) > 1}
    if "memory" in want:
        _, out = system.run(["systemctl", "show", "--type=service", "--state=active", "-p", "Id", "-p", "MemoryCurrent", "*.service"], plain=True)
        for part in out.split("\n\n"):
            p = dict(ln.split("=", 1) for ln in part.splitlines() if "=" in ln)
            if p.get("MemoryCurrent", "").isdigit() and int(p["MemoryCurrent"]) < 2 ** 60:
                memory[p.get("Id", "").removesuffix(".service")] = int(p["MemoryCurrent"])
    for name, state, words in system.list_services():
        yield {"name": name, "state": DOING.get(state, state), "at_start": yes(boot.get(name, "").startswith("enabled")) if boot else None, "memory": memory.get(name), "description": words}, \
            Thing("service", name, state=state)


def _processes(ui, q, notes, want):
    for cpu, memory, pid, who, name, command, unit in sorted(upkeep.measure(0.5), key=lambda r: -r[1]):
        yield {"name": name, "number": pid, "person": who, "cpu": round(cpu, 1), "memory": memory, "service": unit, "command": command}, \
            Thing("process", str(pid), title=f"{name} (number {pid})", program=name, unit=unit)


def _logs(ui, q, notes, want):
    ui.say("Reading the log...")
    ok, out = look(ui, "journalctl", "-q", "--no-pager", "-o", "json", "--output-fields=MESSAGE,PRIORITY,SYSLOG_IDENTIFIER,_SYSTEMD_UNIT,_COMM", "-r", "-n", str(MOST_LOGS), root=True, timeout=60)
    n = 0
    for line in out.splitlines() if ok else []:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        text = e.get("MESSAGE") or ""
        text = text if isinstance(text, str) else bytes(text).decode("utf-8", "replace") if isinstance(text, list) and all(isinstance(b, int) for b in text) else str(text)
        n, level = n + 1, str(e.get("PRIORITY", "6"))
        when, who = int(e.get("__REALTIME_TIMESTAMP", 0)) / 1e6, e.get("SYSLOG_IDENTIFIER") or e.get("_COMM") or ""
        stamp = time.strftime("%b %d %H:%M:%S", time.localtime(when))
        yield {"time": when, "service": str(e.get("_SYSTEMD_UNIT") or "").removesuffix(".service") or who, "program": who, "level": LEVELS[int(level)] if level in "01234567" else level, "text": text}, \
            Thing("logline", f"{stamp} {who}: {text}", title=f"{who}, {stamp}", when=stamp, who=who, said=text)
    if n >= MOST_LOGS:
        notes.append(f"Only the newest {MOST_LOGS:,} lines of the log were read.")


def _jobs(ui, q, notes, want):
    kinds = {"jpp": "j++", "cron": "cron", "timer": "system"}
    for j in jobs.every(ui):
        yield {"name": j.name, "made_by": kinds.get(j.kind, j.kind), "active": yes(j.on), "plan": j.when, "next": j.next or None, "last": j.last or None, "worked": None if j.good is None else yes(j.good),
               "person": j.person, "command": j.command}, jobs.job_thing(j)


def _alerts(ui, q, notes, want):
    ok, problems, _, _ = ui.health(force=True)
    for p in problems:
        yield {"kind": p["kind"], "name": p["name"], "text": p["text"]}, Thing("alert", p["name"], text=p["text"], what=p["kind"], title=p["text"])


# ---------- software ----------

def _updates(ui, q, notes, want):
    notes.append("As of the last time that j++ or Debian looked for updates.")
    for name, new, safe, old in security.waiting(ui, fresh=False):
        yield {"name": name, "version": old, "new_version": new, "security": yes(safe)}, Thing("update", name, security=safe)


def _packages(ui, q, notes, want):
    chosen = set(system.run(["apt-mark", "showmanual"], plain=True)[1].split()) if "chosen" in want else ()
    for name, (version, size, words) in sorted(upkeep.all_installed().items()):
        yield {"name": name, "version": version, "size": int(size or 0) * 1024, "chosen": yes(name in chosen), "description": words}, Thing("package", name)


# ---------- websites and containers ----------

def _sites(ui, q, notes, want):
    for name, on, path in system.nginx_sites():
        domains = [d for d in dict.fromkeys(system.site_values(path, "server_name")) if d != "_"]
        yield {"name": name, "active": yes(on), "domains": " ".join(domains), "folder": (system.site_values(path, "root") or [""])[0], "https": yes(system.site_values(path, "ssl_certificate")), "server": "nginx"}, Thing("site", name)
    if system.have("apache2ctl"):
        from . import apache
        for s in apache.sites():
            yield {"name": s["name"], "active": yes(s["on"]), "domains": " ".join(dict.fromkeys(s["domains"])), "folder": s["root"], "https": yes(s["https"]), "server": "Apache"}, Thing("apachesite", s["name"], on=s["on"])


def _containers(ui, q, notes, want):
    from . import containers
    if not (system.have("docker") or system.have("podman")):
        notes.append("There is no Docker and no Podman on this server.")
        return
    for name, image, state, words, ports in containers.apps(ui):
        yield {"name": name, "state": "running" if state == "running" else "stopped", "image": image, "ports": containers.ports_in_words(ports), "since": words}, Thing("app", name, running=state == "running")


# ---------- files and disks ----------

def _files(ui, q, notes, want):
    from .query import folder_of
    top = folder_of(ui, q)
    ui.say(f"Looking through {top}...")
    stop, n, shut, cut = time.monotonic() + SECONDS, 0, 0, False
    todo, names = [top], {}
    device = os.stat(top).st_dev
    while todo and not cut:
        folder = todo.pop()
        try:
            with os.scandir(folder) as found:
                entries = sorted(found, key=lambda e: e.name)
        except OSError:
            shut += 1
            continue
        for e in entries:
            try:
                s = e.stat(follow_symlinks=False)
            except OSError:
                continue
            kind = "folder" if stat.S_ISDIR(s.st_mode) else "link" if stat.S_ISLNK(s.st_mode) else "file" if stat.S_ISREG(s.st_mode) else "other"
            if kind == "folder" and e.path not in NOT_FILES and (s.st_dev == device or top != "/"):
                todo.append(e.path)
            if s.st_uid not in names:
                try:
                    names[s.st_uid] = pwd.getpwuid(s.st_uid).pw_name
                except KeyError:
                    names[s.st_uid] = str(s.st_uid)
            n += 1
            yield {"name": e.name, "size": s.st_size if kind != "folder" else None, "changed": s.st_mtime, "person": names[s.st_uid], "kind": kind,
                   "ending": os.path.splitext(e.name)[1][1:].lower() if kind == "file" else "", "rights": stat.filemode(s.st_mode)[1:], "folder": folder, "path": e.path}, \
                (e.path, kind == "folder")
            if n >= MOST_FILES or n % 500 == 0 and time.monotonic() > stop:
                cut = True
                break
    notes.append(f"In {top} and the folders in it.")
    if cut:
        notes.append(f"That is a lot, so only the first {n:,} files were looked at. Name a smaller folder, like: files from /var/log where ...")
    if shut:
        notes.append(f"{system.many(shut, 'folder')} {'is' if shut == 1 else 'are'} closed to you.")


class Files(Table):
    def load(self, ui, q, notes):
        rows, paths = super().load(ui, q, notes)
        return rows, Later(paths)


class Later(list):
    """The things of many thousand files: made when somebody asks for one."""

    def __getitem__(self, n):
        path, is_folder = super().__getitem__(n)
        return files.file_thing(path, is_folder)


def _disks(ui, q, notes, want):
    flat = {b["mountpoint"]: b for b in upkeep.blocks() if b.get("mountpoint")}
    for device, kind, size, used, free, full, folder in upkeep.filesystems():
        yield {"folder": folder, "full": full, "free": free, "used": used, "size": size, "device": device, "kind": kind}, \
            Thing("disk", folder, title=f"The disk {folder}", dev=flat.get(folder, {}).get("name"), folder=folder, fs=kind)


# ---------- network and machines ----------

def _ports(ui, q, notes, want):
    for port, kind, program, pid, out in network.listening(ui):
        yield {"port": port, "kind": kind, "program": program, "number": pid or None, "others": yes(out), "usually": network.KNOWN.get(port, "")}, \
            Thing("port", str(port), title=f"Port {port} ({program})", kind_=kind, program=program)


def _machines(ui, q, notes, want):
    for s in servers.load():
        yield {"name": s["name"], "kind": "server", "address": s["host"], "person": s["user"], "port": int(s["port"]) if str(s["port"]).isdigit() else None, "groups": " ".join(s["groups"])}, Thing("server", s["name"], host=s["host"])
    if system.have("virsh"):
        from . import machines
        for m in machines.machines(ui):
            yield {"name": m["name"], "kind": "virtual", "state": m["state"], "memory": m["memory"] * 1024 ** 2}, machines.thing(m)


def _history(ui, q, notes, want):
    for r in history.load()[::-1]:
        try:
            when = time.mktime(time.strptime(r["time"], "%Y-%m-%d %H:%M:%S"))
        except (ValueError, KeyError):
            when = None
        yield {"time": when, "what": r.get("what", ""), "undone": yes(r.get("undone")), "can_undo": yes(r.get("undo") and not r.get("undone")), "command": r.get("command", "")}, \
            Thing("change", r.get("what", ""), entry=r, who=system.me(), when=r.get("time", "")[:16], undo=bool(r.get("undo") and not r.get("undone")), command=r.get("command", ""))


TABLES = {t.name: t for t in (
    Table("people", "person users user accounts account persons", """
        name:text login username user person
        full_name:text fullname realname
        admin:yes admins sudo administrator is_admin
        last_login:time lastlogin login_time seen
        password:text
        home:text folder
        groups:text group
        shell:text
        number:number uid id""", "name full_name admin last_login", "users.list", _people, delete="users.remove users.lock", insert="users.add users.many", update="users.edit users.rename users.lock"),
    Table("groups", "group teams", """
        name:text group
        people:text users persons
        members:number count_of_people size
        meaning:text description""", "name people", "groups.list", _groups, delete="groups.remove groups.leave", insert="groups.add groups.join", update="groups.rename groups.join groups.leave"),
    Table("logins", "login signins visits_of_people", """
        time:time when date
        person:text name user who username
        address:text ip host source
        how:text method kind
        worked:yes ok success succeeded""", "time person address how", "sec.last", _logins),
    Table("services", "service daemons daemon units", """
        name:text service unit
        state:text status running
        at_start:yes enabled boot autostart starts
        memory:size ram mem
        description:text about title""", "name state description", "services.all", _services, delete="services.stop services.unmake", insert="services.make", update="services.restart services.start services.stop services.boot"),
    Table("processes", "process programs program tasks", """
        name:text program process
        memory:size mem ram size
        cpu:percent processor
        person:text user owner who
        number:number pid id
        service:text unit
        command:text cmd""", "name memory cpu person number", "proc.mem", _processes, delete="proc.close proc.kill", update="proc.nice"),
    Table("logs", "log journal messages loglines", """
        time:time when date
        service:text unit
        level:text priority severity
        text:text message msg line
        program:text name""", "time service level text", "logs.search", _logs),
    Table("jobs", "job timers timer cron crons schedules", """
        name:text job
        active:yes on enabled
        plan:text when schedule every
        next:time next_run next_time
        last:time last_run last_time
        worked:yes ok success
        person:text user owner who
        command:text cmd
        made_by:text kind""", "name plan next last worked", "jobs.list", _jobs, delete="jobs.remove", insert="jobs.add", update="jobs.edit jobs.toggle"),
    Table("alerts", "alert problems problem warnings", """
        kind:text type
        name:text
        text:text message what""", "text kind name", "alerts.current", _alerts, update="alerts.seen alerts.rules"),
    Table("updates", "update upgrades upgrade", """
        name:text package
        version:text now old_version current
        new_version:text new newversion
        security:yes safe""", "name version new_version security", "updates.check", _updates, update="updates.install updates.one", insert="updates.install"),
    Table("packages", "package software", """
        name:text package
        version:text
        size:size room
        chosen:yes manual
        description:text about summary""", "name version size description", "updates.installed", _packages, delete="updates.remove", insert="updates.add", update="updates.install"),
    Table("sites", "site websites website pages", """
        name:text site
        active:yes on enabled running
        domains:text domain address url
        folder:text root path
        https:yes ssl tls certificate
        server:text webserver""", "name active domains https", "sites.all", _sites, delete="sites.remove", insert="sites.add", update="sites.settings sites.toggle"),
    Table("containers", "container apps app", """
        name:text app container
        state:text running
        image:text
        ports:text port
        since:text status""", "name state image ports", "apps.list", _containers, delete="apps.remove", insert="apps.new", update="apps.change apps.restart apps.stop apps.start"),
    Files("files", "file documents folders folder", """
        name:text file filename
        size:size room bytes
        changed:time modified date time mtime updated
        person:text owner user who
        kind:text type
        ending:text extension ext suffix
        rights:text permissions mode
        folder:text directory dir
        path:text""", "path size changed person", "files.find", _files, delete="files.trash", insert="files.new", update="files.rename files.move files.edit"),
    Table("disks", "disk filesystems drives storage", """
        folder:text name mountpoint mount path
        full:percent percent used_percent
        free:size available
        used:size
        size:size total
        device:text dev
        kind:text type filesystem""", "folder full free size device", "disks.free", _disks, update="disks.clean disks.grow", insert="disks.add"),
    Table("ports", "port sockets", """
        port:number name
        program:text app process
        kind:text protocol type
        others:yes open public reachable
        usually:text meaning description
        number:number pid id""", "port program kind others usually", "net.ports", _ports, insert="fw.open", delete="fw.close", update="fw.open fw.close"),
    Table("machines", "machine servers server vms vm hosts", """
        name:text machine server host
        kind:text type
        address:text ip
        state:text status running
        memory:size ram
        person:text user login
        port:number
        groups:text group""", "name kind address state", "servers.list", _machines, delete="servers.remove", insert="servers.add"),
    Table("history", "changes change undos", """
        time:time when date
        what:text name change
        undone:yes
        can_undo:yes undo
        command:text cmd""", "time what undone", "history.show", _history, delete="history.undo", update="history.undo history.pick"),
)}
SAID = {word: t for t in TABLES.values() for word in t.said}


def table_called(word):
    """The table with this name, also with a small mistake in it."""
    from .query import near
    name = near(word, {w: t.name for w, t in SAID.items()})
    return TABLES.get(name)
