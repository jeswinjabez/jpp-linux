"""Containers: well-known apps, ready to start. Each needs only a port and a place for its data."""
import re
import time

from . import router, system
from .containers import apps, docker_here, inspect, port_free
from .form import strong_password
from .steps import Put, Run, action, carry_out, guided, is_port, look, q, table
from .things import Thing

ENV = "/etc/jpp/shop"
MAKE = "make one up"
# name: (title, what it is, image, port inside, usual port here, folders inside, settings, more for "docker run", what to do first)
# settings: {name: value}. A value MAKE is a password that j++ makes, a text that ends with ? is asked.
SHOP = {
    "vaultwarden": ("Vaultwarden", "passwords for a family or team, works with the Bitwarden apps", "vaultwarden/server:latest", 80, 8201, ["/data"], {}, "", "Make your account in the browser. The Bitwarden apps need https: send a website to it, and get a free certificate"),
    "uptime-kuma": ("Uptime Kuma", "is everything up? With nice status pages", "louislam/uptime-kuma:1", 3001, 3001, ["/app/data"], {}, "", "Make the admin account in the browser"),
    "portainer": ("Portainer", "manage containers in the browser", "portainer/portainer-ce:latest", 9000, 9000, ["/data"], {}, "-v /var/run/docker.sock:/var/run/docker.sock", "Make the admin account within 5 minutes, else restart the app"),
    "dozzle": ("Dozzle", "logs of all apps in the browser", "amir20/dozzle:latest", 8080, 8202, [], {}, "-v /var/run/docker.sock:/var/run/docker.sock:ro", "It asks for no password, so keep it for this server only"),
    "gitea": ("Gitea", "your own small GitHub", "gitea/gitea:latest", 3000, 3002, ["/data"], {}, "-p 2222:22", "Finish it in the browser. Git over SSH uses port 2222"),
    "jellyfin": ("Jellyfin", "films, series and music for the TV and phones", "jellyfin/jellyfin:latest", 8096, 8096, ["/config", "/cache"], {}, "-v /srv/media:/media", "Put films in /srv/media, and choose /media in the browser"),
    "navidrome": ("Navidrome", "your own music streaming", "deluan/navidrome:latest", 4533, 4533, ["/data"], {}, "-v /srv/music:/music:ro", "Put music in /srv/music. Make the admin account in the browser"),
    "audiobookshelf": ("Audiobookshelf", "audio books and podcasts", "advplyr/audiobookshelf:latest", 80, 8203, ["/config", "/metadata"], {}, "-v /srv/audiobooks:/audiobooks", "Put books in /srv/audiobooks"),
    "photoprism": ("PhotoPrism", "your photos, searchable", "photoprism/photoprism:latest", 2342, 2342, ["/photoprism/storage"], {"PHOTOPRISM_ADMIN_PASSWORD": MAKE, "PHOTOPRISM_DATABASE_DRIVER": "sqlite"}, "-v /srv/photos:/photoprism/originals", "Log in as admin. Put photos in /srv/photos"),
    "home-assistant": ("Home Assistant", "lamps, heating and other devices at home", "homeassistant/home-assistant:stable", 8123, 8123, ["/config"], {}, "", "Make the account in the browser"),
    "adguard-home": ("AdGuard Home", "blocks advertising for the whole network", "adguard/adguardhome:latest", 3000, 3003, ["/opt/adguardhome/work", "/opt/adguardhome/conf"], {}, "-p 53:53/tcp -p 53:53/udp", "Finish it in the browser, and keep port 3000 for the web page. Then use this server as DNS in your router"),
    "nginx-proxy-manager": ("Nginx Proxy Manager", "sends domains to apps, with certificates, in the browser", "jc21/nginx-proxy-manager:latest", 81, 81, ["/data", "/etc/letsencrypt"], {}, "-p 80:80 -p 443:443", "Make the admin account in the browser. It needs ports 80 and 443, so not together with nginx"),
    "n8n": ("n8n", "connects apps and does chores by itself", "n8nio/n8n:latest", 5678, 5678, ["/home/node/.n8n"], {"N8N_SECURE_COOKIE": "false"}, "", "Make the account in the browser"),
    "freshrss": ("FreshRSS", "news of many websites in one place", "freshrss/freshrss:latest", 80, 8204, ["/var/www/FreshRSS/data", "/var/www/FreshRSS/extensions"], {"CRON_MIN": "13,43"}, "", "Finish it in the browser, with SQLite as database"),
    "syncthing": ("Syncthing", "keeps folders of your computers the same", "syncthing/syncthing:latest", 8384, 8384, ["/var/syncthing"], {}, "-p 22000:22000/tcp -p 22000:22000/udp", "Set a password first, in its settings"),
    "mealie": ("Mealie", "recipes and a plan for the week", "hkotel/mealie:latest", 9000, 9925, ["/app/data"], {"ALLOW_SIGNUP": "false"}, "", "Log in as changeme@example.com with MyPassword, and change both"),
    "memos": ("Memos", "short notes, like a private Twitter", "neosmemo/memos:stable", 5230, 5230, ["/var/opt/memos"], {}, "", "The first account is the admin"),
    "vikunja": ("Vikunja", "to-do lists, also for a team", "vikunja/vikunja:latest", 3456, 3456, ["/app/vikunja/files", "/db"], {"VIKUNJA_DATABASE_PATH": "/db/vikunja.db", "VIKUNJA_SERVICE_JWTSECRET": MAKE, "VIKUNJA_SERVICE_PUBLICURL": "ADDRESS"}, "--user 0", "Make your account in the browser"),
    "actual": ("Actual Budget", "where does the money go?", "actualbudget/actual-server:latest", 5006, 5006, ["/data"], {}, "", "Choose a password in the browser. It needs https from other computers"),
    "stirling-pdf": ("Stirling PDF", "join, split, sign and change PDF files", "stirlingtools/stirling-pdf:latest", 8080, 8205, ["/configs"], {}, "", "Its first login is admin with stirling, and it asks for a new password"),
    "it-tools": ("IT Tools", "many small helpers for computer people", "corentinth/it-tools:latest", 80, 8206, [], {}, "", "Nothing, just open it"),
    "excalidraw": ("Excalidraw", "a white board to draw on", "excalidraw/excalidraw:latest", 80, 8207, [], {}, "", "Nothing, just open it"),
    "changedetection": ("changedetection.io", "tells you when a web page changes", "dgtlmoon/changedetection.io:latest", 5000, 5005, ["/datastore"], {}, "", "Set a password in its settings"),
    "homepage": ("Homepage", "one start page for all your services", "ghcr.io/gethomepage/homepage:latest", 3000, 3004, ["/app/config"], {"HOMEPAGE_ALLOWED_HOSTS": "*"}, "", "Its settings are text files in its folder"),
    "paperless": ("Paperless", "scans and letters, searchable", "paperlessngx/paperless-ngx:latest", 8000, 8208, ["/usr/src/paperless/data", "/usr/src/paperless/media"], {"PAPERLESS_ADMIN_USER": "admin", "PAPERLESS_ADMIN_PASSWORD": MAKE, "PAPERLESS_SECRET_KEY": MAKE, "PAPERLESS_REDIS": "redis://HELPER:6379"}, "-v /srv/scans:/usr/src/paperless/consume", "Log in as admin. Put scans in /srv/scans"),
    "jenkins": ("Jenkins", "builds and tests your programs by itself", "jenkins/jenkins:lts", 8080, 8211, ["/var/jenkins_home"], {}, "", "It asks for a first password: that stands in its log. Type: logs of app jenkins"),
    "sonarqube": ("SonarQube", "finds mistakes in the code of your programs", "sonarqube:community", 9000, 9001, ["/opt/sonarqube/data", "/opt/sonarqube/extensions"], {"SONAR_ES_BOOTSTRAP_CHECKS_DISABLE": "true"}, "", "Log in as admin with admin, and it asks for a new password. It needs 2 GB of memory, and a tenth of the disk must be free"),
    "rabbitmq": ("RabbitMQ", "passes messages between programs", "rabbitmq:4-management", 15672, 15672, ["/var/lib/rabbitmq"], {"RABBITMQ_DEFAULT_USER": "admin", "RABBITMQ_DEFAULT_PASS": MAKE}, "--hostname rabbitmq -p 5672:5672", "Log in as admin with this password. Programs use port 5672"),
    "kafka": ("Kafka", "passes very many messages between programs", "apache/kafka:latest", 9092, 9092, ["/var/lib/kafka/data"], {"KAFKA_NODE_ID": "1", "KAFKA_PROCESS_ROLES": "broker,controller", "KAFKA_LISTENERS": "PLAINTEXT://:9092,CONTROLLER://:9093",
              "KAFKA_ADVERTISED_LISTENERS": "PLAINTEXT://HOSTPORT", "KAFKA_CONTROLLER_LISTENER_NAMES": "CONTROLLER", "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP": "CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT", "KAFKA_CONTROLLER_QUORUM_VOTERS": "1@localhost:9093",
              "KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR": "1", "KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR": "1", "KAFKA_TRANSACTION_STATE_LOG_MIN_ISR": "1", "KAFKA_LOG_DIRS": "/var/lib/kafka/data"}, "", "Give this address to your programs. It asks for no password"),
    "rustfs": ("RustFS", "your own S3 storage, works like MinIO", "rustfs/rustfs:latest", 9001, 9011, ["/data"], {"RUSTFS_ACCESS_KEY": "admin", "RUSTFS_SECRET_KEY": MAKE, "RUSTFS_CONSOLE_ENABLE": "true"}, "-p 9010:9000", "Log in as admin with this password. Programs use port 9010"),
    "vault": ("HashiCorp Vault", "keeps the passwords of programs", "hashicorp/vault:latest", 8200, 8212, ["/vault/file"], {"VAULT_LOCAL_CONFIG": '{"storage":{"file":{"path":"/vault/file"}},"listener":[{"tcp":{"address":"0.0.0.0:8200","tls_disable":true}}],"ui":true,"disable_mlock":true}'}, "--cap-add IPC_LOCK",
              "In the browser it makes its keys: keep them well, without them nobody can open it after a restart"),
    "jaeger": ("Jaeger", "shows where the time goes in your programs", "jaegertracing/jaeger:latest", 16686, 16686, [], {}, "-p 4317:4317 -p 4318:4318", "Let your programs send to port 4317 or 4318 (OpenTelemetry)"),
    "loki": ("Loki", "keeps the logs of many programs, for Grafana", "grafana/loki:latest", 3100, 3100, ["/loki"], {}, "", "Give this address to Grafana, as a data source of the kind Loki. It has no page of its own"),
    "minecraft": ("Minecraft server", "for up to 20 players (Java Edition)", "itzg/minecraft-server:latest", 25565, 25565, ["/data"], {"EULA": "TRUE", "MEMORY": "2G"}, "", "In Minecraft: Multiplayer, Add Server, and this address. With this you accept Minecraft's licence (EULA)"),
}
HELPERS = {"paperless": "redis:7"}
ALONE = {"dozzle", "portainer", "syncthing", "jaeger", "kafka"}    # better not open to everybody
COMMAND = {"vault": "server"}                                      # what comes after the name of the image
NO_PAGE = {"minecraft": "Done (", "kafka": "Kafka Server started"}  # these have no web page: what they write when they are ready
PAGE = {"rustfs": "rustfs/console/"}                               # where its page is, when it isn't at the start
ALSO = {"minio": "rustfs", "s3": "rustfs", "tracing": "jaeger", "hashicorp": "vault"}


def shop_of(image):
    """Which of these is this image?"""
    return next((k for k, v in SHOP.items() if v[2].rsplit(":", 1)[0] == re.sub(r"[:@][^/]*$", "", image).removeprefix("docker.io/")), None)


@action("shop.list")
def show(ui, target=None):
    here = {}
    if system.have("docker"):
        for name, image, state, _, _ in apps(ui):
            if shop_of(image):
                here[shop_of(image)] = (name, "running" if state == "running" else "stopped")
    ui.page("Ready-made apps", "To start one, type: start a ready-made app\n\n" + table([(k, v[1], here[k][1] if k in here else "") for k, v in SHOP.items()], ["App", "What it is", "Here"], of=[Thing("shopapp", k, here=here[k][0] if k in here else "") for k in SHOP]))


@action("shop.new")
@guided("Start a ready-made app", "Which one", "Name", "Port", "Who may reach it")
def new(ui, w, target=None, **said):
    typed = getattr(ui, "typed", "").lower()
    asked = re.sub(r"[\s_-]+", "-", typed)
    given = target if target in SHOP else next((k for k in SHOP if re.search(rf"\b{re.escape(k)}\b", asked) or SHOP[k][0].lower() in typed), None) or next((k for word, k in ALSO.items() if re.search(rf"\b{word}\b", typed)), None)
    key = w.pick("Which one", [(k, f"{v[0]}   {v[1]}") for k, v in SHOP.items()], given=given)
    title, what, image, inside, usual, folders, settings, more, first = SHOP[key]
    if not docker_here(ui, "Ready-made apps run in containers, with Docker."):
        return
    taken = [r[0] for r in apps(ui)]
    name = w.ask("Name", "Name for the app:", key if key not in taken else "", check=lambda t: (None if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,40}", t) else "Letters, digits, dots and dashes only.") or (f"There's already an app called {t}." if t in taken else None))
    free = next((p for p in [usual, *range(8210, 8290)] if port_free(ui, p)), usual)
    port = w.ask("Port", "On which port of this server?", str(free), check=lambda t: is_port(t) or (None if port_free(ui, t) else f"Port {t} is in use already."))
    everybody = [("", "Everybody who can reach this server"), ("127.0.0.1:", "Only this server   (then send a website to it)")]
    where = w.pick("Who may reach it", everybody[::-1] if key in ALONE else everybody)
    others = re.findall(r"-p (\d+):", more)
    busy = [p for p in dict.fromkeys(others) if not port_free(ui, p)]
    if busy:
        ui.say(f"{title} also needs port {' and '.join(busy)}, and something else uses {'that' if len(busy) == 1 else 'those'}. To see what, type: what uses port {busy[0]}", bad=True)
        return
    from .dbserver import address
    here = address(ui) if not where else "127.0.0.1"
    made, env = {}, {}
    helper = f"{name}-helper" if key in HELPERS else ""
    for k, v in settings.items():
        if v == MAKE:
            v = strong_password(24)
            if re.search(r"PASS|SECRET_KEY$", k):
                made[k] = v
        env[k] = v.replace("ADDRESS", f"http://{here}:{port}/").replace("HELPER", helper).replace("HOSTPORT", f"{here}:{port}")
    file = f"{ENV}/{name}.env"
    net = f"--network {name}-net" if helper else ""
    volumes = " ".join(f"-v {name}-{f.strip('/').split('/')[-1].lower()}:{f}" for f in folders)
    mine = re.findall(r"-v (/srv/\S+?):", more)
    args = " ".join(x for x in (f"--name {name} --restart unless-stopped -p {where}{port}:{inside}", volumes, more, net, f"--env-file {file}" if env else "", image, COMMAND.get(key, "")) if x)
    pull = "docker pull -q "
    plan = [Run(pull + image, timeout=1800, explain=lambda out: "The download didn't work. Is this server on the internet?" if re.search(r"timeout|no such host|refused|EOF|reset", out) else None)]
    if mine:
        plan.append(Run(f"mkdir -p {' '.join(mine)}"))
    if env:
        plan += [Run(f"install -d -m 700 {ENV}"), Put(file, "".join(f"{k}={v}\n" for k, v in env.items()), "600", secret=bool(made or MAKE in settings.values()))]
    if helper:
        plan += [Run(f"docker network create {name}-net", undo=f"docker network rm {name}-net"), Run(f"docker run -d --name {helper} --restart unless-stopped {net} {HELPERS[key]}", undo=f"docker rm -f {helper}", timeout=600)]
    plan.append(Run(f"docker run -d {args}", undo=f"docker rm -f {name}", explain=lambda out: "Something else uses one of its ports." if "already allocated" in out or "in use" in out else None))
    if where == "" and "53:53" in more:
        plan += router.allow(ui, "allow 53")
    kept = ", ".join(f"{name}-{f.strip('/').split('/')[-1].lower()}" for f in folders)
    lines = [f"{title}: {what}.", f"Its data is kept in {kept}{' and ' + ', '.join(mine) if mine else ''}." if kept or mine else "It keeps no data."]
    if where == "":
        lines.append(f"Docker opens port {port} itself, also when the firewall is on.")
    if key == "portainer":
        lines.append("Careful: whoever can log in there can do everything on this server.")
    if not carry_out(ui, f"Start {title}?", plan, f"{title} is started.", lines, undo_what=f"Remove {title} again (its data stays)"):
        return
    ui.say(f"Waiting until {title} answers...")
    ok = False
    for _ in range(60):
        ok, out = look(ui, "sh", "-c", f"curl -s -m 3 -o /dev/null http://127.0.0.1:{port}/" if key not in NO_PAGE else f"docker logs {q(name)} 2>&1 | grep -qF {q(NO_PAGE[key])}")
        seen = inspect(ui, name)
        state, again = seen.get("State", {}), seen.get("RestartCount") or 0
        if ok or again > 3 or not state.get("Running") and _ > 3:
            break
        time.sleep(2)
    url = f"{here}:{port}" if key in NO_PAGE else f"http://{here}:{port}/{PAGE.get(key, '')}".rstrip("/")
    text = f"Address     {url}\n" + "".join(f"{'Password' if len(made) == 1 else k}    {v}\n" for k, v in made.items()) + f"\nFirst: {first}."
    if made:
        text += "\n\nWrite the password down now. It is also in " + file + ", which only root can read."
    if not ok and (again > 1 or not state.get("Running")):
        ui.say(f"{title} stopped right away. Type: why did app {name} stop", bad=True)
    ui.page(title, ("" if ok else "It stops again and again.\n\n" if again > 1 else "It isn't ready yet. Big apps need a few minutes the first time.\n\n") + text, things=Thing("app", name, running=bool(state.get("Running"))))
