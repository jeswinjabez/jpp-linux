"""How warm the server is, and the battery for power cuts (UPS)."""
import glob
import os
import re

from . import system
from .steps import is_host, is_login, is_place, Put, Run, action, carry_out, guided, is_number, look, need, q, read, table

HOT = 85


def sysfile(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


CHIPS = {"coretemp": "Processor", "k10temp": "Processor", "zenpower": "Processor", "cpu_thermal": "Processor", "acpitz": "Mainboard", "nvme": "Disk (NVMe)", "drivetemp": "Disk", "amdgpu": "Graphics card", "nouveau": "Graphics card", "iwlwifi_1": "Wi-Fi", "BAT0": "Battery"}


def warmth():
    """[(what, degrees, too hot from)] and [(which fan, turns per minute)]"""
    heat, fans = [], []
    for d in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        chip = sysfile(f"{d}/name")
        for f in sorted(glob.glob(f"{d}/temp*_input")):
            text, base = sysfile(f), f[:-6]
            if not re.fullmatch(r"-?\d+", text) or not 0 < int(text) / 1000 < 150:
                continue
            top = next((int(x) / 1000 for x in (sysfile(base + "_crit"), sysfile(base + "_max")) if re.fullmatch(r"\d+", x) and 40000 < int(x) < 150000), HOT)
            label = sysfile(base + "_label")
            heat.append((f"{CHIPS.get(chip, chip)}{' ' + label if label else ''}", int(text) / 1000, top))
        for f in sorted(glob.glob(f"{d}/fan*_input")):
            text = sysfile(f)
            if text.isdigit():
                fans.append((sysfile(f[:-6] + "_label") or f"{CHIPS.get(chip, chip)} fan " + re.search(r"fan(\d+)", f).group(1), int(text)))
    if not heat:
        for d in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
            text = sysfile(f"{d}/temp")
            if re.fullmatch(r"\d+", text) and 0 < int(text) / 1000 < 150:
                heat.append((sysfile(f"{d}/type") or "Processor", int(text) / 1000, HOT))
    return heat, fans


@action("temp.show")
def temp_show(ui, target=None):
    heat, fans = warmth()
    real = system.run(["systemd-detect-virt"])[1].strip()
    if not heat and real not in ("none", ""):
        ui.say("This is a virtual machine or a container. It can't feel the temperature: look at the computer it runs on.")
        return
    if not heat:
        if system.have("sensors-detect") or not need(ui, "lm-sensors", "lm-sensors finds the thermometers in the server.", "sensors", lean=True):
            ui.say("No thermometer was found in this server.")
            return
        ui.capture(["sh", "-c", "sensors-detect --auto >/dev/null 2>&1; systemctl restart systemd-modules-load"], root=True, timeout=120)
        heat, fans = warmth()
    if not heat:
        ui.say("No thermometer was found in this server.")
        return
    top = max(heat, key=lambda h: h[1] / h[2])
    text = table([(n, f"{t:.0f} °C", "TOO HOT" if t >= m else "warm" if t >= m * 0.85 else "fine", f"too hot from {m:.0f}") for n, t, m in heat], ["Where", "", "", ""])
    if fans:
        text += "\n\n## Fans\n\n" + table([(n, f"{r} turns per minute" if r else "STANDS STILL") for n, r in fans], ["Fan", ""])
    ui.page("Temperature", text + "\n\nWhen something gets too hot, you get an alert (when they are set up).", status=[(f"{top[0]}: {top[1]:.0f} °C", "bad" if top[1] >= top[2] else "warn" if top[1] >= top[2] * 0.85 else "ok")])


def troubles():
    """What the alerts should know: {key: (text, how often in a row before it counts)}"""
    bad = {}
    for n, t, m in warmth()[0]:
        if t >= m:
            bad[f"heat {n}"] = (f"{n} is {t:.0f} °C, which is too hot. Are the fans turning, and is there dust?", 2)
    for m in re.finditer(r"(?m)^(md\S+) : \S+ .*\n(?:.*\n)?.*\[(\d+)/(\d+)\]", sysfile("/proc/mdstat") + "\n"):
        if int(m.group(3)) < int(m.group(2)):
            bad[f"raid {m.group(1)}"] = (f"The RAID {m.group(1)} has lost a disk. It still works, but not when another one breaks. In j++, type: replace a disk of a raid", 1)
    u = ups()
    if u and "OB" in u.get("ups.status", "").split():
        bad["power"] = (f"There is no power. The server runs from the battery, with {u.get('battery.charge', '?')}% left.", 1)
    elif u and "RB" in u.get("ups.status", "").split():
        bad["battery"] = ("The UPS says that its battery is old and must be replaced.", 1)
    return bad


# ---------- UPS ----------

NUT = "/etc/nut"
WORDS = {"OL": "power is there", "OB": "NO POWER, RUNS FROM THE BATTERY", "LB": "BATTERY ALMOST EMPTY", "CHRG": "charging", "RB": "BATTERY MUST BE REPLACED", "OFF": "off", "OVER": "TOO MUCH CONNECTED", "BYPASS": "without protection"}


def where():
    m = re.search(r"(?m)^MONITOR (\S+)", sysfile(f"{NUT}/upsmon.conf"))
    if m:
        return m.group(1)
    code, out = system.run(["sudo", "-n", "sed", "-n", "s/^MONITOR \\([^ ]*\\).*/\\1/p", f"{NUT}/upsmon.conf"]) if os.path.exists(f"{NUT}/upsmon.conf") and os.geteuid() else (1, "")
    return out.strip().split("\n")[0] if code == 0 else ""


def ups(name=""):
    """What the UPS says, or None when there is none."""
    if not system.have("upsc"):
        return None
    name = name or where()
    if not name:
        return None
    code, out = system.run(["upsc", name], timeout=10)
    return dict(re.findall(r"(?m)^([\w.]+): (.*)$", out)) if code == 0 else {}


@action("ups.show")
def ups_show(ui, target=None):
    ok, conf = look(ui, "cat", f"{NUT}/upsmon.conf", root=True) if os.path.isdir(NUT) else (False, "")
    m = re.search(r"(?m)^MONITOR (\S+)", conf)
    if not m:
        ui.say("No battery (UPS) is set up. Type: set up the ups")
        return
    u = ups(m.group(1))
    if not u:
        ui.say(f"The battery {m.group(1)} doesn't answer right now. Is the cable in?", bad=True)
        return
    state = [WORDS.get(s, s) for s in u.get("ups.status", "").split()]
    left = u.get("battery.runtime")
    rows = [("State", ", ".join(state)), ("Battery", f"{u['battery.charge']}%" if "battery.charge" in u else "?"), ("Lasts for", f"about {int(float(left)) // 60} minutes" if left else "it doesn't say"), ("Used", f"{u['ups.load']}% of what it can give" if "ups.load" in u else ""),
            ("Shuts down at", f"{u['battery.charge.low']}%" if "battery.charge.low" in u else "battery almost empty"), ("Model", f"{u.get('ups.mfr', u.get('device.mfr', ''))} {u.get('ups.model', u.get('device.model', ''))}".strip()), ("Name", m.group(1))]
    ui.page("The battery (UPS)", table([r for r in rows if r[1]]), status=[(", ".join(state), "ok" if "OL" in u.get("ups.status", "") else "bad")])


@action("ups.setup")
@guided("Set up the battery (UPS)", "Where is it", "Address", "Name of it", "Login name", "Password", "Shut down at")
def ups_setup(ui, w, target=None, **said):
    how = w.pick("Where is it", [("usb", "Its cable is in this server (USB)"), ("net", "At another server or a NAS, which shares it"), ("snmp", "It has a network card of its own (SNMP)")])
    host = name = user = word = ""
    if how == "net":
        host = w.ask("Address", "Address of that server or NAS:", given=said.get("host") or said.get("ip"), check=is_place)
        name = w.ask("Name of it", "What is the battery called there? On most NAS it is ups:", "ups", check=lambda t: None if re.fullmatch(r"[\w-]+", t) else "One word, please.")
        user = w.ask("Login name", "Login name for it there. Synology: monuser, QNAP: admin", "monuser", check=is_login)
        word = w.ask("Password", "Password for it there. Synology: secret, QNAP: 123456", secret=True, check=lambda t: None if re.fullmatch(r"[^\s\"#]+", t) else "Without spaces and quotes.")
    elif how == "snmp":
        host = w.ask("Address", "Address of the UPS:", given=said.get("ip"), check=is_host)
        word = w.ask("Password", "Its SNMP community, which is like a password for looking:", "public", check=lambda t: None if re.fullmatch(r"[^\s\"#]+", t) else "Without spaces and quotes.")
    low = w.ask("Shut down at", "At how many percent of the battery does this server shut down?", "20", check=is_number(5, 95)) if how != "net" else ""
    if not need(ui, "nut-client" if how == "net" else "nut" + (" nut-snmp" if how == "snmp" else ""), "nut talks to the battery, and shuts the server down before it is empty.", "upsc" if how == "net" else "upsd", lean=True):
        return
    if how == "net":
        at = f"{name}@{host}"
        code, out = ui.capture(["upsc", at], timeout=20)
        if code != 0 or "ups.status" not in out:
            ui.fail(f"There is no battery {name} at {host}", ("That server doesn't let this one ask. On a Synology: Control Panel, Hardware, UPS, Permitted devices." if "ACCESS" in out.upper() else "") + "\n" + out)
            return
        plan = [Put(f"{NUT}/nut.conf", "# Written by j++.\nMODE=netclient\n", "640"), Put(f"{NUT}/upsmon.conf", monitor(at, user, word, "secondary"), "640", secret=True), Run(f"chgrp nut {NUT}/nut.conf {NUT}/upsmon.conf")]
        units = "nut-monitor"
    else:
        ok, out = look(ui, "nut-scanner", "-U" if how == "usb" else "-S", *([] if how == "usb" else ["-s", host, "-c", word]), "-N", "-q", root=True, timeout=60)
        part = re.search(r"(?m)^\[.*\]\n((?:\s+.*\n?)+)", out)
        if not part:
            ui.say("No battery was found on USB. Is the data cable in, not only the power cable? In a virtual machine, it must be handed on to it first." if how == "usb" else f"Nothing at {host} answers like a UPS.", bad=True)
            return
        import secrets
        inner = secrets.token_hex(12)
        body = "\n".join("  " + ln.strip() for ln in part.group(1).splitlines() if re.match(r"\s+(driver|port|vendorid|productid|serial|mibs|community|snmp_version|desc)\b", ln))
        plan = [Put(f"{NUT}/nut.conf", "# Written by j++.\nMODE=standalone\n", "640"), Put(f"{NUT}/ups.conf", f"# Written by j++.\nmaxretry = 3\n[ups]\n{body}\n  ignorelb\n  override.battery.charge.low = {low}\n", "640"),
                Put(f"{NUT}/upsd.conf", "# Written by j++: only this server may ask.\nLISTEN 127.0.0.1 3493\n", "640"), Put(f"{NUT}/upsd.users", f"# Written by j++.\n[jpp]\n  password = {inner}\n  upsmon primary\n", "640", secret=True),
                Put(f"{NUT}/upsmon.conf", monitor("ups@localhost", "jpp", inner, "primary"), "640", secret=True), Run(f"chgrp nut {NUT}/*.conf {NUT}/upsd.users"), Run("systemctl daemon-reload; systemctl restart nut-driver-enumerator 2>/dev/null; systemctl enable -q --now nut-driver.target 2>/dev/null; true", show="systemctl restart nut-driver-enumerator")]
        units = "nut-server nut-monitor"
    plan.append(Run(f"systemctl enable -q {units} && systemctl restart {units}", undo=f"systemctl disable -q --now {units}", show=f"systemctl enable --now {units}"))
    carry_out(ui, "Use this battery?", plan, "It is set up. To see it: show the ups", [f"When the power fails, the server goes on. At {low}% it shuts down cleanly." if low else "When the power fails, the server goes on. It shuts down cleanly when the other one says that the battery is almost empty.",
                                                                                "For it to start by itself when the power is back, look in the BIOS for: restore on AC power loss."])


def monitor(at, user, word, kind):
    return (f"# Written by j++.\nMONITOR {at} 1 {user} {word} {kind}\nMINSUPPLIES 1\nSHUTDOWNCMD \"/usr/bin/systemctl poweroff\"\nPOLLFREQ 5\nPOLLFREQALERT 5\nHOSTSYNC 15\nDEADTIME 15\nPOWERDOWNFLAG /etc/killpower\nRUN_AS_USER nut\nFINALDELAY 5\n")


@action("ups.remove")
@guided("Stop using the battery")
def ups_remove(ui, w, target=None, **said):
    text = read(ui, f"{NUT}/upsmon.conf") or ""
    if "MONITOR" not in text:
        ui.say("No battery (UPS) is set up.")
        return
    units = "nut-monitor" + (" nut-server" if system.unit_exists("nut-server") else "")
    on, runs = [u for u in units.split() if system.is_enabled(u) == "enabled"], [u for u in units.split() if system.is_active(u) == "active"]
    back = "; ".join([f"systemctl enable -q {u}" for u in on] + [f"systemctl start {u}" for u in runs]) or None
    carry_out(ui, "Stop using the battery?", [Run(f"systemctl disable -q --now {units}", undo=back, again=True), Run(f"mv {NUT}/upsmon.conf {NUT}/upsmon.conf.off", undo=f"mv {NUT}/upsmon.conf.off {NUT}/upsmon.conf")], "The server doesn't watch the battery any more.",
              ["When the battery is empty, the server is simply off then, without a clean end."])


@action("ups.test")
@guided("Test the shutdown at a power cut", "What")
def ups_test(ui, w, target=None, **said):
    ok, conf = look(ui, "cat", f"{NUT}/upsmon.conf", root=True) if os.path.isdir(NUT) else (False, "")
    m = re.search(r"(?m)^MONITOR (\S+)", conf)
    if not m:
        ui.say("No battery (UPS) is set up. Type: set up the ups")
        return
    how = w.pick("What", [("look", "Is everything ready? Nothing is shut down"), ("real", "Really: act as if the battery is almost empty, and shut down now")])
    if how == "real":
        carry_out(ui, "Shut this server down now, as at a power cut?", [Run("upsmon -c fsd")], "The server shuts down.", ["Everybody is cut off. Somebody has to turn it on again, or the UPS does it when the power comes back."], level=2, name="shut down", undoable=False)
        return
    u = ups(m.group(1)) or {}
    checks = [("The battery answers", bool(u)), ("j++ watches it", system.is_active("nut-monitor") == "active"), ("It starts at every start of the server", system.is_enabled("nut-monitor") == "enabled"), ("The power is there", "OL" in u.get("ups.status", ""))]
    ui.page("Ready for a power cut?", table([(n, "yes" if ok else "NO") for n, ok in checks]), status=[("Ready" if all(ok for _, ok in checks) else "Not ready", "ok" if all(ok for _, ok in checks) else "bad")])


@action("temp.driver")
def temp_disks(ui, target=None):
    """Hard disks tell their temperature only with this part of the kernel."""
    carry_out(ui, "Show how warm the hard disks are, too?", [Run("modprobe drivetemp"), Run(f"echo drivetemp > {q('/etc/modules-load.d/jpp-drivetemp.conf')}", undo="rm -f /etc/modules-load.d/jpp-drivetemp.conf")], "The disks are in the list now: show the temperature")
