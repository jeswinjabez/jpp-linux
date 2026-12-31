"""MongoDB and other databases. Debian has no packages for them, so they run as apps in Docker, from the images of
their makers. Each one gets a password, keeps its data in a volume, and starts with the server."""

import re
import time
from . import containers, system
from .containers import port_free, step
from .steps import Run, action, carry_out, guided, is_address, is_name, is_port, lines_of, look, q, table
from .things import Thing

BACKUPS = "/var/backups/jpp/databases"
# image, port, folder of the data, settings ({u} the name, {w} the password), memory it needs in MB, console, backup (writes to the screen), restore (reads from there)
KINDS = {
    "mongodb": {"name": "MongoDB", "image": "mongo:8", "port": 27017, "data": "/data/db", "user": "admin", "env": {"MONGO_INITDB_ROOT_USERNAME": "{u}", "MONGO_INITDB_ROOT_PASSWORD": "{w}"}, "memory": 500, "what": "documents",
                "console": "mongosh --quiet -u \"$MONGO_INITDB_ROOT_USERNAME\" -p \"$MONGO_INITDB_ROOT_PASSWORD\" --authenticationDatabase admin",
                "backup": "mongodump --quiet --archive --gzip -u \"$MONGO_INITDB_ROOT_USERNAME\" -p \"$MONGO_INITDB_ROOT_PASSWORD\" --authenticationDatabase admin",
                "restore": "mongorestore --quiet --archive --gzip --drop -u \"$MONGO_INITDB_ROOT_USERNAME\" -p \"$MONGO_INITDB_ROOT_PASSWORD\" --authenticationDatabase admin", "url": "mongodb://{u}:PASSWORD@{ip}:{port}/"},
    "influxdb": {"name": "InfluxDB", "image": "influxdb:2", "port": 8086, "data": "/var/lib/influxdb2", "user": "admin", "memory": 300, "what": "measurements over time", "console": "influx v1 shell",
                 "env": {"DOCKER_INFLUXDB_INIT_MODE": "setup", "DOCKER_INFLUXDB_INIT_USERNAME": "{u}", "DOCKER_INFLUXDB_INIT_PASSWORD": "{w}", "DOCKER_INFLUXDB_INIT_ORG": "home", "DOCKER_INFLUXDB_INIT_BUCKET": "data"}, "url": "http://{ip}:{port}"},
    "elasticsearch": {"name": "Elasticsearch", "image": "elasticsearch:8.17.0", "port": 9200, "data": "/usr/share/elasticsearch/data", "user": "elastic", "memory": 2000, "what": "searching in much text", "console": "bash",
                      "env": {"ELASTIC_PASSWORD": "{w}", "discovery.type": "single-node", "ES_JAVA_OPTS": "-Xms512m -Xmx512m"}, "url": "https://{ip}:{port}"},
    "couchdb": {"name": "CouchDB", "image": "couchdb:3", "port": 5984, "data": "/opt/couchdb/data", "user": "admin", "memory": 200, "what": "documents, that phones can sync", "console": "bash", "env": {"COUCHDB_USER": "{u}", "COUCHDB_PASSWORD": "{w}"}, "url": "http://{ip}:{port}/_utils"},
    "neo4j": {"name": "Neo4j", "image": "neo4j:5", "port": 7474, "more": [7687], "data": "/data", "user": "neo4j", "memory": 1000, "what": "things and how they belong together", "console": "bash -c 'cypher-shell -u neo4j -p \"${NEO4J_AUTH#neo4j/}\"'", "env": {"NEO4J_AUTH": "neo4j/{w}"}, "url": "http://{ip}:{port}"},
    "clickhouse": {"name": "ClickHouse", "image": "clickhouse/clickhouse-server:24.8", "port": 8123, "data": "/var/lib/clickhouse", "user": "admin", "memory": 1000, "what": "statistics over many rows", "console": "clickhouse-client --user \"$CLICKHOUSE_USER\" --password \"$CLICKHOUSE_PASSWORD\"",
                   "env": {"CLICKHOUSE_USER": "{u}", "CLICKHOUSE_PASSWORD": "{w}", "CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT": "1"}, "url": "http://{ip}:{port}/play"},
    "cassandra": {"name": "Cassandra", "image": "cassandra:5.0", "port": 9042, "data": "/var/lib/cassandra", "user": "", "memory": 2000, "what": "very many rows on many servers", "console": "cqlsh", "env": {"MAX_HEAP_SIZE": "512M", "HEAP_NEWSIZE": "128M"}, "url": "{ip}:{port}"},
    "sqlserver": {"name": "Microsoft SQL Server", "image": "mcr.microsoft.com/mssql/server:2022-latest", "port": 1433, "data": "/var/opt/mssql", "user": "sa", "memory": 2000, "what": "programs made for Windows", "console": "bash -c '/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P \"$MSSQL_SA_PASSWORD\"'",
                  "env": {"ACCEPT_EULA": "Y", "MSSQL_SA_PASSWORD": "{w}", "MSSQL_PID": "Express"}, "url": "{ip},{port}", "note": "It is no free software. By going on you agree to the licence of Microsoft: go.microsoft.com/fwlink/?linkid=857698"},
    "oracle": {"name": "Oracle", "image": "container-registry.oracle.com/database/free:latest", "port": 1521, "data": "/opt/oracle/oradata", "user": "system", "memory": 2500, "what": "programs made for Oracle", "console": "bash -c 'sqlplus system/\"$ORACLE_PWD\"@localhost/FREEPDB1'", "own": 54321, "slow": 900, "ready": "DATABASE IS READY TO USE",
               "env": {"ORACLE_PWD": "{w}"}, "url": "{ip}:{port}/FREEPDB1", "note": "It is no free software. This gets Oracle Database Free from Oracle itself. By going on you agree to the licence of Oracle: oracle.com/downloads/licenses/oracle-free-license.html"},
}


def there(ui):
    """[(app, kind, runs, image, port)] of the databases that run as apps."""
    ok, out = containers.ask(ui, "ps", "-a", "--filter", "label=jpp.database", "--format", "{{.Names}}\t{{.Label \"jpp.database\"}}\t{{.State}}\t{{.Image}}\t{{.Ports}}")
    return [tuple(r) for r in (ln.split("\t") for ln in out.splitlines()) if len(r) == 5] if ok else []


@action("otherdb.new")
@guided("Install MongoDB or another database", "Which one", "Name", "Who may reach it", "Password")
def new(ui, w, target=None, **said):
    typed = getattr(ui, "typed", "").lower()
    kind = w.pick("Which one", [(k, f"{d['name']}   for {d['what']}") for k, d in KINDS.items()], given=next((k for k, d in KINDS.items() if k in typed.replace(" ", "") or k[:5] in typed or d["name"].lower() in typed), None))
    d = KINDS[kind]
    if not containers.docker_here(ui, f"Debian has no package for {d['name']}, so it runs as an app in Docker."):
        return
    image = d["image"]
    if kind == "mongodb" and " avx " not in (look(ui, "grep", "-m1", "^flags", "/proc/cpuinfo")[1] + " ") and system.run(["uname", "-m"])[1].strip() == "x86_64":
        image = "mongo:4.4"         # newer ones need a processor with AVX
    if kind == "oracle":
        image = w.pick("Which image", [(image, "Oracle Database Free, from Oracle   (up to 2 processors, 2 GB memory and 12 GB data)"), ("", "Another one, that I have a licence for")]) or \
            w.ask("Its name", "Name of the image, like container-registry.oracle.com/database/enterprise:19.3.0.0", check=lambda t: None if re.fullmatch(r"[\w./:@-]{4,200}", t) else "Like container-registry.oracle.com/database/enterprise:19.3.0.0")
    name = w.ask("Name", "A name for it:", kind, check=lambda t: is_name(t) or (f"There's already an app called {t}." if containers.inspect(ui, t) else None))
    port = w.ask("Port", "At which port?", next(str(p) for p in range(d["port"], d["port"] + 50) if port_free(ui, p)), check=lambda t: is_port(t) or (None if port_free(ui, int(t)) else f"Port {t} is in use already."))
    who = w.pick("Who may reach it", [("", "Only programs on this server"), ("net", "Others too")])
    net = w.ask("Which servers", "Address or network that may connect, like 10.0.0.5 or 10.0.0.0/24:", check=is_address) if who else ""
    word, made = w.password(who=d["user"]) if d["user"] else ("", False)
    if d["user"] and (len(word) < 8 or re.search(r"[\s/:@\"'\\$]", word)):
        ui.say("For this database: at least 8 characters, without spaces and without / : @ $ \\ or quotes", bad=True)
        return
    total = int(re.search(r"MemTotal:\s+(\d+)", open("/proc/meminfo").read()).group(1)) // 1024
    env = {k: v.format(u=d["user"], w=word) for k, v in d["env"].items()}
    ports = [(int(port), d["port"])] + [(p, p) for p in d.get("more", [])]
    # Docker opens ports past the firewall, so what others may reach is said by address there
    where = "" if who else "127.0.0.1:"
    args = f"run -d --name {name} --restart unless-stopped --label jpp.database={kind} " + " ".join(f"-p {where}{o}:{i}" for o, i in ports) + f" -v {name}-data:{d['data']} --env-file /dev/stdin {image}"
    plan = [step(ui, f"pull {image}", timeout=2400, show=f"docker pull {image}"), step(ui, args, undo=f"rm -f {name}", data="".join(f"{k}={v}\n" for k, v in env.items()), show=f"docker {args}   (with the password)")]
    if d.get("own"):                # its programs run as a user of their own, who must be allowed to write there
        plan.insert(1, Run(f"docker volume create {name}-data >/dev/null && chown {d['own']}:{d['own']} \"$(docker volume inspect -f '{{{{.Mountpoint}}}}' {name}-data)\"", show=f"docker volume create {name}-data"))
    if kind == "elasticsearch":
        plan.insert(0, Run("echo 'vm.max_map_count = 262144' > /etc/sysctl.d/60-jpp-elasticsearch.conf && sysctl -q -p /etc/sysctl.d/60-jpp-elasticsearch.conf", show="sysctl vm.max_map_count=262144"))
    if net:
        plan += guard_steps(name, [i for _, i in ports], net)
    # asked at its own address: at 127.0.0.1, Docker answers even while the database is still getting ready
    ip = "$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' " + name + ")"
    ready = f"docker logs {name} 2>&1 | grep -q {q(d['ready'])}" if d.get("ready") else f"timeout 2 bash -c \"exec 3<>/dev/tcp/{ip}/{d['port']}\" 2>/dev/null"
    lives = "$(docker inspect -f '{{.State.Restarting}}{{.State.Running}}' " + name + ")"
    plan.append(Run(f"for i in $(seq {d.get('slow', 90)}); do [ \"{lives}\" = falsetrue ] || break; {ready} && exit 0; sleep 1; done; docker logs --tail 15 {name} 2>&1; exit 1",
                    show=f"wait until port {port} answers", timeout=d.get("slow", 90) + 150))
    lines = [d["note"]] if d.get("note") else []
    lines += [f"It needs about {d['memory']} MB of memory. This server has {total} MB." + (" That is too little." if total < d["memory"] * 1.2 else "")] if total < d["memory"] * 3 else []
    lines += [f"Only {net} may connect."] if net else []
    if carry_out(ui, f"Install {d['name']}?", plan, f"{d['name']} runs at port {port}. Next: back up {name}", lines):
        ip = "127.0.0.1" if not who else own(ui)
        ui.page(d["name"], f"Address    {d['url'].format(u=d['user'], ip=ip, port=port)}\n" + (f"Name       {d['user']}\nPassword   {word}\n\nWrite the password down now." if made else f"Name       {d['user']}" if d["user"] else "It asks for no password, so only let servers in that you trust.") + f"\n\nIts data is in the volume {name}-data.")


def own(ui):
    from .dbserver import address
    return address(ui)


def guard_steps(name, ports, net):
    """Docker sends visitors past ufw. This lets only these networks (with commas between them) through to the app, also after a restart."""
    unit = f"/etc/systemd/system/jpp-guard-{name}.service"
    rule = f"-p tcp -m conntrack --ctorigdstport {ports[0]}"
    # each new rule goes to the top: first "nobody", then those who may, before it. The app itself may use its own address too
    lines = [f"{rule} -j DROP", f"{rule} -i docker0 -j RETURN", *[f"{rule} -s {n} -j RETURN" for n in net.split(",")]]
    start = "; ".join(f"iptables -C DOCKER-USER {ln} 2>/dev/null || iptables -I DOCKER-USER {ln}" for ln in lines)
    stop = "; ".join(f"iptables -D DOCKER-USER {ln}" for ln in lines)
    return [Run(f"[ ! -e {unit} ] || systemctl stop jpp-guard-{name}; cat > {unit} <<'E'\n[Unit]\nDescription=Only {net} may reach {name} (j++)\nAfter=docker.service\nPartOf=docker.service\n\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/bin/sh -c '{start}'\nExecStop=/bin/sh -c '{stop}'\n\n[Install]\nWantedBy=docker.service\nE\nsystemctl daemon-reload && systemctl enable -q --now jpp-guard-{name}",
                undo=f"systemctl disable -q --now jpp-guard-{name}; rm -f {unit}; systemctl daemon-reload", show=f"iptables: only {net} may reach it")]


def pick(ui, w, given, only=None):
    rows = [r for r in there(ui) if not only or only(KINDS.get(r[1], {}))]
    name = w.pick("Which one", list(zip([r[0] for r in rows], lines_of([(r[0], KINDS.get(r[1], {}).get("name", r[1]), "runs" if r[2] == "running" else "OFF") for r in rows]))), given=given, empty="No other databases are here yet. Type: install mongodb")
    return next(r for r in rows if r[0] == name)


@action("otherdb.list")
def show(ui, target=None):
    rows = there(ui) if system.have("docker") else []
    ui.page("Other databases", table([(n, KINDS.get(k, {}).get("name", k), "runs" if s == "running" else "OFF", containers.ports_in_words(p), i) for n, k, s, i, p in rows], ["Name", "", "", "Port", "Image"], of=[Thing("otherdb", r[0], running=r[2] == "running") for r in rows]) or
            "There are none yet. j++ can install MongoDB, InfluxDB, Elasticsearch, CouchDB, Neo4j, ClickHouse, Cassandra, Microsoft SQL Server and Oracle.\n\nType: install mongodb")


@action("otherdb.console")
@guided("Ask another database yourself", "Which one")
def console(ui, w, target=None, **said):
    name, kind, state, _, _ = pick(ui, w, target)
    ui.interactive(f"docker exec -it {name} sh -c {q(KINDS[kind]['console'])}", root=containers.root_for("docker"), note="Type exit, or press Ctrl+D, to come back.")


@action("otherdb.backup")
@guided("Back up another database", "Which one")
def backup(ui, w, target=None, **said):
    name, kind, state, _, _ = pick(ui, w, target)
    d, stamp = KINDS[kind], time.strftime("%Y%m%d-%H%M%S")
    if d.get("backup"):
        if state != "running":
            ui.say(f"{name} is off. Type: start app {name}", bad=True)
            return
        path = f"{BACKUPS}/{name}-{stamp}.archive.gz"
        plan = [Run(f"install -d -m 700 {BACKUPS}"), Run(f"set -o pipefail; docker exec {name} sh -c {q(d['backup'])} > {path} && [ -s {path} ] && chmod 600 {path}", undo=f"rm -f {path}", show=f"docker exec {name} mongodump ... > {path}", timeout=7200)]
        lines = ["It goes on working meanwhile."]
    else:
        path = f"{BACKUPS}/{name}-{stamp}.tar.gz"
        off = [Run(f"docker stop {name}", undo=f"docker start {name}", timeout=120)] if state == "running" else []
        plan = [Run(f"install -d -m 700 {BACKUPS}"), *off, Run(f"tar czf {path} -C \"$(docker volume inspect -f '{{{{.Mountpoint}}}}' {name}-data)\" . && chmod 600 {path}", undo=f"rm -f {path}", show=f"tar czf {path}   (its data)", timeout=7200), *([Run(f"docker start {name}")] if off else [])]
        lines = ["It is off for a moment, so that everything fits together."] if off else []
    carry_out(ui, f"Back up {name}?", plan, f"{name} is backed up in {path}.", lines)


@action("otherdb.restore")
@guided("Bring back a backup of another database", "Which one", "Which backup")
def restore(ui, w, target=None, **said):
    name, kind, state, _, _ = pick(ui, w, target)
    ok, out = look(ui, "sh", "-c", f"ls -1t {BACKUPS}/{name}-*.archive.gz {BACKUPS}/{name}-*.tar.gz 2>/dev/null", root=True)
    files = [f for f in out.splitlines() if f.startswith("/") and re.search(rf"/{re.escape(name)}-\d{{8}}-\d{{6}}\.", f)]
    path = w.pick("Which backup", [(f, re.sub(r".*-(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)\..*", r"\1-\2-\3 \4:\5", f)) for f in files], empty=f"There is no backup of {name} yet. Type: back up {name}")
    if path.endswith(".archive.gz"):
        plan = [Run(f"docker exec -i {name} sh -c {q(KINDS[kind]['restore'])} < {path}", timeout=7200)]
    else:
        vol = f"\"$(docker volume inspect -f '{{{{.Mountpoint}}}}' {name}-data)\""
        plan = [Run(f"docker stop {name}", undo=f"docker start {name}", timeout=120), Run(f"v={vol}; find \"$v\" -mindepth 1 -delete && tar xzf {path} -C \"$v\"", timeout=7200, show=f"tar xzf {path}"), Run(f"docker start {name}")]
    carry_out(ui, f"Bring back this backup of {name}?", plan, f"{name} is as it was in the backup.", ["What changed since then is lost. This can't be undone."], level=2, name=name, undoable=False)


@action("otherdb.remove")
@guided("Remove another database", "Which one", "Its data")
def remove(ui, w, target=None, **said):
    name, kind, _, _, _ = pick(ui, w, target)
    keep = w.yes("Its data", "Keep it. It is there again when you install it with the same name", "Delete it for good")
    unit = f"/etc/systemd/system/jpp-guard-{name}.service"
    plan = [step(ui, f"rm -f {name}")] + ([] if keep else [step(ui, f"volume rm {name}-data")]) + [Run(f"[ ! -e {unit} ] || {{ systemctl disable -q --now jpp-guard-{name}; rm -f {unit}; systemctl daemon-reload; }}")]
    carry_out(ui, f"Remove {KINDS[kind]['name']} ({name})?", plan, f"{name} is gone.", ["Its data stays."] if keep else ["All its data is deleted for good."], level=1 if keep else 2, name=None if keep else name, undoable=False)


