"""A desktop with windows and icons on this server, seen and used from another computer (xrdp)."""
import grp
import os
import re

from . import network, router, system
from .steps import Put, Run, action, carry_out, guided, look, need, people, q, read, table
from .things import Thing

INI, SESMAN, GROUP = "/etc/xrdp/xrdp.ini", "/etc/xrdp/sesman.ini", "remote-desktop"
DESKTOPS = {"xfce": ("Xfce: small and quick", "xfce4 xfce4-terminal dbus-x11", "/usr/bin/startxfce4", "about 500 MB of memory for each person"),
            "mate": ("MATE: like the Windows of old", "mate-desktop-environment-core mate-terminal dbus-x11", "/usr/bin/mate-session", "about 600 MB of memory for each person"),
            "kde": ("KDE Plasma: nice and big", "kde-plasma-desktop dbus-x11", "/usr/bin/startplasma-x11", "about 1.5 GB of memory for each person")}


def is_set_up():
    return os.path.exists(INI) and system.installed("xrdp")


def members():
    try:
        return sorted(grp.getgrnam(GROUP).gr_mem)
    except KeyError:
        return []


def change(text, part, **values):
    """Set some lines in one part of a settings file."""
    def fix(m):
        block = m.group(0)
        for k, v in values.items():
            live, example = rf"(?m)^[ \t]*{k}[ \t]*=.*$", rf"(?m)^[;#][ \t]*{k}[ \t]*=.*$"
            if re.search(live, block):                      # every one of them: the last one counts
                block = re.sub(live, lambda _: f"{k}={v}", block)
            elif re.search(example, block):
                block = re.sub(example, lambda _: f"{k}={v}", block, count=1)
            else:
                block = block.rstrip("\n") + f"\n{k}={v}\n\n"
        return block
    return re.sub(rf"(?ms)^\[{re.escape(part)}\].*?(?=^\[|\Z)", fix, text, count=1)


def sessions(ui):
    """[(person, screen, pid, connected?)]"""
    rows = []
    ok, out = look(ui, "ps", "-eo", "pid=,user:32=,args=")
    for pid, who, screen in re.findall(r"(?m)^\s*(\d+)\s+(\S+)\s+\S*Xorg\s+(:\d+)\s.*xrdp", out):
        rows.append((who, screen, pid))
    here = len(re.findall(r":3389\s", look(ui, "ss", "-Htn", "state", "established", "sport = :3389")[1]))
    return rows, here


@action("desk.setup")
@guided("A desktop from another computer", "Which desktop", "Who", "From where")
def setup(ui, w, target=None, **said):
    if is_set_up() and (read(ui, SESMAN) or "").find(GROUP) > 0:
        ui.say("The remote desktop is set up already. To let somebody in, type: who may use the remote desktop")
        return
    kind = w.pick("Which desktop", [(k, f"{v[0]}   ({v[3]})") for k, v in DESKTOPS.items()])
    names = [p[0] for p in people()]
    who = w.pick("Who", [(n, n) for n in names], given=said.get("person") or (target if target in names else None), hint="More people can be let in afterwards.", empty="There is no person on this server yet. Type: add a person")
    nets = router.own_networks(ui)
    way = w.pick("From where", [("ssh", "Only through SSH: the safest, also over the internet")] + [(net, f"From my network {net}") for _, net in nets])
    title, packages, start, memory = DESKTOPS[kind]
    if not need(ui, f"xrdp xorgxrdp {packages}", "xrdp shows a desktop on another computer. Windows has the program for it already: Remote Desktop.", "xrdp", lean=True):
        return
    ini, ses = read(ui, INI) or "", read(ui, SESMAN) or ""
    again = "systemctl restart xrdp-sesman xrdp"
    only = 'case "$now" in *0.0.0.0:*|*"*:"*|*"[::]:"*) echo "It would be open to the whole network."; exit 1;; esac; ' if way == "ssh" else ""
    plan = [Run(f"getent group {GROUP} >/dev/null || groupadd --system {GROUP}"), Run(f"usermod -aG {GROUP} {q(who)}", undo=f"gpasswd -d {q(who)} {GROUP}"), Run("usermod -aG ssl-cert xrdp"),
            Put(INI, change(ini, "Globals", port="tcp://127.0.0.1:3389" if way == "ssh" else "3389", security_layer="tls", crypt_level="high"), "644"),
            Put(SESMAN, change(ses, "Security", AllowRootLogin="false", TerminalServerUsers=GROUP, AlwaysGroupCheck="true"), "644"),
            Run(f"update-alternatives --set x-session-manager {start}", fine=True), Run("systemctl enable -q xrdp xrdp-sesman"), Run(again, undo=again),
            Run(f"for i in $(seq 15); do ss -Hltn 'sport = :3389' | grep -q . && break; sleep 1; done; now=$(ss -Hltn 'sport = :3389' | awk '{{print $4}}'); {only}[ -n \"$now\" ] && exit 0; journalctl -u xrdp -n 8 -o cat --no-pager; exit 1",
                show="wait until port 3389 is open" + (", and only for this server itself" if way == "ssh" else ""), timeout=30), *(router.allow(ui, f"allow from {way} to any port 3389 proto tcp") if way != "ssh" else [])]
    if carry_out(ui, "Show a desktop to other computers?", plan, f"The remote desktop is ready for {who}", [f"{title.split(':')[0]}, {memory}.", f"{who} logs in with the usual password of this server. An admin called root can't."]):
        ui.page("How to open the desktop", how(ui, who, way))


def how(ui, who, way):
    ip = network_address(ui)
    if way == "ssh":
        return (f"On the other computer, first open a way through SSH. In a terminal there (Windows has one too):\n\n    ssh -L 3390:127.0.0.1:3389 {who}@{ip}\n\nIn PuTTY: Connection, SSH, Tunnels: Source port 3390, Destination 127.0.0.1:3389, Add.\n\n"
                f"Then start Remote Desktop (on Windows type mstsc), and connect to:\n\n    127.0.0.1:3390\n\nName       {who}\nPassword   the usual one on this server")
    return f"On the other computer start Remote Desktop (on Windows type mstsc), and connect to:\n\n    {ip}\n\nName       {who}\nPassword   the usual one on this server\n\nThe first time it says that it doesn't know this computer. That is right: the certificate was made here."


def network_address(ui):
    return next((a["local"] for c in network.cards(ui) if c["ifname"] == network.main_card(ui)[0] for a in c.get("addr_info", []) if a.get("family") == "inet"), "ADDRESS-OF-THE-SERVER")


@action("desk.status")
def status(ui, target=None):
    if not is_set_up():
        ui.say("There is no remote desktop on this server. Type: set up a remote desktop")
        return
    rows, here = sessions(ui)
    on = system.is_active("xrdp") == "active"
    local = "127.0.0.1" in (re.search(r"(?m)^port=.*$", read(ui, INI) or "") or [""])[0]
    text = str(table([("Remote desktop", "on" if on else "OFF"), ("Reached", "only through SSH" if local else f"at {network_address(ui)}"), ("May use it", ", ".join(members()) or "nobody"), ("Connected now", str(here))]))
    ui.page("Remote desktop", text + "\n\n" + ("## Open desktops\n\n" + table([(r[0], f"screen {r[1]}") for r in rows], of=[Thing("desk", r[0]) for r in rows]) if rows else "No desktop is open."))


@action("desk.people")
@guided("Who may use the remote desktop", "Who")
def who_may(ui, w, target=None, **said):
    if not is_set_up():
        ui.say("There is no remote desktop on this server. Type: set up a remote desktop")
        return
    now = members()
    names = [p[0] for p in people()]
    who = w.pick("Who", [(n, f"Let {n} in") for n in names if n not in now] + [("-" + n, f"Take it away from {n}") for n in now], given=(lambda n: "-" + n if n in now else n)(said.get("person") or target) if said.get("person") or target else None)
    name = who.lstrip("-")
    add, drop = f"usermod -aG {GROUP} {q(name)}", f"gpasswd -d {q(name)} {GROUP}"
    carry_out(ui, f"Take the desktop away from {name}?" if who[0] == "-" else f"Let {name} use the remote desktop?", [Run(drop, undo=add) if who[0] == "-" else Run(add, undo=drop)], f"{name} can't open the desktop any more" if who[0] == "-" else f"{name} may open the desktop")


@action("desk.end")
@guided("End the desktop of somebody", "Whose")
def end(ui, w, target=None, **said):
    rows, _ = sessions(ui)
    pid = w.pick("Whose", [(r[2], f"{r[0]}   screen {r[1]}") for r in rows], given=next((r[2] for r in rows if r[0] == (said.get("person") or target)), None), empty="No desktop is open.")
    name = next(r[0] for r in rows if r[2] == pid)
    carry_out(ui, f"End the desktop of {name}?", [Run(f"kill {pid}")], f"The desktop of {name} is closed", ["What isn't saved in the programs there is lost."], undoable=False)


@action("desk.remove")
@guided("Remove the remote desktop", "What")
def remove(ui, w, target=None, **said):
    if not is_set_up():
        ui.say("There is no remote desktop on this server.")
        return
    what = w.pick("What", [("way", "Only the way in. The desktop stays installed"), ("all", "The desktop too")])
    nets = [net for _, net in router.own_networks(ui)]
    plan = [Run("systemctl disable -q --now xrdp xrdp-sesman"), Run("DEBIAN_FRONTEND=noninteractive apt-get purge -yq xrdp xorgxrdp", timeout=600), *router.close(ui, *[f"allow from {n} to any port 3389 proto tcp" for n in nets]), Run(f"groupdel {GROUP}", fine=True)]
    if what == "all":
        plan.append(Run("DEBIAN_FRONTEND=noninteractive apt-get purge -yq $(dpkg-query -W -f '${db:Status-Abbrev} ${Package}\\n' 'xfce4*' 'mate-*' 'kde-plasma-desktop' 'plasma-*' 2>/dev/null | awk '$1 ~ /^i/ {print $2}') xserver-xorg-core && DEBIAN_FRONTEND=noninteractive apt-get autoremove -yq", timeout=900, show="apt-get purge the desktop; apt-get autoremove"))
    carry_out(ui, "Remove the remote desktop?", plan, "The remote desktop is gone", ["Open desktops are closed, and what isn't saved there is lost. Files of people stay."], level=2, undoable=False)

