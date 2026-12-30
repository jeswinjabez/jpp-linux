"""Networking: Wi-Fi. With NetworkManager when it is there, else with wpa_supplicant and Debian's own settings."""
import glob
import os
import re
import time
import zlib

from .network import manager
from .steps import Put, Run, Stop, action, carry_out, guided, lines_of, look, need, q, read, table
from .things import Thing

FILE = "/etc/network/interfaces.d/jpp-wifi"


def wifi_cards():
    return sorted(os.path.basename(os.path.dirname(p)) for p in glob.glob("/sys/class/net/*/wireless") + glob.glob("/sys/class/net/*/phy80211"))


def the_card(ui, w=None):
    have = list(dict.fromkeys(wifi_cards()))
    if not have:
        ui.say("This server has no Wi-Fi card that works. For some, the driver is missing. Type: install firmware-linux", bad=True)
        raise Stop
    return have[0] if len(have) == 1 or not w else w.pick("Which card", have)


def tools(ui):
    if manager(ui) == "NetworkManager":
        return True
    return need(ui, "iw wpasupplicant", "These two are needed for Wi-Fi.", "iw", lean=True)


def words(signal):
    """-55 dBm is good, -85 is next to nothing."""
    return "very good" if signal > -55 else "good" if signal > -67 else "weak" if signal > -78 else "very weak"


def real(name):
    """iw writes letters it doesn't like as \\xc3\\xbc."""
    try:
        return re.sub(r"\\x([0-9a-f]{2})", lambda m: chr(int(m.group(1), 16)), name).encode("latin-1").decode()
    except (UnicodeEncodeError, UnicodeDecodeError):
        return name


def around(ui, card):
    """[(name, signal in dBm, "a password" or "")], the strongest first."""
    ui.say("Looking for networks...")
    found = {}
    if manager(ui) == "NetworkManager":
        for wait in (0, 4):                              # right after a start, the first look finds nothing
            time.sleep(wait)
            ok, out = look(ui, "nmcli", "-t", "-e", "no", "-f", "SIGNAL,SECURITY,SSID", "device", "wifi", "list", "ifname", card, "--rescan", "yes", root=True, timeout=40)
            if out.strip():
                break
        for ln in out.splitlines():
            p = ln.split(":", 2)
            if len(p) == 3 and p[2] and p[0].isdigit():
                found[p[2]] = max(found.get(p[2], (-200, ""))[0], int(p[0]) // 2 - 100), "802.1X" if "802.1X" in p[1] else "a password" if p[1] not in ("", "--") else ""
    else:
        # when the card is looking already (for the network it lost), this waits for its turn
        again = f"ip link set {q(card)} up; for i in 1 2 3 4 5 6; do o=$(iw dev {q(card)} scan 2>&1) && break; case $o in *busy*) sleep 2 ;; *) break ;; esac; done; printf '%s\\n' \"$o\"; case $o in \"command failed\"*) false ;; esac"
        ok, out = look(ui, "sh", "-c", again, root=True, timeout=60)
        for part in re.split(r"(?m)^BSS ", out)[1:]:
            name = re.search(r"(?m)^\s*SSID: (.+)$", part)
            signal = re.search(r"signal: (-?\d+)", part)
            if name and signal:
                key = real(name.group(1))
                lock = "802.1X" if "IEEE 802.1X" in part else "a password" if re.search(r"RSN:|WPA:|Privacy", part) else ""
                found[key] = max(found.get(key, (-200, ""))[0], int(signal.group(1))), lock
        if not found and not ok:
            ui.fail("Looking for networks didn't work", out)
            raise Stop
    return sorted(((n, s, p) for n, (s, p) in found.items()), key=lambda r: -r[1])


def profiles(ui):
    """What NetworkManager has written down: {name of the network: its numbers there}."""
    ok, out = look(ui, "sh", "-c", "for u in $(nmcli -t -f TYPE,UUID connection show | sed -n 's/^802-11-wireless://p'); do echo \"$u $(nmcli -e no -g 802-11-wireless.ssid connection show $u)\"; done", root=True)
    known = {}
    for ln in out.splitlines():
        u, _, name = ln.partition(" ")
        if name:
            known.setdefault(name, []).append(u)
    return known


def saved(ui):
    """The Wi-Fi networks this server knows."""
    if manager(ui) == "NetworkManager":
        return list(profiles(ui))
    ok, out = look(ui, "sh", "-c", "cat /etc/wpa_supplicant/jpp-*.conf 2>/dev/null", root=True)
    return [real(x) for x in re.findall(r'(?m)^\s*#name=(.+)$', out)]


def now_on(ui, card):
    ok, out = look(ui, "sh", "-c", f"iw dev {q(card)} link 2>/dev/null || nmcli -t -f GENERAL.CONNECTION device show {q(card)}", root=True)
    m = re.search(r"SSID: (.+)|GENERAL.CONNECTION:(.+)", out)
    s = re.search(r"signal: (-?\d+)", out)
    return (real((m.group(1) or m.group(2)).strip()) if m else ""), int(s.group(1)) if s else None


@action("wifi.list")
def show(ui, target=None):
    card = the_card(ui)
    ui.ready()
    if not tools(ui):
        return
    on, signal = now_on(ui, card)
    rows = [(n, words(s), p and f"needs {p}" if p != "802.1X" else "needs a company login", "connected" if n == on else "") for n, s, p in around(ui, card)]
    known = [n for n in saved(ui) if n not in [r[0] for r in rows]]
    ui.page("Wi-Fi networks", (f"{card} is connected to {on}" + (f", signal {words(signal)}" if signal else "") + ".\n\n" if on else f"{card} isn't connected.\n\n") +
            (table(rows, ["Network", "Signal", "", ""], of=lambda r: Thing("wifi", r[0], on=r[0] == on)) or "No network was found.") + (f"\n\nKnown, but not here: {', '.join(known)}" if known else ""))


@action("wifi.connect")
@guided("Connect to Wi-Fi", "Which network", "Password")
def connect(ui, w, target=None, **said):
    if not tools(ui):
        return
    card = the_card(ui, w)
    rows = getattr(ui, "wifi_seen", None) or around(ui, card)
    ui.wifi_seen = rows                                 # a form asks again after every answer, and looking takes seconds
    pairs = list(zip([r[0] for r in rows], lines_of([(n, words(s), "needs a password" if p == "a password" else "company login" if p else "open") for n, s, p in rows])))
    name = w.pick("Which network", pairs + [("", "One that hides its name")], given=said.get("name") or target)
    hidden = not name
    name = name or w.ask("Name", "Its name, exactly:")
    lock = next((p for n, _, p in rows if n == name), "a password")
    if lock == "802.1X":
        ui.say(f"{name} wants a company login with a name for each person (802.1X). j++ can't do that yet. In the Linux shell, nmtui can", bad=True)
        return
    word = w.ask("Password", f"The password of {name}:", secret=True, check=lambda t: None if 8 <= len(t) <= 63 else "A Wi-Fi password has 8 to 63 characters.") if lock else ""
    lines = ["" if lock else "This network has no password, so others can read what isn't encrypted."]
    if manager(ui) == "NetworkManager":
        con = "jpp-wifi-" + re.sub(r"[^A-Za-z0-9]+", "-", name) + ("" if re.fullmatch(r"[A-Za-z0-9 -]+", name) else f"{zlib.crc32(name.encode()):x}")       # two names in Hindi aren't the same
        plan = [Run(f"nmcli connection delete {q(con)}", fine=True), Run(f"nmcli connection add type wifi con-name {q(con)} ifname {q(card)} ssid {q(name)}" + (" 802-11-wireless.hidden yes" if hidden else ""), undo=f"nmcli connection delete {q(con)}")]
        if lock:
            plan.append(Run(f"read -r w; printf 'set wifi-sec.key-mgmt wpa-psk\\nset wifi-sec.psk %s\\nsave persistent\\nquit\\n' \"$w\" | nmcli connection edit {q(con)} >/dev/null", data=word + "\n", show="save the password"))
        plan.append(Run(f"nmcli --wait 60 connection up {q(con)}", timeout=90, explain=why))
    else:
        conf, hexname = f"/etc/wpa_supplicant/jpp-{card}.conf", name.encode().hex()
        text = f"# Written by j++\n#name={name}\nctrl_interface=DIR=/run/wpa_supplicant GROUP=netdev\nnetwork={{\n    ssid={hexname}\n" + ("    scan_ssid=1\n" if hidden else "")
        text += (f"    psk={psk(name, word)}\n    key_mgmt=WPA-PSK WPA-PSK-SHA256\n    ieee80211w=1\n" if lock else "    key_mgmt=NONE\n") + "}\n"
        net = f"# Written by j++: Wi-Fi\nauto {card}\niface {card} inet dhcp\n    wpa-conf {conf}\n"
        main = read(ui, "/etc/network/interfaces") or ""
        other = re.search(rf"(?m)^\s*iface\s+{re.escape(card)}\s+inet\s", main)
        plan = [Run(f"ifdown --force {q(card)}", fine=True)]
        if other:
            from .network import interfaces_text
            cut = interfaces_text(main, card, "manual")
            plan.append(Put("/etc/network/interfaces", cut[:cut.rindex(f"auto {card}")].rstrip("\n") + "\n", "644"))
        from .netmore import sourced
        plan += sourced(ui, "ifupdown")
        plan += [Put(conf, text, "600", secret=bool(lock)), Put(FILE, net, "644"),
                 Run(f"timeout 90 ifup --force {q(card)}", undo=f"ifdown --force {q(card)}", timeout=100, explain=why),
                 Run(f"for i in $(seq 30); do ip -4 addr show {q(card)} | grep -q inet && exit 0; sleep 1; done; echo no address; exit 1", show="wait for an address", timeout=60, explain=why)]
    if carry_out(ui, f"Connect to {name}?", plan, f"{card} is connected to {name}, also after a restart.", [x for x in lines if x]):
        ui.wifi_seen = None


def psk(name, word):
    """What the password becomes for this network, so that the password itself is nowhere in a file."""
    import hashlib
    return hashlib.pbkdf2_hmac("sha1", word.encode(), name.encode(), 4096, 32).hex()


def why(out):
    if re.search(r"Secrets were required|wrong|4-way|802-11-wireless-security", out, re.I):
        return "The password isn't right."
    return "It didn't connect. Usually the password isn't right, or the signal is too weak." if re.search(r"no address|timed? ?out|No DHCPOFFERS|activation failed", out, re.I) else None


@action("wifi.forget")
@guided("Forget a Wi-Fi network", "Which network")
def forget(ui, w, target=None, **said):
    names = saved(ui)
    name = w.pick("Which network", names, given=said.get("name") or target, empty="This server knows no Wi-Fi network.")
    from .network import used_card
    if used_card(ui) in wifi_cards():
        ui.say("You're connected through this Wi-Fi, so forgetting it would lock you out.", bad=True)
        return
    if manager(ui) == "NetworkManager":
        carry_out(ui, f"Forget {name}?", [Run(f"nmcli connection delete {' '.join(profiles(ui)[name])}")], f"{name} is forgotten.", undoable=False)
        return
    ok, out = look(ui, "sh", "-c", f"grep -lF {q('#name=' + name)} /etc/wpa_supplicant/jpp-*.conf", root=True)
    conf = out.split()[0] if ok else ""
    card = os.path.basename(conf)[4:-5]
    keep = "/var/lib/jpp/net"
    carry_out(ui, f"Forget {name}?", [Run(f"ifdown --force {q(card)}", undo=f"ifup --force {q(card)}", fine=True), Run(f"install -d -m 700 {keep} && mv {q(conf)} {keep}/ && mv {FILE} {keep}/", undo=f"mv {keep}/{os.path.basename(conf)} {q(conf)}; mv {keep}/{os.path.basename(FILE)} {FILE}")],
              f"{name} is forgotten.")


@action("wifi.power")
@guided("Turn Wi-Fi on or off", "On or off")
def power(ui, w, target=None, **said):
    card = the_card(ui)
    ok, out = look(ui, "sh", "-c", "for d in /sys/class/rfkill/*; do [ \"$(cat $d/type)\" = wlan ] && cat $d/soft $d/hard; done 2>/dev/null")
    off = "1" in out.split()
    from .network import used_card
    if not off and used_card(ui) == card:
        ui.say("You're connected through this Wi-Fi, so turning it off would lock you out.", bad=True)
        return
    if not need(ui, "rfkill", "rfkill turns radios on and off.", lean=True):
        return
    carry_out(ui, f"Turn Wi-Fi {'on' if off else 'off'}?", [Run(f"rfkill {'unblock' if off else 'block'} wifi", undo=f"rfkill {'block' if off else 'unblock'} wifi")], f"Wi-Fi is {'on' if off else 'off'}.", [f"It is {'off' if off else 'on'} now."])


