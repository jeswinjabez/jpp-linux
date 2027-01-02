"""Network: Wi-Fi. With NetworkManager when it is there, else with wpa_supplicant and Debian's own settings."""
import glob
import os
import re
import zlib

from . import system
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
            system.rest(wait)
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




# ---------- a network of its own (hotspot) ----------

SPOT, SPOT_NET, SPOT_UNIT = "/etc/jpp/hotspot.json", "/etc/network/interfaces.d/jpp-hotspot", "/etc/systemd/system/jpp-hotspot.service"
SPOT_DHCP = """# Written by j++: addresses and names for the Wi-Fi network {ssid}
interface={card}
bind-dynamic
except-interface=lo
no-hosts
dhcp-range={net}.20,{net}.250,255.255.255.0,12h
dhcp-option=option:router,{net}.1
dhcp-option=option:dns-server,{net}.1
dhcp-leasefile=/var/lib/misc/jpp-hotspot.leases
dhcp-authoritative
"""
SPOT_SERVICE = """# Written by j++.
[Unit]
Description=Addresses for the Wi-Fi network of this server (made with j++)
After=hostapd@{card}.service
BindsTo=hostapd@{card}.service

[Service]
ExecStartPre=/sbin/ip link set {card} up
ExecStartPre=-/sbin/ip addr add {net}.1/24 dev {card}
ExecStart=/usr/sbin/dnsmasq -k --conf-file=/etc/jpp/hotspot-dnsmasq.conf
ExecStopPost=-/sbin/ip addr del {net}.1/24 dev {card}
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
"""


def spot(ui):
    """{"card", "ssid", "net"} of the Wi-Fi network this server makes, or None."""
    import json
    try:
        return json.loads(read(ui, SPOT) or "")
    except ValueError:
        return None


def can_be_spot(ui, card):
    """Can this card make a network? Most can, some can only join one."""
    ok, out = look(ui, "sh", "-c", f"iw phy $(cat /sys/class/net/{q(card)}/phy80211/name) info", root=True)
    modes = re.search(r"Supported interface modes:(.*?)\n\s*(?:Band|\w[\w ]*:)", out, re.S)
    return not ok or not modes or re.search(r"\* AP\b", modes.group(1)) is not None


@action("wifi.share")
@guided("Make a Wi-Fi network", "Which card", "Name", "Password", "Country", "The internet")
def share(ui, w, target=None, **said):
    import json

    from . import network, router
    old = spot(ui)
    if old:
        ui.say(f"This server makes the network {old['ssid']} already. To change it, first type: stop the hotspot")
        return
    if not tools(ui):
        return
    card = the_card(ui, w)
    main = network.main_card(ui)[0]
    if card in (main, network.used_card(ui)):
        ui.say(f"This server is on the internet through {card} itself. For a network of its own it needs a cable, or a second Wi-Fi card.", bad=True)
        return
    if not can_be_spot(ui, card):
        ui.say(f"{card} can only join a network, not make one. Another card, or a USB stick for Wi-Fi, can.", bad=True)
        return
    name = w.ask("Name", "Name of the network:", given=said.get("name") or target, check=lambda t: None if 1 <= len(t.encode()) <= 32 else "At most 32 letters, please.")
    word, made = w.password(who=name)
    if len(word) < 8 or len(word) > 63:
        ui.say("A Wi-Fi password has 8 to 63 characters.", bad=True)
        return
    asked = (re.findall(r"country (\w\w):", look(ui, "iw", "reg", "get", root=True)[1]) + ["00"])[0]
    land = w.ask("Country", "In which country is it? Two letters, like IN or DE. The law there says which channels may be used:", "" if asked == "00" else asked, check=lambda t: None if re.fullmatch(r"[A-Za-z]{2}", t) else "Two letters, like IN.").upper()
    online = bool(main) and w.yes("The internet", f"Whoever is in it can use the internet through {main}", "No internet, only this server")
    notes = [f"Password: {word}" if made else "", "It is a network for the 2.4 GHz band, which every device knows."]
    if manager(ui) == "NetworkManager":
        plan = [Run(f"nmcli connection add type wifi con-name jpp-hotspot ifname {q(card)} ssid {q(name)} 802-11-wireless.mode ap 802-11-wireless.band bg ipv4.method shared ipv6.method disabled connection.autoconnect yes", undo="nmcli connection delete jpp-hotspot"),
                Run("read -r w; printf 'set wifi-sec.key-mgmt wpa-psk\\nset wifi-sec.proto rsn\\nset wifi-sec.pairwise ccmp\\nset wifi-sec.psk %s\\nsave persistent\\nquit\\n' \"$w\" | nmcli connection edit jpp-hotspot >/dev/null", data=word + "\n", show="save the password in jpp-hotspot"),
                Run(f"iw reg set {land}", fine=True), Run("nmcli --wait 40 connection up jpp-hotspot", timeout=60), Put(SPOT, json.dumps({"card": card, "ssid": name, "net": "", "manager": "nm"}) + "\n", "644")]
        if not need(ui, "dnsmasq-base", "dnsmasq gives the devices in this network an address.", "dnsmasq"):
            return
    else:
        if not need(ui, "hostapd", "hostapd makes a Wi-Fi network.", lean=True) or not need(ui, "dnsmasq-base", "dnsmasq gives the devices in this network an address.", "dnsmasq") or online and not router.iptables(ui):
            return
        nets = [n for _, n in router.own_networks(ui)]
        net = next(f"10.{n}.0" for n in range(77, 250) if not any(x.startswith(f"10.{n}.") for x in nets) and "10.0.0.0/8" not in nets)
        conf = (f"# Written by j++\ninterface={card}\ndriver=nl80211\nssid2={name.encode().hex()}\nutf8_ssid=1\ncountry_code={land}\nieee80211d=1\nhw_mode=g\nchannel=6\nieee80211n=1\nwmm_enabled=1\nctrl_interface=/run/hostapd\n"
                f"wpa=2\nwpa_key_mgmt=WPA-PSK WPA-PSK-SHA256\nrsn_pairwise=CCMP\nieee80211w=1\nwpa_psk={psk(name, word)}\n")
        values = {"ssid": name, "card": card, "net": net}
        main_text = read(ui, "/etc/network/interfaces") or ""
        ours = re.search(rf"(?m)^\s*iface\s+{re.escape(card)}\s", main_text + (read(ui, FILE) or ""))
        if ours:
            ui.say(f"{card} is set up to join another network. First type: forget a wifi network", bad=True)
            return
        rows = router.rules(ui)
        plan = [Put(f"/etc/hostapd/{card}.conf", conf, "600", secret=True), Put("/etc/jpp/hotspot-dnsmasq.conf", SPOT_DHCP.format(**values), "644"), Put(SPOT_UNIT, SPOT_SERVICE.format(**values), "644"), Put(SPOT, json.dumps(values) + "\n", "644"),
                Run("systemctl daemon-reload", undo="systemctl daemon-reload"), Run("rfkill unblock wifi 2>/dev/null; true", show="rfkill unblock wifi"), Run("systemctl disable -q --now hostapd 2>/dev/null; true", show="systemctl disable hostapd   (it runs for this card alone)"),
                Run(f"systemctl enable -q hostapd@{card} jpp-hotspot && systemctl restart hostapd@{card} jpp-hotspot", undo=f"systemctl disable -q --now jpp-hotspot hostapd@{card}", timeout=60, explain=lambda out: f"{card} didn't make the network. Its log: journalctl -u hostapd@{card}"),
                Run(f"for i in $(seq 15); do iw dev {q(card)} info | grep -q 'type AP' && systemctl is-active -q jpp-hotspot && exit 0; sleep 1; done; journalctl -u hostapd@{card} -u jpp-hotspot -n 12 -o cat --no-pager; exit 1", show=f"wait until {card} makes the network", timeout=30),
                *router.allow(ui, f"allow in on {card} to any port 53", f"allow in on {card} to any port 67 proto udp"), *(router.plan_for(ui, [r for r in rows if r[:2] != ("share", card)] + [("share", card, main)]) if online else [])]
    if carry_out(ui, f"Make the Wi-Fi network {name}?", plan, f"The network {name} is there, also after a restart", [n for n in notes if n]):
        ui.page(f"The Wi-Fi network {name}", f"Name       {name}\nPassword   {word if made else '(the one you chose)'}\n\nWho is in it: type hotspot status", things=Thing("hotspot", name))


@action("wifi.guests")
def guests(ui, target=None):
    s = spot(ui)
    if not s:
        ui.say("This server doesn't make a Wi-Fi network. Type: make a wifi hotspot")
        return
    ok, out = look(ui, "iw", "dev", s["card"], "station", "dump", root=True)
    names = {}
    for file in ("/var/lib/misc/jpp-hotspot.leases", f"/var/lib/NetworkManager/dnsmasq-{s['card']}.leases"):
        for ln in (read(ui, file) or "").splitlines():
            c = ln.split()
            if len(c) >= 4:
                names[c[1].lower()] = (c[2], "" if c[3] == "*" else c[3])
    rows = []
    for part in re.split(r"(?m)^Station ", out)[1:]:
        mac = part[:17].lower()
        signal = re.search(r"signal:\s+(-?\d+)", part)
        since = re.search(r"connected time:\s+(\d+)", part)
        ip, name = names.get(mac, ("", ""))
        rows.append((name or "a device", ip, mac, words(int(signal.group(1))) if signal else "", f"{int(since.group(1)) // 60} minutes" if since else ""))
    on = look(ui, "iw", "dev", s["card"], "info", root=True)[1]
    ui.page(f"The Wi-Fi network {s['ssid']}", (f"It is on, made by {s['card']}." if "type AP" in on else f"It is OFF. Type: what's wrong with hostapd@{s['card']}") + "\n\n" + (table(rows, ["Who is in it", "Address", "Card", "Signal", "Since"]) or "Nobody is in it now."), things=None if rows else Thing("hotspot", s["ssid"]))


@action("wifi.unshare")
def unshare(ui, target=None):
    from . import router
    s = spot(ui)
    if not s:
        ui.say("This server doesn't make a Wi-Fi network.")
        return
    card = s["card"]
    if s.get("manager") == "nm":
        plan = [Run("nmcli connection delete jpp-hotspot"), Run(f"rm -f {SPOT}")]
    else:
        rows = router.rules(ui)
        plan = [Run(f"systemctl disable -q --now jpp-hotspot hostapd@{card}"), Run(f"rm -f {SPOT} {SPOT_UNIT} /etc/hostapd/{q(card)}.conf /etc/jpp/hotspot-dnsmasq.conf; systemctl daemon-reload"),
                *router.close(ui, f"allow in on {card} to any port 53", f"allow in on {card} to any port 67 proto udp"), *(router.plan_for(ui, [r for r in rows if r[:2] != ("share", card)]) if any(r[:2] == ("share", card) for r in rows) else [])]
    carry_out(ui, f"Stop the Wi-Fi network {s['ssid']}?", plan, f"The network {s['ssid']} is gone", ["Whoever is in it loses the connection."], undoable=False)
