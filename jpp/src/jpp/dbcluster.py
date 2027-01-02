"""Databases on three servers or more: when one fails, the others go on. MariaDB with Galera (every server takes changes),
PostgreSQL with Patroni (one takes changes, another one takes over by itself), a second Redis, and MongoDB replica sets."""
import json
import re

from . import containers, databases, dbcopy, dbserver, router, servers, system
from .databases import ask, engine, lit, sql
from .dbcopy import addresses, bases_there, far_put, installing, package_of
from .steps import Put, Run, action, carry_out, guided, look, q, read, strong_password, table
from .things import Thing

FILE = "/etc/jpp/database-cluster.json"
GCONF = "/etc/mysql/mariadb.conf.d/99-jpp-cluster.cnf"
WSREP = "mariadb -NBe \"SHOW GLOBAL STATUS WHERE Variable_name IN ('wsrep_cluster_size','wsrep_cluster_status','wsrep_local_state_comment','wsrep_ready','wsrep_flow_control_paused')\""


def load():
    try:
        with open(FILE) as f:
            return json.loads(system.saw(FILE, f.read()))
    except (OSError, ValueError):
        return {}


def keep(kind, value):
    """A step that remembers (or with None forgets) which servers belong together."""
    now = load()
    now.pop(kind, None)
    if value:
        now[kind] = value
    return Put(FILE, json.dumps(now, indent=2) + "\n", "644")


def far_of(member):
    return next((s for s in servers.load() if s["name"] == member["name"]), None)


def my_name():
    return re.sub(r"[^\w.-]", "-", system.run(["hostname"])[1].strip()) or "main"


def pick_servers(ui, w, least, given=None):
    """At least so many servers of the list. Returns them, or None after saying why not."""
    rows = servers.load()
    if len(rows) < least:
        ui.say(f"This needs at least {least} more servers, and there {'is' if len(rows) == 1 else 'are'} {len(rows) or 'none'} in the list. Type: add a server", bad=True)
        return None
    names = [s["name"] for s in rows]

    def check(t):
        got = [x for x in re.split(r"[,\s]+", t.strip()) if x]
        wrong = [x for x in got if x not in names]
        return f"{wrong[0]} isn't in the list. There are: {', '.join(names)}" if wrong else f"At least {least}, please." if len(set(got)) < least else None
    text = w.ask("Other servers", f"Which servers together with this one? With a space between them. There are: {', '.join(names)}", " ".join(names[:max(least, 2)]), check=check, given=given)
    got = list(dict.fromkeys(x for x in re.split(r"[,\s]+", text.strip()) if x))
    return [next(s for s in rows if s["name"] == x) for x in got]


def meet(ui, chosen, db):
    """[(server, its address)] and the address of this one, when all of them can be used and are empty."""
    out, me = [], None
    for s in chosen:
        got = addresses(ui, s, db, bases_there(db))
        if not got:
            return None
        theirs = re.findall(r"(?m)^db (\S+)", got[2])
        if theirs:
            ui.say(f"{s['name']} has databases of its own in {db.name} ({', '.join(theirs[:5])}). They would be lost, so I don't touch it. Take an empty server.", bad=True)
            return None
        me = got[0]
        out.append((s, got[1]))
    return me, out


def door(ips, ports):
    """Shell: let the other servers in, where a firewall is."""
    return "if command -v ufw >/dev/null; then " + "; ".join(f"ufw allow from {ip} to any port {p.split('/')[0]} proto {p.split('/')[1]} >/dev/null" for ip in ips for p in ports) + "; fi; true"


# ---------- one door for all: which cluster is here ----------

@action("dbcluster.status")
def status(ui, target=None):
    now = load()
    if not now:
        ui.say("The databases run on this server only. Type: set up a galera cluster, set up patroni, or set up replication")
        return
    out = []
    for kind in now:
        out.append({"galera": galera_state, "patroni": patroni_state, "redis": redis_state, "mongodb": mongo_state}[kind](ui, now[kind]))
    ui.page("Databases on several servers", "\n\n".join(out))


def let_in(ui, w):
    """Programs on other servers, in a cluster with Patroni: every server has its own list of who may connect, and it must be the
    same on all of them, or nobody gets in any more after another one took over."""
    from .steps import is_address
    c, me = load()["patroni"], my_name()
    hba = f"/etc/postgresql/{c['version']}/main/pg_hba.conf"
    mine = re.findall(r"(?m)^host all all (\S+) scram-sha-256   # j\+\+$", read(ui, hba) or "")
    on = w.pick("On or off", [(True, "Allow other servers to connect"), (False, "Only the servers of the cluster again")])
    if on:
        where = w.ask("Which servers", "Address or network that may connect, like 10.0.0.5 or 10.0.0.0/24:", check=is_address)
        nets = [where if "/" in where else where + ("/128" if ":" in where else "/32")]
        if nets[0] in mine:
            ui.say(f"{where} may connect already.")
            return
    else:
        nets = mine
        if not nets:
            ui.say("No other servers are allowed, only the ones of the cluster.")
            return
    line = [f"host all all {n} scram-sha-256   # j++" for n in nets]
    again = "runuser -u postgres -- psql -XAtqc 'SELECT pg_reload_conf();' postgres >/dev/null"
    add = "; ".join([f"cd /; for l in {' '.join(map(q, line))}; do grep -qxF \"$l\" {hba} || echo \"$l\" >> {hba}; done"] + [f"if command -v ufw >/dev/null; then ufw allow from {n} to any port 5432 proto tcp >/dev/null; fi" for n in nets] + [again])
    drop = "; ".join([f"cd /; for l in {' '.join(map(q, line))}; do grep -vxF \"$l\" {hba} > {hba}.new; cat {hba}.new > {hba}; rm -f {hba}.new; done"] + [f"if command -v ufw >/dev/null; then ufw delete allow from {n} to any port 5432 proto tcp >/dev/null; fi" for n in nets] + [again])
    do, back = (add, drop) if on else (drop, add)
    plan = []
    for m in c["members"]:
        s = far_of(m)
        if m["name"] != me and not s:
            ui.say(f"{m['name']} isn't in the list of servers any more, and it needs the same setting. Type: add a server", bad=True)
            return
        said_ = f"{'let ' + nets[0] + ' in' if on else 'let the others in no more'} (pg_hba.conf), read the settings again"
        plan.append(Run(do, undo=back, show=said_) if m["name"] == me else Run(servers.far(s, do), undo=servers.far(s, back), show=f"(on {m['name']}) {said_}"))
    carry_out(ui, f"Allow {nets[0]} to connect?" if on else "Allow only the servers of the cluster?", plan, f"{nets[0]} may connect to all servers of the cluster." if on else "Only the servers of the cluster may connect.",
              [f"It is set on all {len(c['members'])} servers, so it stays like that when another one takes over.", "Nothing restarts."])


@action("dbcluster.address")
@guided("One address for the database cluster", "Port")
def address(ui, w, target=None, **said):
    """haproxy sends programs to the server that takes changes, whichever that is."""
    from . import balance
    from .steps import is_port, need
    now = load()
    kind = next((k for k in ("patroni", "galera") if k in now), None)
    if not kind:
        ui.say("There is no database cluster here. Type: set up a galera cluster, or set up patroni")
        return
    port = "5432" if kind == "patroni" else "3306"
    groups, names = balance.groups(ui), ("db-main", "db-read") if kind == "patroni" else ("db-cluster",)
    if any(g.name in names for g in groups):
        ui.run_action("balance.status")
        return
    busy = look(ui, "sh", "-c", "ss -Hltn | awk '{print $4}' | sed 's/.*://'")[1].split()
    first = 5000 if kind == "patroni" else 3307
    at = w.ask("Port", "Programs use which port of this server?", next(str(x) for x in range(first, first + 90) if str(x) not in busy and str(x + 1) not in busy), check=lambda t: is_port(t) or (f"Port {t} is in use." if t in busy else None), given=said.get("port"))
    if not need(ui, "haproxy", "haproxy knows which server takes the changes, and sends programs there.", "haproxy"):
        return
    members = now[kind]["members"]
    if kind == "patroni":
        new = [balance.Group("db-main", at, "tcp", "roundrobin", "patroni /primary"), balance.Group("db-read", str(int(at) + 1), "tcp", "leastconn", "patroni /replica")]
        plan = []
    else:
        new = [balance.Group("db-cluster", at, "tcp", "leastconn", "mysql-check user jpp_check")]
        plan = [sql(databases.MySql("mariadb"), " ".join(f"CREATE USER IF NOT EXISTS jpp_check@{lit(m['ip'])};" for m in members), show="a database user jpp_check without any rights, that haproxy knocks with")]
    for g in new:
        g.servers = [[m["name"], f"{m['ip']}:{port}", True] for m in members]
    if carry_out(ui, "One address for the database cluster?", plan + balance.store(ui, [*groups, *new]), f"Programs use port {at} of this server." + (f" For only reading: port {int(at) + 1}." if kind == "patroni" else ""), ["When one server fails, new connections go to another one."]):
        ui.page("What is where", (f"Changing and reading:  this server, port {at}\nOnly reading:          this server, port {int(at) + 1}\n" if kind == "patroni" else f"This server, port {at}\n") + "\nWhen THIS server fails, that port is gone too. Many programs can keep a list of addresses instead:\n\n    " +
                (f"postgresql://USER@{','.join(m['ip'] for m in members)}/DATABASE?target_session_attrs=read-write" if kind == "patroni" else ", ".join(m["ip"] for m in members)) + "\n\nOr give two servers one address: type one address for two servers."
                + (f"\n\nPrograms must be allowed first, and the databases see them as coming from this server ({next((m['ip'] for m in members if m['name'] == my_name()), members[0]['ip'])}). Type: allow other servers to connect to the database" if kind == "patroni" else f"\n\nThe databases see the visits as coming from this server ({next((m['ip'] for m in members if m['name'] == my_name()), members[0]['ip'])}). So the database user must be allowed from there: type let a database user connect from another server."))


@action("dbcluster.remove")
@guided("Take the database cluster apart", "Which one")
def remove(ui, w, target=None, **said):
    now = load()
    words = {"galera": "the Galera cluster of MariaDB", "patroni": "the Patroni cluster of PostgreSQL", "redis": "the copy of Redis", "mongodb": "the replica set of MongoDB"}
    typed = getattr(ui, "typed", "").lower()
    kind = w.pick("Which one", [(k, words[k]) for k in now], given=target if target in now else next((k for k in now if k in typed), None), empty="There is no database cluster here.")
    c, me = now[kind], my_name()
    others = [(m, far_of(m)) for m in c["members"] if m["name"] != me]
    far = lambda line, what: [Run(servers.far(s, line), show=f"(on {m['name']}) {what}", fine=True, timeout=300) for m, s in others if s]  # noqa: E731
    if kind == "galera":
        plan = [*far(f"rm -f {GCONF}; systemctl restart mariadb", "leave the cluster"), Run(f"rm -f {GCONF}"), Run("systemctl restart mariadb", timeout=300)]
        rest = "Each server keeps the databases as they are now, but they go separate ways."
    elif kind == "patroni":
        unit, conf = f"patroni@{c['version']}-main", f"/etc/postgresql/{c['version']}/main"
        if f"{me}*" != leader(ui, c) + "*":
            ui.say(f"{leader(ui, c) or 'Another server'} takes the changes now. First let this one do it: type swap the leader of the database cluster", bad=True)
            return
        back = f"{{ [ ! -e {conf}/postgresql.base.conf ] || mv {conf}/postgresql.base.conf {conf}/postgresql.conf; }}; echo auto > {conf}/start.conf; systemctl disable -q --now etcd"
        plan = [*far(f"systemctl disable -q --now {unit}; systemctl disable -q --now etcd; true", "stop"), Run(f"systemctl disable -q --now {unit}; for i in $(seq 60); do pg_lsclusters -h | grep -q 'main.*online' || break; sleep 1; done; {back}; systemctl daemon-reload; systemctl start postgresql@{c['version']}-main", show="stop Patroni, and start PostgreSQL as before", timeout=300)]
        rest = "This server goes on alone, with all databases. PostgreSQL is off on the others."
    elif kind == "redis":
        plan = [*far(f"redis-cli -a \"$(sed -n 's/^requirepass //p' {dbserver.ROWN})\" --no-auth-warning REPLICAOF NO ONE; sed -i '/^replicaof /d' {dbserver.ROWN}", "stop following this server")]
        rest = "The other server keeps what it has, but gets no changes any more."
    else:
        alone = mongo('c = rs.conf(); c.members = c.members.filter(m => m.host == "' + c["members"][0]["ip"] + ":" + c["port"] + '"); c.version++; rs.reconfig(c, {force: true})')
        plan = [*far(f"docker rm -f {c['app']}", "stop MongoDB there"), Run(f"docker exec {c['app']} sh -c {q(alone)}", show="this server goes on alone")]
        rest = "This server goes on alone, with all data."
    if kind in ("patroni", "galera"):               # the one address for it would only complain from now on
        from . import balance
        rows = balance.groups(ui)
        gone = [g for g in rows if g.name in (("db-main", "db-read") if kind == "patroni" else ("db-cluster",))]
        plan += balance.without(ui, rows, gone) if gone else []
    carry_out(ui, f"Take {words[kind]} apart?", [*plan, keep(kind, None)], f"{words[kind][0].upper() + words[kind][1:]} is gone.", [rest], level=2, undoable=False)


# ---------- Galera ----------

def galera_text(name, ip, ips):
    return (f"# Written by j++: a cluster where every server takes changes\n[galera]\nwsrep_on = ON\nwsrep_provider = /usr/lib/galera/libgalera_smm.so\nwsrep_cluster_name = jpp\nwsrep_cluster_address = gcomm://{','.join(ips)}\nwsrep_node_address = {ip}\nwsrep_node_name = {name}\nwsrep_sst_method = rsync\nwsrep_slave_threads = 4\n"
            "binlog_format = ROW\ndefault_storage_engine = InnoDB\ninnodb_autoinc_lock_mode = 2\nbind-address = 0.0.0.0\n")


def galera_state(ui, c):
    rows, things = [], []
    for m in c["members"]:
        s = far_of(m)
        code, out = (0, look(ui, "sh", "-c", WSREP, root=True)[1]) if m["name"] == my_name() else servers.on(s, WSREP, True, 20) if s else (1, "")
        v = dict(ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln)
        good = v.get("wsrep_ready") == "ON" and v.get("wsrep_cluster_status") == "Primary"
        rows.append((m["name"], m["ip"], "works" if good else "DOESN'T ANSWER" if not v else f"IS ALONE: {v.get('wsrep_cluster_status', '')}" if v.get("wsrep_cluster_status") != "Primary" else v.get("wsrep_local_state_comment", "?"), f"sees {v['wsrep_cluster_size']}" if v.get("wsrep_cluster_size") else ""))
        things.append(Thing("server", m["name"], host=s["host"]) if s else None)
    bad = [r for r in rows if r[2] != "works"]
    return "## MariaDB: every server takes changes\n\n" + table(rows, ["Server", "Address", "", "Servers"], of=things) + ("" if not bad else "\n\nWhen all of them were off, type: start the database cluster again")


@action("dbcluster.galera")
@guided("A cluster where every server takes changes (Galera)", "Other servers")
def galera(ui, w, target=None, **said):
    db = engine(ui, w, ("mysql",))
    if db.service != "mariadb":
        ui.say("Galera works with MariaDB, not with MySQL.", bad=True)
        return
    if "galera" in load():
        status(ui)
        return
    if dbcopy.peers(ui, db) or dbcopy.is_copy(ui, db):
        ui.say("There is a live copy of this server. Remove it first: a server is in a cluster, or has a copy.", bad=True)
        return
    chosen = pick_servers(ui, w, 2)
    if not chosen:
        return
    got = meet(ui, chosen, db)
    if not got:
        return
    me, far = got
    names = [(my_name(), me)] + [(s["name"], ip) for s, ip in far]
    ips = [ip for _, ip in names]
    other = [f"{a}.{b}" for a, b in ask(ui, db, f"SELECT table_schema, table_name FROM information_schema.tables WHERE table_type = 'BASE TABLE' AND engine <> 'InnoDB' AND table_schema NOT IN ({', '.join(lit(x) for x in databases.SYSTEM)});")]
    bare = [f"{a}.{b}" for a, b in ask(ui, db, f"SELECT t.table_schema, t.table_name FROM information_schema.tables t LEFT JOIN information_schema.table_constraints c ON c.table_schema = t.table_schema AND c.table_name = t.table_name AND c.constraint_type = 'PRIMARY KEY' WHERE t.table_type = 'BASE TABLE' AND c.table_name IS NULL AND t.table_schema NOT IN ({', '.join(lit(x) for x in databases.SYSTEM)});")]
    ports = ["3306/tcp", "4567/tcp", "4567/udp", "4568/tcp", "4444/tcp"]
    rules = [f"allow from {ip} to any port {p.split('/')[0]} proto {p.split('/')[1]}" for _, ip in far for p in ports]
    install = dbcopy.installing("mariadb-server galera-4 rsync")
    plan = [Run(install, show="apt-get install galera-4 rsync", timeout=1200)]
    plan += [Run(servers.far(s, install), show=f"(on {s['name']}) apt-get install mariadb-server galera-4 rsync", timeout=1200) for s, _ in far]
    plan += [Run(servers.far(s, door([x for x in ips if x != ip], ports)), show=f"(on {s['name']}) let the other servers in") for s, ip in far] + router.allow(ui, *rules)
    plan += [Put(GCONF, galera_text(names[0][0], me, ips), "644"), Run("systemctl stop mariadb", undo="systemctl start mariadb", timeout=300), Run("galera_new_cluster", undo="systemctl stop mariadb", show="galera_new_cluster   (this server begins)", timeout=300)]
    size = "$(mariadb -NBe \"SHOW GLOBAL STATUS LIKE 'wsrep_cluster_size'\" | cut -f2)"
    for n, (s, ip) in enumerate(far, 2):
        plan.append(Run(servers.far(s, f"set -e; systemctl stop mariadb; {far_put(GCONF, galera_text(s['name'], ip, ips))}; systemctl start mariadb; for i in $(seq 60); do [ \"{size}\" -ge {n} ] && exit 0; sleep 1; done; journalctl -q -u mariadb -n 12 -o cat --no-pager; exit 1"), undo=servers.far(s, f"rm -f {GCONF}; systemctl restart mariadb"),
                        show=f"(on {s['name']}) join, and take a copy of everything", timeout=36000))
    plan.append(keep("galera", {"members": [{"name": n, "ip": ip} for n, ip in names]}))
    lines = [dbserver.STOPS, f"The databases of this server go to {' and '.join(s['name'] for s, _ in far)}. From then on, a change on any of them is on all of them.", "When one fails, the others go on. At least half of them must work.", "They talk without encryption: use this inside your own network only."]
    lines += [f"NOT INCLUDED: tables that aren't InnoDB ({', '.join(other[:6])}). Changes in them stay on one server. To change that, open the database and type: ALTER TABLE {other[0].split('.')[1]} ENGINE=InnoDB;"] if other else []
    lines += [f"Tables without a primary key are slow, and rows can't be deleted there: {', '.join(bare[:6])}"] if bare else []
    lines += ["With an even number of servers, half of them can't decide alone when the network breaks. Three or five are better."] if len(names) % 2 == 0 else []
    if carry_out(ui, f"Make a cluster of {len(names)} servers?", plan, f"The cluster works: {', '.join(n for n, _ in names)}.", lines, undoable=False):
        ui.page("The cluster", galera_state(ui, load()["galera"]) + f"\n\nPrograms can use any of them: {', '.join(ips)}, port 3306.\n\nFor one address that always works, type: one address for the database cluster")


@action("dbcluster.start")
def start(ui, target=None):
    """After all servers were off, one has to begin: the one with the last change."""
    c = load().get("galera")
    if not c:
        ui.say("This is for a Galera cluster, and there is none here.")
        return
    ask_ = "systemctl is-active mariadb; cat /var/lib/mysql/grastate.dat 2>/dev/null; [ -d /var/lib/mysql ] && runuser -u mysql -- mariadbd --wsrep-recover --log-error=/dev/stdout 2>/dev/null | grep -o 'Recovered position.*' | tail -1"
    best, alive, silent = None, [], []
    ui.say("Asking every server for its last change...")
    for m in c["members"]:
        s = None if m["name"] == my_name() else far_of(m)
        first = look(ui, "systemctl", "is-active", "mariadb")[1] if m["name"] == my_name() else servers.on(s, "systemctl is-active mariadb", True, 20)[1] if s else ""
        if first.split()[:1] == ["active"]:
            alive.append(m["name"])
            continue
        out = look(ui, "sh", "-c", ask_, root=True, timeout=60)[1] if m["name"] == my_name() else servers.on(s, ask_, True, 60)[1] if s else ""
        nums = [int(x) for x in re.findall(r"(?:Recovered position: \S+?:|seqno:\s+)(-?\d+)", out)]
        if not nums:
            silent.append(m["name"])
            continue
        rank = (max(nums), "safe_to_bootstrap: 1" in out)
        if best is None or rank > best[0]:
            best = (rank, m, s)
    line = lambda s, x: x if s is None else servers.far(s, x)  # noqa: E731
    if alive:
        plan = [Run(line(None if m["name"] == my_name() else far_of(m), "systemctl restart mariadb"), show=f"(on {m['name']}) start again", timeout=36000) for m in c["members"] if m["name"] not in alive and (m["name"] == my_name() or far_of(m))]
        if not plan:
            ui.page("Databases on several servers", galera_state(ui, c))
            return
        carry_out(ui, "Start the servers that are off?", plan, "They are in the cluster again.", [f"{', '.join(alive)} still work{'s' if len(alive) == 1 else ''}. The others take what they missed."], undoable=False)
        return
    if silent or not best:
        ui.say(f"{', '.join(silent) or 'Nobody'} doesn't answer. One of them may have the last changes, so start that server first.", bad=True)
        return
    _, m, s = best
    begin = "sed -i 's/safe_to_bootstrap: 0/safe_to_bootstrap: 1/' /var/lib/mysql/grastate.dat; systemctl reset-failed mariadb; galera_new_cluster"
    plan = [Run(line(s, begin), show=f"(on {m['name']}) galera_new_cluster", timeout=300)]
    plan += [Run(line(None if x["name"] == my_name() else far_of(x), "systemctl reset-failed mariadb; systemctl start mariadb"), show=f"(on {x['name']}) start and join", timeout=36000) for x in c["members"] if x is not m]
    carry_out(ui, "Start the database cluster again?", plan, "The cluster works again.", [f"{m['name']} has the last change, so it begins. The others take from it what they miss."], undoable=False)


# ---------- Patroni ----------

def patroni_text(name, ip, ver, words, settings):
    return f"""# Written by j++: PostgreSQL on several servers, with Patroni
scope: "{ver}-main"
namespace: /jpp/
name: "{name}"

etcd3:
  host: 127.0.0.1:2379

restapi:
  listen: "{ip}:8008"
  connect_address: "{ip}:8008"
  authentication:
    username: jpp
    password: "{words[2]}"

bootstrap:
  dcs:
    ttl: 30
    loop_wait: 10
    retry_timeout: 10
    maximum_lag_on_failover: 1048576
    postgresql:
      use_pg_rewind: true
      use_slots: true
      remove_data_directory_on_rewind_failure: true
      remove_data_directory_on_diverged_timelines: true
      parameters:
""" + "".join(f"        {k}: \"{v}\"\n" for k, v in settings.items()) + f"""
postgresql:
  listen: "*:5432"
  connect_address: "{ip}:5432"
  use_unix_socket: true
  data_dir: /var/lib/postgresql/{ver}/main
  bin_dir: /usr/lib/postgresql/{ver}/bin
  config_dir: /etc/postgresql/{ver}/main
  pgpass: /var/lib/postgresql/{ver}-main.pgpass
  create_replica_methods:
    - basebackup
  basebackup:
    checkpoint: fast
  authentication:
    replication:
      username: jpp_cluster
      password: "{words[0]}"
    superuser:
      username: postgres
    rewind:
      username: jpp_rewind
      password: "{words[1]}"
  parameters:
    unix_socket_directories: /var/run/postgresql/
    logging_collector: "on"
    log_directory: /var/log/postgresql
    log_filename: postgresql-{ver}-main.log
"""


def etcd_text(name, ip, names):
    return (f"# Written by j++: the servers of the database cluster agree here on who takes the changes\nETCD_NAME=\"{name}\"\nETCD_DATA_DIR=\"/var/lib/etcd/jpp\"\nETCD_LISTEN_CLIENT_URLS=\"http://127.0.0.1:2379\"\nETCD_ADVERTISE_CLIENT_URLS=\"http://127.0.0.1:2379\"\nETCD_LISTEN_PEER_URLS=\"https://{ip}:2380\"\nETCD_INITIAL_ADVERTISE_PEER_URLS=\"https://{ip}:2380\"\n"
            f"ETCD_PEER_AUTO_TLS=\"true\"\nETCD_INITIAL_CLUSTER=\"{','.join(f'{n}=https://{i}:2380' for n, i in names)}\"\nETCD_INITIAL_CLUSTER_STATE=\"new\"\nETCD_INITIAL_CLUSTER_TOKEN=\"jpp-database\"\n")


def members(ui, c):
    ok, out = look(ui, "patronictl", "-c", f"/etc/patroni/{c['version']}-main.yml", "list", "-f", "json", root=True, timeout=40)
    try:
        return json.loads(out[out.index("["):]) if ok else []
    except ValueError:
        return []


def leader(ui, c):
    return next((m["Member"] for m in members(ui, c) if m.get("Role") == "Leader"), "")


def patroni_state(ui, c):
    seen = {m["Member"]: m for m in members(ui, c)}
    rows, things = [], []
    for m in c["members"]:
        x, s = seen.get(m["name"]), far_of(m)
        late = str((x or {}).get("Lag in MB", "") or "0")
        rows.append((m["name"], m["ip"], "DOESN'T ANSWER" if not x else "takes the changes" if x["Role"] == "Leader" else ("copy, up to date" if late == "0" else f"copy, {late} MB behind") if x["State"] in ("streaming", "running") else f"copy, {x['State']}"))
        things.append(Thing("server", m["name"], host=s["host"]) if s else None)
    return "## PostgreSQL: one takes the changes, another one takes over by itself\n\n" + (table(rows, ["Server", "Address", ""], of=things) if seen else "Patroni doesn't answer on this server. Type: what's wrong with " + f"patroni@{c['version']}-main")


@action("dbcluster.patroni")
@guided("PostgreSQL that goes on when a server fails (Patroni)", "Other servers")
def patroni(ui, w, target=None, **said):
    db = engine(ui, w, ("postgres",))
    if "patroni" in load():
        status(ui)
        return
    if dbcopy.peers(ui, db) or dbcopy.is_copy(ui, db):
        ui.say("There is a live copy of this server. Remove it first, then set up the cluster.", bad=True)
        return
    if ask(ui, db, "SHOW port;")[0][0] != "5432":
        ui.say("PostgreSQL has another port than 5432 here. Change it back first: type change the port of the database", bad=True)
        return
    chosen = pick_servers(ui, w, 2)
    if not chosen:
        return
    got = meet(ui, chosen, db)
    if not got:
        return
    me, far = got
    names = [(my_name(), me)] + [(s["name"], ip) for s, ip in far]
    if len({n for n, _ in names}) < len(names):
        ui.say(f"A server in the list has the same name as this one ({names[0][0]}). Give it another name in the list first.", bad=True)
        return
    ver, ips = package_of(ui, db).split("-")[1], [ip for _, ip in names]
    folder, data = f"/etc/postgresql/{ver}/main", f"/var/lib/postgresql/{ver}/main"
    words = [strong_password(24) for _ in range(3)]
    must = ("max_connections", "max_worker_processes", "max_locks_per_transaction", "max_prepared_transactions", "max_wal_senders", "max_replication_slots", "wal_level", "track_commit_timestamp")
    settings = {r[0]: r[1] for r in ask(ui, db, f"SELECT name, setting FROM pg_settings WHERE name IN ({', '.join(lit(x) for x in must)});")}
    settings["wal_level"] = settings.get("wal_level", "replica") if settings.get("wal_level") == "logical" else "replica"
    hba = (read(ui, f"{folder}/pg_hba.conf") or "").rstrip("\n") + "\n\n# j++: the servers of the database cluster\n" + "".join(f"host replication jpp_cluster {ip}/32 scram-sha-256\nhost all jpp_rewind {ip}/32 scram-sha-256\n" for ip in ips) + "host replication jpp_cluster 127.0.0.1/32 scram-sha-256\n"
    unit, yml = f"patroni@{ver}-main", f"/etc/patroni/{ver}-main.yml"
    ports = ["5432/tcp", "8008/tcp", "2380/tcp"]
    pack = f"postgresql-{ver} patroni etcd-server etcd-client python3-etcd"
    # Debian starts what it installs. etcd and patroni get their settings first
    install = f"{dbcopy.installing(pack)}; systemctl stop etcd patroni 2>/dev/null; true"
    again = f"install -d /etc/systemd/system/{unit}.service.d && printf '[Unit]\\nAfter=etcd.service\\nWants=etcd.service\\n[Service]\\nRestart=on-failure\\nRestartSec=5\\nTimeoutSec=120\\n' > /etc/systemd/system/{unit}.service.d/jpp.conf && systemctl daemon-reload"

    def prepare(name, ip):
        return f"set -e; {far_put('/etc/default/etcd', etcd_text(name, ip, names))}; install -d -m 755 /etc/patroni; {far_put(yml, patroni_text(name, ip, ver, words, settings))}; chown root:postgres {yml}; chmod 640 {yml}; {again}; systemctl enable -q etcd; systemctl restart --no-block etcd"
    old = f"{data}.before-cluster"
    make = (f"DO $$ BEGIN CREATE ROLE jpp_cluster; EXCEPTION WHEN duplicate_object THEN NULL; END $$; DO $$ BEGIN CREATE ROLE jpp_rewind; EXCEPTION WHEN duplicate_object THEN NULL; END $$; ALTER ROLE jpp_cluster LOGIN REPLICATION PASSWORD {lit(words[0])}; ALTER ROLE jpp_rewind LOGIN PASSWORD {lit(words[1])}; "
            "GRANT EXECUTE ON FUNCTION pg_catalog.pg_ls_dir(text, boolean, boolean), pg_catalog.pg_stat_file(text, boolean), pg_catalog.pg_read_binary_file(text), pg_catalog.pg_read_binary_file(text, bigint, bigint, boolean) TO jpp_rewind;")
    wait = "for i in $(seq 60); do ETCDCTL_API=3 etcdctl --command-timeout=2s endpoint health >/dev/null 2>&1 && exit 0; sleep 1; done; journalctl -q -u etcd -n 10 -o cat --no-pager; exit 1"
    ctl = f"patronictl -c {yml} list -f json"
    plan = [Run(install, show=f"apt-get install {pack}", timeout=1200)] + [Run(servers.far(s, install), show=f"(on {s['name']}) apt-get install {pack}", timeout=1200) for s, _ in far]
    plan += [Run(servers.far(s, door([x for x in ips if x != ip], ports)), show=f"(on {s['name']}) let the other servers in") for s, ip in far] + router.allow(ui, *[f"allow from {ip} to any port {p.split('/')[0]} proto tcp" for _, ip in far for p in ports])
    plan += [Run(servers.far(s, prepare(s["name"], ip)), undo=servers.far(s, "systemctl disable -q --now etcd; rm -rf /var/lib/etcd/jpp"), show=f"(on {s['name']}) settings for etcd and Patroni") for s, ip in far]
    plan += [Run(prepare(*names[0]), undo="systemctl disable -q --now etcd; rm -rf /var/lib/etcd/jpp", show="settings for etcd and Patroni here"), Run(wait, show="wait until the servers agree with each other", timeout=130),
             sql(db, make, undo="DROP OWNED BY jpp_rewind; DROP ROLE IF EXISTS jpp_cluster, jpp_rewind;", show="database users for the cluster itself"), Put(f"{folder}/pg_hba.conf", hba, "640"), Run(f"cp -p {folder}/postgresql.conf {folder}/postgresql.conf.before-cluster", show="keep the settings of now"),
             Run(f"systemctl stop postgresql@{ver}-main && echo manual > {folder}/start.conf && systemctl daemon-reload", undo=f"[ ! -e {folder}/postgresql.base.conf ] || mv {folder}/postgresql.base.conf {folder}/postgresql.conf; echo auto > {folder}/start.conf; systemctl daemon-reload; systemctl start postgresql@{ver}-main", show="stop PostgreSQL, Patroni starts it from now on", timeout=300),
             Run(f"systemctl enable -q {unit}; systemctl start {unit}; for i in $(seq 90); do {ctl} 2>/dev/null | grep -q '\"Leader\"' && {ctl} | grep -q '\"running\"' && exit 0; sleep 1; done; journalctl -q -u {unit} -n 15 -o cat --no-pager; exit 1", undo=f"systemctl disable -q --now {unit}; sleep 3", show=f"systemctl start {unit}", timeout=150)]
    for s, ip in far:
        rules = f"install -d -o postgres -g postgres {folder}/conf.d; {far_put(folder + '/pg_hba.conf', hba)}; chown postgres:postgres {folder}/pg_hba.conf; chmod 640 {folder}/pg_hba.conf"
        join = (f"set -e; [ -d {folder} ] || pg_createcluster {ver} main; systemctl stop postgresql@{ver}-main; echo manual > {folder}/start.conf; systemctl daemon-reload; tar x -C {folder}; {rules}; rm -rf {old}; [ ! -d {data} ] || mv {data} {old}; systemctl enable -q {unit}; systemctl start {unit}; "
                f"for i in $(seq 36000); do {ctl} 2>/dev/null | tr '}}' '\\n' | grep '\"{s['name']}\"' | grep -Eq '\"(streaming|running)\"' && exit 0; systemctl is-active -q {unit} || break; sleep 1; done; journalctl -q -u {unit} -n 15 -o cat --no-pager; exit 1")
        plan.append(Run(f"tar c -C {folder} conf.d | " + servers.far(s, join), show=f"(on {s['name']}) join, and take a copy of everything", timeout=36000))
    plan.append(keep("patroni", {"version": ver, "members": [{"name": n, "ip": ip} for n, ip in names]}))
    lines = [dbserver.STOPS, f"The databases go to {' and '.join(s['name'] for s, _ in far)} too. One server takes the changes. When it fails, another one takes over within half a minute.", "Patroni starts and stops PostgreSQL from now on. More than half of the servers must work."]
    lines += ["Three or five servers are better than an even number."] if len(names) % 2 == 0 else []
    if carry_out(ui, f"Make a cluster of {len(names)} servers?", plan, "The cluster works.", lines, undoable=False):
        ui.page("The cluster", patroni_state(ui, load()["patroni"]) + f"\n\nPrograms must find the server that takes the changes. Many can keep a list:\n\n    postgresql://USER@{','.join(ips)}/DATABASE?target_session_attrs=read-write\n\nFor the others, type: one address for the database cluster\n\nPrograms on other servers must be allowed first. Type: allow other servers to connect to the database")


@action("dbcluster.switch")
def switch(ui, target=None, **said):
    if load().get("galera") and not load().get("patroni"):
        ui.say("In a Galera cluster every server takes changes, so there is nothing to swap.")
    elif not load().get("patroni"):
        from .steps import ACTIONS
        ACTIONS["dbcopy.swap"](ui, target, **said)
    else:
        lead(ui, target, **said)


@guided("Let another server of the cluster take the changes", "Which server")
def lead(ui, w, target=None, **said):
    c = load()["patroni"]
    now = members(ui, c)
    top = next((m["Member"] for m in now if m["Role"] == "Leader"), "")
    to = w.pick("Which server", [(m["Member"], f"{m['Member']}   {m.get('Host', '')}") for m in now if m["Role"] != "Leader" and m["State"] in ("streaming", "running")], given=said.get("server") or target, empty="No other server is ready.")
    carry_out(ui, f"Let {to} take the changes?", [Run(f"patronictl -c /etc/patroni/{c['version']}-main.yml switchover {c['version']}-main --leader {q(top)} --candidate {q(to)} --force", undo=f"patronictl -c /etc/patroni/{c['version']}-main.yml switchover {c['version']}-main --leader {q(to)} --candidate {q(top)} --force", timeout=120)],
              f"{to} takes the changes now, and {top} is a copy.", ["Nothing is lost. Programs lose their connection for some seconds."])


# ---------- Redis on a second server ----------

def redis_word(ui):
    return (re.findall(r"(?m)^requirepass (\S+)", read(ui, dbserver.ROWN) or "") or re.findall(r"(?m)^requirepass (\S+)", read(ui, dbserver.RCONF) or "") or [""])[0]


def redis_info(ui):
    word = redis_word(ui)
    return dict(re.findall(r"(?m)^(\w+):(.*?)\r?$", look(ui, "sh", "-c", (f"REDISCLI_AUTH={q(word)} " if word else "") + "redis-cli info replication", root=True)[1]))


def redis_state(ui, c):
    info = redis_info(ui)
    if info.get("role") == "slave":
        return f"## Redis\n\nThis server is the copy of {info.get('master_host')}. " + ("It is up to date." if info.get("master_link_status") == "up" else "IT DOESN'T REACH IT.")
    rows = []
    for m in c["members"][1:]:
        line = next((v for k, v in info.items() if k.startswith("slave") and f"ip={m['ip']}," in v), "")
        p = dict(x.split("=", 1) for x in line.split(",") if "=" in x)
        behind = int(info.get("master_repl_offset") or 0) - int(p.get("offset") or 0)
        rows.append((m["name"], m["ip"], "NOT CONNECTED" if not p else "up to date" if p.get("state") == "online" and behind < 1000 else f"{p.get('state')}, {behind} bytes behind"))
    return "## Redis\n\n" + table([(my_name(), c["members"][0]["ip"], "the main one"), *rows], ["Server", "Address", ""])


@action("redis.replica")
@guided("A live copy of Redis on another server", "Which server")
def redis_replica(ui, w, target=None, **said):
    if not system.unit_exists("redis-server"):
        ui.say("Redis isn't installed here. Type: install redis")
        return
    info = redis_info(ui)
    if info.get("role") == "slave":
        if w.pick("What now", [("see", "See how it is"), ("main", "Use this copy as the main Redis")]) == "see":
            ui.page("Redis", redis_state(ui, {"members": []}))
            return
        word = redis_word(ui)
        carry_out(ui, "Use this copy as the main Redis?", [Run((f"REDISCLI_AUTH={q(word)} " if word else "") + "redis-cli REPLICAOF NO ONE", show="redis-cli REPLICAOF NO ONE"), Run(f"sed -i '/^replicaof /d' {dbserver.ROWN}")], "This Redis takes changes now.", [f"Do this when {info.get('master_host')} is gone for good, or stopped."], level=2, undoable=False)
        return
    now = load().get("redis")
    chosen = servers.pick(ui, w, said.get("server") or target, name="Which server", one=True)
    if now and chosen["name"] in [m["name"] for m in now["members"]]:
        ui.page("Redis", redis_state(ui, now))
        return
    got = addresses(ui, chosen, None, "echo keys $(redis-cli dbsize 2>/dev/null | grep -oE '[0-9]+')")
    if not got:
        return
    me, peer, out = got
    if (re.findall(r"(?m)^keys (\d+)", out) or ["0"])[0] != "0":
        ui.say(f"The Redis on {chosen['name']} has keys of its own. They would be lost, so I don't touch it.", bad=True)
        return
    word, new = redis_word(ui), False
    if not word:
        word, new = strong_password(24), True
    far_conf = f"# Written by j++: a live copy of the Redis at {me}\nreplicaof {me} 6379\nmasterauth {word}\nrequirepass {word}\nreplica-read-only yes\n"
    there = f"set -e; {far_put(dbserver.ROWN, far_conf)}; chgrp redis {dbserver.ROWN}; chmod 640 {dbserver.ROWN}; grep -q '^include {dbserver.ROWN}' {dbserver.RCONF} || echo 'include {dbserver.ROWN}' >> {dbserver.RCONF}; systemctl restart redis-server; for i in $(seq 30); do REDISCLI_AUTH={word} redis-cli info replication | grep -q 'master_link_status:up' && exit 0; sleep 1; done; tail -n 8 /var/log/redis/redis-server.log; exit 1"
    plan = [*dbserver.redis_steps(ui, {"bind": "* -::*", "requirepass": word, "masterauth": word}, secret=True), *router.allow(ui, f"allow from {peer} to any port 6379 proto tcp"), Run(servers.far(chosen, installing("redis-server")), show=f"(on {chosen['name']}) apt-get install redis-server", timeout=600),
            Run(servers.far(chosen, there), show=f"(on {chosen['name']}) follow this server", timeout=300), keep("redis", {"members": (now["members"] if now else [{"name": my_name(), "ip": me}]) + [{"name": chosen["name"], "ip": peer}]})]
    lines = ["The copy can only be read."] + (["Redis gets a password now, because it can be reached from outside. Your programs need it too: it is shown at the end."] if new else []) + ([] if system.have("ufw") and "active" in look(ui, "ufw", "status", root=True)[1].split("\n")[0].replace("inactive", "") else ["The firewall is off, so everybody in your network reaches the port of Redis, and only the password protects it."])
    if carry_out(ui, f"Keep a live copy of Redis on {chosen['name']}?", plan, f"{chosen['name']} has a live copy of Redis.", lines, undoable=False) and new:
        ui.page("The password of Redis", f"Password   {word}\n\nEnter it in the settings of every program that uses Redis. Until then they don't work.\n\nIf this server fails, open j++ on {chosen['name']} and type: set up a redis replica. There you can make it the main one.")


# ---------- MongoDB ----------

def mongo(js):
    return f"mongosh --quiet -u \"$MONGO_INITDB_ROOT_USERNAME\" -p \"$MONGO_INITDB_ROOT_PASSWORD\" --authenticationDatabase admin --eval {q(js)}"


def mongo_state(ui, c):
    ok, out = containers.ask(ui, "exec", c["app"], "sh", "-c", mongo("rs.status().members.forEach(m => print('M', m.name, m.stateStr, m.optimeDate ? Math.round((Date.now() - m.optimeDate) / 1000) : ''))"))
    seen = {m[0].split(":")[0]: m[1] for m in re.findall(r"(?m)^M (\S+) (.+?) ?\d*$", out)}
    words = {"PRIMARY": "takes the changes", "SECONDARY": "copy, up to date", "STARTUP2": "takes its first copy", "RECOVERING": "catches up"}
    return "## MongoDB\n\n" + (table([(m["name"], m["ip"], words.get(seen.get(m["ip"], ""), "DOESN'T ANSWER")) for m in c["members"]], ["Server", "Address", ""]) if ok else f"{c['app']} doesn't answer. Type: what's wrong with {c['app']}")


@action("otherdb.cluster")
@guided("MongoDB on three servers (replica set)", "Which one", "Other servers")
def mongo_set(ui, w, target=None, **said):
    from . import otherdb
    rows = [r for r in otherdb.there(ui) if r[1] == "mongodb"] if system.have("docker") else []
    if not rows:
        ui.say("MongoDB isn't here yet. Type: install mongodb")
        return
    if load().get("mongodb"):
        status(ui)
        return
    app = rows[0][0] if len(rows) == 1 else w.pick("Which one", [r[0] for r in rows], given=target)
    chosen = pick_servers(ui, w, 2)
    if not chosen:
        return
    ok, out = containers.ask(ui, "inspect", app)
    d = json.loads(out)[0]
    port = next((b[0]["HostPort"] for k, b in (d["HostConfig"]["PortBindings"] or {}).items() if k.startswith("27017") and b), "27017")
    env = "".join(f"{e}\n" for e in d["Config"]["Env"] if e.startswith("MONGO_INITDB_"))
    image, me, far = d["Config"]["Image"], None, []
    for s in chosen:
        got = addresses(ui, s, None, f"docker ps -a --format '{{{{.Names}}}}' 2>/dev/null | grep -qx {app} && echo taken")
        if not got:
            return
        if "taken" in got[2].split():
            ui.say(f"{s['name']} has an app called {app} already. I don't touch it.", bad=True)
            return
        me = got[0]
        far.append((s, got[1]))
    ips = [me] + [ip for _, ip in far]
    old = (re.findall(r"Description=Only (\S+) may reach", read(ui, f"/etc/systemd/system/jpp-guard-{app}.service") or "") or [""])[0]
    key = re.sub(r"[^A-Za-z0-9]", "", strong_password(80))            # MongoDB takes only the signs of base64
    keyfile = f"docker run --rm -i -v {app}-key:/key --entrypoint sh {image} -c 'cat > /key/keyfile && chmod 400 /key/keyfile && chown -R 999:999 /key'"

    def run(extra=""):
        return f"docker run -d --name {app} --restart unless-stopped --label jpp.database=mongodb -p {port}:27017 -v {app}-data:/data/db -v {app}-key:/key:ro {extra}{image} --replSet jpp --keyFile /key/keyfile --bind_ip_all"
    plan, wait = [], f"for i in $(seq 60); do docker exec {app} mongosh --quiet --eval 'db.hello().ok' 2>/dev/null | grep -q 1 && exit 0; sleep 1; done; docker logs --tail 10 {app}; exit 1"
    for s, ip in far:
        guard = otherdb.guard_steps(app, [27017], ",".join(sorted({x for x in ips + ([old] if old else []) if x != ip})))
        plan += [Run(servers.far(s, "command -v docker >/dev/null || { export DEBIAN_FRONTEND=noninteractive; apt-get update -q; apt-get -o DPkg::Lock::Timeout=600 install -y docker.io; }; docker pull -q " + image), show=f"(on {s['name']}) docker pull {image}", timeout=2400), Run(servers.far(s, keyfile), data=key, show=f"(on {s['name']}) the common key"),
                 Run(servers.far(s, run()), undo=servers.far(s, f"docker rm -f {app}"), show=f"(on {s['name']}) docker run {image} --replSet jpp"), *[Run(servers.far(s, g.shell), show=f"(on {s['name']}) only the other servers may reach it", fine=True) for g in guard], Run(servers.far(s, wait), show=f"(on {s['name']}) wait until it answers", timeout=100)]
    members_ = ", ".join(f"{{_id: {n}, host: '{ip}:{port}', priority: {2 if n == 0 else 1}}}" for n, ip in enumerate(ips))
    begin = 'rs.initiate({_id: "jpp", members: [' + members_ + ']})'
    ready = 'print(rs.status().members.filter(m => m.stateStr == "PRIMARY" || m.stateStr == "SECONDARY").length)'
    plan += [Run(keyfile, data=key, show="the common key"), Run(f"docker stop {app} && docker rename {app} {app}-before-set", undo=f"docker rename {app}-before-set {app}; docker start {app}", timeout=120), Run(run("--env-file /dev/stdin "), data=env, undo=f"docker rm -f {app}", show=f"docker run {image} --replSet jpp"),
             *otherdb.guard_steps(app, [27017], ",".join(sorted({x for x in ips[1:] + ([old] if old else [])}))), Run(wait, show="wait until it answers", timeout=100), Run(f"docker exec {app} sh -c {q(mongo(begin))}", show="rs.initiate(...): tell them about each other"),
             Run(f"for i in $(seq 120); do [ \"$(docker exec {app} sh -c {q(mongo(ready))} | tail -1)\" = {len(ips)} ] && exit 0; sleep 2; done; exit 1", show="wait until every server has its copy", timeout=300), Run(f"docker rm {app}-before-set"),
             keep("mongodb", {"app": app, "port": port, "members": [{"name": n, "ip": ip} for n, ip in zip([my_name(), *[s["name"] for s, _ in far]], ips)]})]
    user = (re.findall(r"MONGO_INITDB_ROOT_USERNAME=(.*)", env) or ["admin"])[0]
    if carry_out(ui, f"Run {app} on {len(ips)} servers?", plan, "The replica set works.", ["MongoDB is off for a moment. Its data stays, and goes to the other servers too.", "One takes the changes. When it fails, another one takes over by itself.", "The servers talk without encryption: use this inside your own network only."], undoable=False):
        ui.page("The replica set", mongo_state(ui, load()["mongodb"]) + f"\n\nPrograms need all addresses:\n\n    mongodb://{user}:PASSWORD@{','.join(f'{ip}:{port}' for ip in ips)}/?replicaSet=jpp")

