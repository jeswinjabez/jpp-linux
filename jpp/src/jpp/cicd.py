"""Building and rolling out: images for several processors, playbooks of Ansible, Terraform, runners for GitHub and GitLab,
and the names of a domain at Cloudflare."""
import glob
import json
import os
import platform
import re
import time
import urllib.error
import urllib.request

from . import history, registry, servers, system
from .containers import engine, is_image, root_for
from .steps import Put, Run, Stop, action, carry_out, guided, is_host, is_url, lines_of, look, matches, need, q, read, table, there
from .things import Thing

# ---------- images for several processors ----------

KINDS = [("linux/amd64", "Usual servers and PCs (amd64)"), ("linux/arm64", "ARM servers, Raspberry Pi 4 and 5, Apple (arm64)"), ("linux/arm/v7", "Older Raspberry Pi (arm/v7)"),
         ("linux/riscv64", "RISC-V (riscv64)"), ("linux/ppc64le", "IBM Power (ppc64le)"), ("linux/s390x", "IBM Z (s390x)")]
BUILDER, BUILDKIT = "jpp", "/etc/jpp/buildkit.toml"


@action("images.many")
@guided("An image for several processors", "Which folder", "For which processors", "Where to", "Name")
def many(ui, w, target=None, **said):
    e = engine(ui)
    folder = w.path("Which folder", "Folder with the Dockerfile?", "folder", given=said.get("path") or target,
                    check=lambda t: there(t) or (None if glob.glob(t + "/Dockerfile") + glob.glob(t + "/Containerfile") else "There's no Dockerfile in that folder."))
    which = w.pick("For which processors", [("linux/amd64,linux/arm64", "Usual servers and ARM servers   (amd64 and arm64)"), ("linux/amd64,linux/arm64,linux/arm/v7", "These, and older Raspberry Pi   (also arm/v7)"), *[(k, "Only " + t) for k, t in KINDS]])
    where = w.pick("Where to", [(r, f"To the registry {r}") for r in registry.known(ui)] + [("", "To a file here, which docker load and podman load can read")], hint="One image for several processors can only be used from a registry or a file.")
    short = re.sub(r"[^a-z0-9._-]", "-", os.path.basename(folder.rstrip("/")).lower())
    name = w.ask("Name", "Name for the image, with its version:", short + ":1.0", check=is_image)
    full = f"{where}/{name}" if where else name
    file = os.path.join(os.path.dirname(folder.rstrip("/")) or "/", re.sub(r"[^\w.-]", "-", name) + ".tar") if not where else ""
    foreign = [k for k in which.split(",") if k != {"x86_64": "linux/amd64", "aarch64": "linux/arm64", "armv7l": "linux/arm/v7"}.get(platform.machine())]
    if foreign:
        # Debian 13 calls it qemu-user-binfmt, Debian 12 qemu-user-static with binfmt-support
        ok, out = look(ui, "apt-cache", "policy", "qemu-user-binfmt")
        package = "qemu-user-binfmt" if ok and re.search(r"Candidate: \d", out) else "qemu-user-static binfmt-support"
        if not need(ui, package, "QEMU runs programs of other processors here, so that the image can be built for them.", package.split()[0]):
            return
    if e == "podman":
        lines = [f"podman manifest rm {q(full)} 2>/dev/null; podman build --platform {which} --manifest {q(full)} {q(folder)}",
                 f"podman manifest push --all {q(full)} docker://{q(full)}" if where else f"podman manifest push --all {q(full)} oci-archive:{q(file)}"]
        cmd = " && ".join(lines)
    else:
        if not system.installed("docker-buildx-plugin") and not need(ui, "docker-buildx", "docker-buildx builds images for several processors."):
            return
        conf = "".join(f'[registry."{r}"]\n  ca = ["/etc/docker/certs.d/{r}/ca.crt"]\n' for r in registry.known(ui) if os.path.exists(f"/etc/docker/certs.d/{r}/ca.crt"))
        if (read(ui, BUILDKIT) or "") != "# Written by j++, for docker buildx\n" + conf or look(ui, "docker", "buildx", "inspect", BUILDER, root=root_for("docker"))[0] is False:
            if not carry_out(ui, "Prepare the builder?", [Put(BUILDKIT, "# Written by j++, for docker buildx\n" + conf, "644"), Run(f"docker buildx rm {BUILDER} 2>/dev/null; docker buildx create --name {BUILDER} --driver docker-container --driver-opt network=host --config {BUILDKIT}", root=root_for("docker"), undo=f"docker buildx rm {BUILDER}")],
                             "The builder is ready", ["Docker builds for other processors in a container of its own, called buildx_buildkit_jpp0."]):
                return
        cmd = f"docker buildx build --builder {BUILDER} --platform {which} -t {q(full)} " + ("--push" if where else f"--output type=oci,dest={q(file)}") + f" {q(folder)}"
    if not ui.confirm(f"Make {name} for {len(which.split(','))} kinds of processors?", ["Building for another processor takes much longer: it is played by a program."] * bool(foreign) + [f"This runs: {cmd}"], 1):
        return
    code = ui.interactive(cmd, root=root_for(e))
    if code:
        ui.say("Making the image didn't work. The reason was on the screen just now.", bad=True)
        return
    history.add(f"Made the image {name} for {which}", cmd)
    ui.say(f"The image is in the registry. Every server takes the one for its processor: {full}" if where else f"The image is in the file {file}")


# ---------- playbooks of Ansible ----------

HOSTS, BOOKLOG = os.path.join(history.DIR, "ansible-hosts.json"), os.path.join(history.DIR, "playbook.log")


def hosts_in(text):
    """The names after "hosts:" in a playbook."""
    found = []
    for line in re.findall(r"(?m)^\s*(?:-\s+)?hosts:\s*(.+?)\s*(?:#.*)?$", text):
        found += [n.strip("'\" ") for n in re.split(r"[,:\[\]]", line) if n.strip("'\" ")]
    return list(dict.fromkeys(n for n in found if not n.startswith(("!", "&", "{"))))


def inventory(chosen, wanted=()):
    """What Ansible knows about the servers: names and groups of the list of j++. A group of the playbook that the list
    doesn't know means all the chosen servers."""
    hosts, groups = {}, {}
    for s in chosen:
        name = s["name"] if s["host"] else "this_server"
        hosts[name] = {"ansible_host": s["host"], "ansible_port": int(s["port"]), "ansible_user": s["user"], "ansible_become": s["user"] != "root", "ansible_ssh_common_args": "-o BatchMode=yes -o StrictHostKeyChecking=accept-new"} if s["host"] else {"ansible_connection": "local"}
        for g in s["groups"]:
            groups.setdefault(re.sub(r"\W", "_", g), []).append(name)
    for g in wanted:
        if g not in ("all", "localhost", "*", "127.0.0.1", *hosts, *groups):
            groups[g] = list(hosts)
    return {"all": {"hosts": hosts, "children": {g: {"hosts": dict.fromkeys(n, {})} for g, n in groups.items()}}}


@action("play.run")
@guided("Run a playbook of Ansible", "Which playbook", "Which servers", "What")
def play(ui, w, target=None, **said):
    path = w.path("Which playbook", "Which playbook? It is a file that ends in .yml.", "file", given=said.get("path") or target)
    text = read(ui, path) or ""
    names = hosts_in(text)
    if not names:
        ui.say("This isn't a playbook: it doesn't say for which servers it is (hosts:).", bad=True)
        return
    chosen = [servers.HERE] if set(names) <= {"localhost", "127.0.0.1"} or not servers.load() else servers.pick(ui, w, said.get("server"))
    what = w.pick("What", [("try", "Only try it: show what would change"), ("do", "Do it")])
    if not need(ui, "ansible", "Ansible sets up servers after a list of steps, called a playbook.", "ansible-playbook"):
        return
    os.makedirs(history.DIR, mode=0o700, exist_ok=True)
    with open(HOSTS, "w") as f:
        json.dump(inventory(chosen, names), f, indent=1)
    who = ", ".join(s["name"] if s["host"] else "this server" for s in chosen)
    cmd = f"ansible-playbook -i {q(HOSTS)} {'--check --diff ' if what == 'try' else ''}{q(path)}"
    lines = [f"For: {who}", f"The playbook says: {', '.join(names)}"] + (["Nothing is changed. A step that needs the one before it can fail in a try."] if what == "try" else ["What a playbook changes can't be taken back by j++."])
    if not ui.confirm(f"{'Try' if what == 'try' else 'Run'} {os.path.basename(path)}?", [*lines, f"This runs: {cmd}"], 1):
        return
    began = time.time()
    code = ui.interactive(f"bash -o pipefail -c {q(f'cd {q(os.path.dirname(os.path.abspath(path)))} && ANSIBLE_NOCOLOR=1 {cmd} 2>&1 | tee {q(BOOKLOG)}')}", wait=False)
    history.add(f"{'Tried' if what == 'try' else 'Ran'} the playbook {os.path.basename(path)} for {who[:100]}", cmd, took=round(time.time() - began, 1))
    with open(BOOKLOG, errors="replace") as f:
        log = f.read()
    ui.page("The playbook worked" if not code else "The playbook didn't work everywhere", recap(log) + "\n\n## Everything it said\n\n" + log, status="health")


def recap(log):
    """The last part of what ansible-playbook says, as a table in plain words."""
    rows = []
    for name, *n in re.findall(r"(?m)^(\S+)\s+: ok=(\d+)\s+changed=(\d+)\s+unreachable=(\d+)\s+failed=(\d+)", log):
        ok, changed, away, bad = map(int, n)
        rows.append((name.replace("this_server", "this server"), "DOESN'T ANSWER" if away else f"{bad} FAILED" if bad else "worked", f"{changed} changed", f"{ok} steps done"))
    return str(table(rows)) or "It didn't get to a server."


# ---------- Terraform ----------

TERRA = "/usr/local/bin/terraform"
VERBS = {"create": "new", "update": "changed", "delete": "DELETED", "read": "read"}


def terraform(ui):
    """The program, checked with its checksum. Its name, or None."""
    name = next((p for p in ("terraform", "tofu") if system.have(p)), None)
    if name:
        return name
    arch = {"x86_64": "amd64", "aarch64": "arm64", "armv7l": "arm"}.get(platform.machine())
    if not arch or not need(ui, "curl", "curl downloads files."):
        return None
    base = "https://releases.hashicorp.com/terraform"
    ok, out = look(ui, "curl", "-fsSL", base + "/", timeout=40)
    versions = sorted({tuple(map(int, v)) for v in re.findall(r"terraform_(\d+)\.(\d+)\.(\d+)<", out)}, reverse=True)
    if not ok or not versions:
        ui.fail("I can't ask which version of Terraform is the newest", out[:300])
        return None
    v = ".".join(map(str, versions[0]))
    file = f"terraform_{v}_linux_{arch}.zip"
    if not ui.sure(f"Download Terraform {v}?", ["Terraform makes servers and other things at cloud companies, after files that describe them.", f"From: {base}/{v}/{file}", "It is free to use, but not open source.", "", "Its checksum is compared afterwards."], 1):
        return None
    ui.interactive(f"t=$(mktemp -d) && cd $t && curl -fL --retry 3 --progress-bar -O {base}/{v}/{file} && curl -fsSL {base}/{v}/terraform_{v}_SHA256SUMS | grep ' {file}$' | sha256sum -c --status && python3 -m zipfile -e {file} . && install -m 755 terraform {TERRA}; cd /; rm -r \"$t\"", root=True, wait=False)
    if not os.path.exists(TERRA):
        ui.say("The download didn't work, or the file was damaged. Try it again.", bad=True)
        return None
    return "terraform"


def planned(data):
    """[(what happens, name)] out of the plan that Terraform made."""
    rows = []
    for c in data.get("resource_changes") or []:
        acts = [a for a in c["change"]["actions"] if a not in ("no-op", "read")]
        if acts:
            rows.append(("DELETED, and made new" if {"delete", "create"} <= set(acts) else VERBS.get(acts[0], acts[0]), c["address"]))
    return sorted(rows, key=lambda r: not r[0].startswith("DELETED"))


def terra(ui, w, target, away):
    folder = w.path("Which folder", "Folder with the .tf files?", "folder", given=target, check=lambda t: there(t) or (None if glob.glob(glob.escape(t) + "/*.tf") + glob.glob(glob.escape(t) + "/*.tf.json") else "There is no .tf file in that folder."))
    name = terraform(ui)
    if not name:
        return
    ui.ready()
    plan, call = os.path.join(folder, ".jpp.tfplan"), [name, f"-chdir={folder}"]
    ui.say("Terraform looks what has to change...")
    for args in (["init", "-input=false", "-no-color"], ["plan", "-input=false", "-no-color", "-lock-timeout=30s", f"-out={plan}", *["-destroy"] * away]):
        code, out = ui.capture([*call, *args], timeout=900)
        if code:
            ui.fail("Terraform can't use this folder", out[-4000:])
            return
    try:
        _, out = ui.capture([*call, "show", "-json", plan], timeout=120)
        rows = planned(json.loads(out[out.index("{"):]))
        code, text = ui.capture([*call, "show", "-no-color", plan], timeout=120)
        if not rows:
            ui.say("There is nothing left that Terraform made here." if away else "Everything is as the files say. There is nothing to do.")
            return
        gone = [r for r in rows if r[0].startswith("DELETED")]
        ui.page(f"Terraform would do this in {os.path.basename(folder.rstrip('/'))}", str(table(rows)) + "\n\n## In the words of Terraform\n\n" + text)
        if not ui.confirm("Take away everything that Terraform made here?" if away else f"Do these {len(rows)} things?" if len(rows) > 1 else "Do this one thing?", [f"{what}: {n}" for what, n in rows[:30]] + ["..."] * (len(rows) > 30) + ["", "This can cost money at your cloud company, and j++ can't take it back."], 2 if gone else 1, "yes"):
            return
        line = f"{name} -chdir={q(folder)} apply -input=false -no-color {q(plan)}"
        code = ui.interactive(line)
        history.add(f"Terraform {'took away' if away else 'did'} {system.many(len(rows), 'thing')} in {folder}" + (" (failed)" if code else ""), line)
        ui.say("Terraform stopped with an error. It was on the screen just now." if code else "Everything Terraform made here is gone." if away else "Terraform did it. Everything is as the files say.", bad=bool(code))
    finally:
        try:
            os.unlink(plan)
        except OSError:
            pass


@action("terra.run")
@guided("Terraform: show what would change, and do it", "Which folder")
def terra_run(ui, w, target=None, **said):
    terra(ui, w, said.get("path") or target, False)


@action("terra.away")
@guided("Terraform: take away what it made", "Which folder")
def terra_away(ui, w, target=None, **said):
    terra(ui, w, said.get("path") or target, True)


# ---------- runners for GitHub and GitLab ----------

RUNNERS = "/opt/runners"
GITHUB = "https://api.github.com/repos/actions/runner/releases/latest"


def runners(ui):
    """[(kind, name, where it works for, unit)]"""
    rows = []
    for unit in system.run(["systemctl", "list-unit-files", "--plain", "--no-legend", "actions.runner.*"])[1].splitlines():
        unit = unit.split()[0].removesuffix(".service") if unit.split() else ""
        home = system.show_unit(unit, "WorkingDirectory").get("WorkingDirectory", "") if unit else ""
        where = re.search(r'"gitHubUrl":\s*"([^"]+)"', read(ui, f"{home}/.runner") or "") if home else None
        if unit:
            rows.append(("github", os.path.basename(home) or unit, where.group(1) if where else "GitHub", unit))
    for name, url in re.findall(r'(?m)^\s*name = "([^"]*)"\n\s*url = "([^"]*)"', read(ui, "/etc/gitlab-runner/config.toml") or ""):
        rows.append(("gitlab", name, url, "gitlab-runner"))
    return rows


def pick_runner(ui, w, given=None):
    rows = runners(ui)
    key = w.pick("Which one", list(zip([r[1] for r in rows], lines_of([(r[1], r[2], "on" if system.is_active(r[3]) == "active" else "OFF") for r in rows]))), given=given, empty="No runner works on this server yet. Type: add a runner")
    return next(r for r in rows if r[1] == key)


@action("runner.list")
def show_runners(ui, target=None):
    rows = runners(ui)
    ui.page("Runners: programs that do the work of GitHub or GitLab", table([(r[1], {"github": "GitHub", "gitlab": "GitLab"}[r[0]], r[2], "on" if system.is_active(r[3]) == "active" else "OFF") for r in rows], ["Name", "", "Works for", ""], of=[Thing("runner", r[1], unit=r[3]) for r in rows])
            or "No runner works on this server yet. Type: add a runner")


is_runner = matches(r"[A-Za-z0-9]([\w-]{0,40}[A-Za-z0-9])?", "Letters, digits, - and _ please.")


@action("runner.add")
@guided("Add a runner", "For whom", "Address", "Token", "Name", "How the jobs run", "Image")
def runner_add(ui, w, target=None, **said):
    asked = getattr(ui, "typed", "").lower()
    kind = w.pick("For whom", [("github", "GitHub Actions"), ("gitlab", "GitLab")], given=next((k for k in ("github", "gitlab") if k in asked), None))
    if kind == "gitlab":
        return gitlab(ui, w)
    url = w.ask("Address", "Address of the project or the organization, like https://github.com/anna/shop", check=lambda t: None if re.fullmatch(r"https://[\w.-]+(/[\w.-]+){1,2}/?", t) else "Like https://github.com/anna/shop, please.").rstrip("/")
    token = w.ask("Token", "The token from there: Settings, Actions, Runners, New runner. It is the word after --token:", secret=True, check=lambda t: None if re.fullmatch(r"[A-Z0-9]{20,60}", t) else "It is one long word of big letters and digits.")
    name = w.ask("Name", "Name for the runner:", re.sub(r"[^\w-]", "-", os.uname().nodename)[:40], check=lambda t: is_runner(t) or ("There is a runner with that name already." if os.path.exists(f"{RUNNERS}/{t}") else None))
    if not need(ui, "curl", "curl downloads files."):
        return
    arch = {"x86_64": "x64", "aarch64": "arm64", "armv7l": "arm"}.get(platform.machine())
    ok, out = look(ui, "curl", "-fsSL", GITHUB, timeout=40)
    try:
        asset = next(a for a in json.loads(out)["assets"] if re.fullmatch(rf"actions-runner-linux-{arch}-[\d.]+\.tar\.gz", a["name"]))
        address, digest = asset["browser_download_url"], asset["digest"].removeprefix("sha256:")
    except (ValueError, KeyError, StopIteration, AttributeError, TypeError):
        ui.fail("I can't ask GitHub for the newest runner", out[:300] or "There is none for this processor.")
        return
    home, user = f"{RUNNERS}/{name}", "github-runner"
    lines = ["Whoever can start jobs in this project can run programs on this server, as the person github-runner.", "For a project that everybody can see, this is dangerous: strangers can send jobs. Use it for private ones."]
    docker = os.path.exists("/var/run/docker.sock") and w.yes("How the jobs run", "They may use Docker (that is as much as being an admin)", "They may not use Docker")
    plan = [Run(f"getent passwd {user} >/dev/null || useradd --system --create-home --home-dir /var/lib/{user} --shell /bin/bash {user}"), Run(f"usermod -aG docker {user}") if docker else None,
            Run(f"install -d -o {user} -g {user} -m 750 {RUNNERS} {home}", undo=f"rm -rf {home}"),
            Run(f"curl -fsSL --retry 3 -o {home}/runner.tgz {q(address)} && echo '{digest}  {home}/runner.tgz' | sha256sum -c --status && runuser -u {user} -- tar xzf {home}/runner.tgz -C {home} && rm {home}/runner.tgz", show=f"download {os.path.basename(address)}, compare its checksum, unpack it to {home}", timeout=900),
            Run(f"cd {home} && ./bin/installdependencies.sh", show=f"{home}/bin/installdependencies.sh", timeout=600),
            Run(f"cd {home} && read -r t && ACTIONS_RUNNER_INPUT_TOKEN=$t runuser -w ACTIONS_RUNNER_INPUT_TOKEN -l {user} -c {q(f'cd {home} && ./config.sh --unattended --url {q(url)} --name {name}')}", data=token + "\n", show=f"{home}/config.sh --unattended --url {url} --name {name}   (with the token)", timeout=180,
                explain=lambda out: "GitHub doesn't accept the token. It is only valid for one hour: get a new one." if re.search(r"404|401|403|[Nn]ot ?[Ff]ound|Unauthorized|Forbidden", out) else None),
            Run(f"cd {home} && ./svc.sh install {user} && ./svc.sh start", show=f"{home}/svc.sh install {user}; {home}/svc.sh start", timeout=60)]
    carry_out(ui, f"Add the runner {name} for {url.split('/', 3)[-1]}?", plan, f"The runner {name} waits for jobs. In a workflow write: runs-on: self-hosted", lines, undoable=False)


def gitlab(ui, w):
    url = w.ask("Address", "Address of your GitLab:", "https://gitlab.com", check=is_url).rstrip("/")
    token = w.ask("Token", "The token from there: Settings, CI/CD, Runners, New runner. It starts with glrt-:", secret=True, check=lambda t: None if re.fullmatch(r"glrt-[\w.-]{15,}", t) else "It starts with glrt- and is one long word.")
    docker = os.path.exists("/var/run/docker.sock")
    how = w.pick("How the jobs run", ([("docker", "Each in a container of its own")] if docker else []) + [("shell", "Right on this server, as the person gitlab-runner")])
    image = w.ask("Image", "Which image when a job doesn't name one?", "debian:trixie", check=is_image) if how == "docker" else ""
    if not system.have("gitlab-runner"):
        _, code = system.run(["sh", "-c", ". /etc/os-release; echo $VERSION_CODENAME"])
        text = f"# Added with j++.\nTypes: deb\nURIs: https://packages.gitlab.com/runner/gitlab-runner/debian/\nSuites: {code.strip()}\nComponents: main\nSigned-By: /etc/apt/keyrings/gitlab-runner.asc\n"
        if not need(ui, "curl", "curl downloads files.") or not carry_out(ui, "Install the program from GitLab?", [Run("install -d -m 755 /etc/apt/keyrings && curl -fsSL -o /etc/apt/keyrings/gitlab-runner.asc https://packages.gitlab.com/runner/gitlab-runner/gpgkey && chmod 644 /etc/apt/keyrings/gitlab-runner.asc", undo="rm -f /etc/apt/keyrings/gitlab-runner.asc"),
                         Put("/etc/apt/sources.list.d/gitlab-runner.sources", text, "644"), Run("apt-get update -q -o Dir::Etc::sourcelist=/etc/apt/sources.list.d/gitlab-runner.sources -o Dir::Etc::sourceparts=-", timeout=120),
                         Run("DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -yq gitlab-runner", timeout=900)], "gitlab-runner is installed", ["It comes from the software source of GitLab, and gets its updates from there."], undoable=False):
            return
    env = f"CI_SERVER_URL={q(url)} RUNNER_EXECUTOR={how}" + (f" DOCKER_IMAGE={q(image)}" if image else "")
    plan = [Run(f"read -r t && CI_SERVER_TOKEN=$t {env} REGISTER_NON_INTERACTIVE=true gitlab-runner register", data=token + "\n", show=f"gitlab-runner register --url {url} --executor {how}   (with the token)", timeout=120,
                explain=lambda out: "GitLab doesn't accept the token." if re.search(r"is not valid|forbidden|403|invalid", out) else "GitLab doesn't answer at that address." if re.search(r"no such host|refused|timeout", out) else None),
            Run("systemctl enable -q --now gitlab-runner && systemctl restart gitlab-runner")]
    carry_out(ui, f"Add this server as a runner for {re.sub(r'https?://', '', url)}?", plan, "The runner waits for jobs", ["Whoever can start jobs in this project can run programs on this server."], undoable=False)


@action("runner.remove")
@guided("Remove a runner", "Which one", "Token")
def runner_remove(ui, w, target=None, **said):
    kind, name, where, unit = pick_runner(ui, w, said.get("name") or target)
    if kind == "gitlab":
        carry_out(ui, f"Remove the runner {name}?", [Run(f"gitlab-runner unregister --name {q(name)}", timeout=60), Run("systemctl restart gitlab-runner", fine=True)], f"The runner {name} is gone", [f"It worked for {where}. The program stays installed."], level=2, undoable=False)
        return
    home = f"{RUNNERS}/{name}"
    token = w.ask("Token", "The token to take it away, from the page of this runner on GitHub (Remove). Nothing removes it only here:", secret=True, optional=True, check=lambda t: None if re.fullmatch(r"[A-Z0-9]{20,60}", t) else "It is one long word of big letters and digits.")
    plan = [Run(f"cd {home} && ./svc.sh stop; ./svc.sh uninstall", show=f"{home}/svc.sh stop; {home}/svc.sh uninstall")] + ([Run(f"cd {home} && read -r t && ACTIONS_RUNNER_INPUT_TOKEN=$t runuser -w ACTIONS_RUNNER_INPUT_TOKEN -l github-runner -c {q(f'cd {home} && ./config.sh remove')}", data=token + "\n", show=f"{home}/config.sh remove   (with the token)", timeout=120)] if token else []) + [Run(f"rm -rf {home}")]
    carry_out(ui, f"Remove the runner {name}?", plan, f"The runner {name} is gone", [] if token else [f"On GitHub it stays in the list as offline until you remove it there: {where}"], level=2, undoable=False)


# ---------- the names of a domain at Cloudflare ----------

CLOUD, CLOUD_API = "/etc/jpp/cloudflare.json", "https://api.cloudflare.com/client/v4"
TYPES = [("A", "A server: its address, like 203.0.113.5"), ("AAAA", "A server: its long address (IPv6)"), ("CNAME", "Another name, like www for example.com"), ("MX", "Who takes the mail"), ("TXT", "A text, like SPF or a proof that the domain is yours")]


@system.aside
def cloud(data, method, path, body=None):
    """Ask Cloudflare. Returns (did it work, the answer or why not)."""
    request = urllib.request.Request(data.get("url", CLOUD_API) + path, json.dumps(body).encode() if body is not None else None, {"Authorization": f"Bearer {data['token']}", "Content-Type": "application/json", "User-Agent": "jpp"}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=25) as r:
            got = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            got = json.load(e)
        except ValueError:
            return False, f"Cloudflare answered with error {e.code}."
    except (OSError, ValueError) as e:
        return False, f"Cloudflare doesn't answer: {system.no_answer(e) if isinstance(e, OSError) else e}"
    if got.get("success"):
        return True, got
    return False, "; ".join(str(e.get("message", e)) for e in got.get("errors") or []) or "Cloudflare said no, without a reason."


def cloud_settings(ui, w=None):
    try:
        return json.loads(read(ui, CLOUD) or "")
    except ValueError:
        pass
    if w is None:
        ui.say("j++ has no key for Cloudflare yet. Type: add a name at cloudflare")
        raise Stop
    token = w.ask("Token", "An API token of Cloudflare that may edit the DNS of your domain. Its website makes one: My Profile, API Tokens, Edit zone DNS:", secret=True, check=lambda t: None if re.fullmatch(r"[\w-]{30,120}", t) else "It is one long word.")
    return {"token": token, "new": True}


def zones(ui, data):
    ok, got = cloud(data, "GET", "/zones?per_page=50")
    if not ok:
        ui.fail("I can't ask Cloudflare", got)
        raise Stop
    return {z["name"]: z["id"] for z in got["result"]}


def records(ui, data, zone):
    out, page = [], 1
    while page < 40:
        ok, got = cloud(data, "GET", f"/zones/{zone}/dns_records?per_page=100&page={page}")
        if not ok:
            ui.fail("I can't ask Cloudflare", got)
            raise Stop
        out += got["result"]
        if page >= (got.get("result_info") or {}).get("total_pages", 1):
            break
        page += 1
    return sorted(out, key=lambda r: (r["name"], r["type"]))


def pick_zone(ui, w, data, given=None):
    found = zones(ui, data)
    given = next((z for z in found if given and (given == z or given.endswith("." + z))), None)
    return (z := w.pick("Domain", list(found), given=given, empty="This token can't see a domain.")), found[z]


def cloud_run(ui, what, undo=None, **kw):
    """One change, done by j++ itself as admin: it reads the token from its file, so the token is on no command line."""
    return Run("/usr/bin/j++ --cloud-name " + what, undo=undo and "/usr/bin/j++ --cloud-name " + undo, timeout=60, explain=lambda out: out.strip().splitlines()[-1] if out.strip() else None, **kw)


def background(argv):
    """j++ --cloud-name add ZONE RECORD | set ZONE ID RECORD | remove ZONE ID | forget ZONE TYPE NAME CONTENT"""
    with open(CLOUD) as f:
        data = json.load(f)
    verb, zone, *more = argv
    if verb == "add":
        ok, got = cloud(data, "POST", f"/zones/{zone}/dns_records", json.loads(more[0]))
    elif verb == "set":
        ok, got = cloud(data, "PATCH", f"/zones/{zone}/dns_records/{more[0]}", json.loads(more[1]))
    elif verb == "remove":
        ok, got = cloud(data, "DELETE", f"/zones/{zone}/dns_records/{more[0]}")
    else:
        kind, name, content = more
        ok, got = cloud(data, "GET", f"/zones/{zone}/dns_records?type={kind}&name={name}")
        for r in got["result"] if ok else []:
            if r["content"].strip('"') == content.strip('"'):
                ok, got = cloud(data, "DELETE", f"/zones/{zone}/dns_records/{r['id']}")
    print("Done." if ok else got)
    return 0 if ok else 1


@action("cloud.names")
@guided("Names of a domain at Cloudflare", "Domain")
def cloud_names(ui, w, target=None, **said):
    data = cloud_settings(ui)
    domain, zone = pick_zone(ui, w, data, said.get("domain") or target)
    rows = records(ui, data, zone)
    ui.page(f"{domain} at Cloudflare", table([(r["name"], r["type"], r["content"][:70], "through Cloudflare" if r.get("proxied") else "") for r in rows], ["Name", "", "Leads to", ""], of=[Thing("cloudname", f"{r['name']} {r['type']}", id=r["id"], domain=domain) for r in rows]) or "No name yet. Type: add a name at cloudflare")


def clean(r):
    return {k: r[k] for k in ("type", "name", "content", "ttl", "proxied", "priority") if r.get(k) is not None}


@action("cloud.name")
@guided("Add or change a name at Cloudflare", "Token", "Domain", "Name", "What it is", "Leads to", "Through Cloudflare")
def cloud_name(ui, w, target=None, **said):
    data = cloud_settings(ui, w)
    was, _, kind_was = (target or "").partition(" ")
    domain, zone = pick_zone(ui, w, data, said.get("domain") or was)
    name = w.ask("Name", f"Which name? Like www, or www.{domain}. @ is {domain} itself.", given=was or None, check=lambda t: None if re.fullmatch(r"@|\*|[\w*-]+(\.[\w-]+)*", t) else "Letters, digits, dots and - please.")
    full = domain if name in ("@", domain) else name if name.endswith("." + domain) else f"{name}.{domain}"
    kind = w.pick("What it is", [(k, f"{k}   {t}") for k, t in TYPES], given=kind_was or None)
    now = [r for r in records(ui, data, zone) if r["name"] == full and r["type"] == kind]
    from .router import is_ip
    checks = {"A": lambda t: None if re.fullmatch(r"\d+(\.\d+){3}", t) and not is_ip(t) else "An address like 203.0.113.5, please.", "AAAA": lambda t: None if ":" in t and not is_ip(t) else "A long address with colons, please.", "CNAME": is_host, "MX": is_host}
    content = w.ask("Leads to", {"TXT": "The text:"}.get(kind, "Where does it lead to?"), now[0]["content"] if len(now) == 1 else "", given=said.get("ip"), check=checks.get(kind))
    proxied = kind in ("A", "AAAA", "CNAME") and w.pick("Through Cloudflare", [(False, "No: visitors come straight to the server"), (True, "Yes: Cloudflare stands in front, only for websites")], given=now[0].get("proxied") if len(now) == 1 else None)
    record = {"type": kind, "name": full, "content": content, "ttl": 1, **({"proxied": proxied} if kind in ("A", "AAAA", "CNAME") else {}), **({"priority": now[0].get("priority", 10) if now else 10} if kind == "MX" else {})}
    first = [Put(CLOUD, json.dumps({"token": data["token"]}) + "\n", "600", secret=True)] if data.get("new") else []
    change = len(now) == 1 and kind in ("A", "AAAA", "CNAME")
    if change and clean(now[0])["content"] == content and bool(now[0].get("proxied")) == proxied:
        ui.say(f"{full} leads to {content} already.")
        return
    line = f"set {zone} {now[0]['id']} {q(json.dumps(record))}" if change else f"add {zone} {q(json.dumps(record))}"
    back = f"set {zone} {now[0]['id']} {q(json.dumps(clean(now[0])))}" if change else f"forget {zone} {kind} {q(full)} {q(content)}"
    carry_out(ui, f"{'Change' if change else 'Add'} {full}?", [*first, cloud_run(ui, line, back, show=f"{kind} {full} -> {content}   (at Cloudflare)")], f"{full} leads to {content} now. It can take some minutes until everybody knows",
              ([f"Until now: {now[0]['content']}"] if change else []) + (["The token is kept on this server, readable only for an admin."] if first else []))


@action("cloud.unname")
@guided("Remove a name at Cloudflare", "Domain", "Which one")
def cloud_unname(ui, w, target=None, **said):
    data = cloud_settings(ui)
    domain, zone = pick_zone(ui, w, data, said.get("domain") or (target or "").partition(" ")[0])
    rows = records(ui, data, zone)
    given = next((r["id"] for r in rows if f"{r['name']} {r['type']}" == target), None)
    key = w.pick("Which one", list(zip([r["id"] for r in rows], lines_of([(r["name"], r["type"], r["content"][:60]) for r in rows]))), given=given, empty=f"{domain} has no name there.")
    r = next(r for r in rows if r["id"] == key)
    carry_out(ui, f"Remove {r['name']} ({r['type']})?", [cloud_run(ui, f"remove {zone} {key}", f"add {zone} {q(json.dumps(clean(r)))}", show=f"remove {r['type']} {r['name']}   (at Cloudflare)")], f"{r['name']} is gone at Cloudflare", [f"It leads to {r['content']} now. Whoever uses this name can't reach it any more."])
