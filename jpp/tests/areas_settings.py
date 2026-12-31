"""The jobs that came with the Settings page, the alerts page and the live home screen, for real."""
import os
import re
import subprocess
import time

from really import do, eq, gone, has, person, read_text, sh, test, undo, until_works, works, write_text
from jpp import pulse, settings, system, watch

LOGIND = "/etc/systemd/logind.conf.d/*.conf"


@test()
def every_value_in_settings():
    """What stands on the cards has to be what Linux says."""
    slow = []
    for key in settings.VALUES:
        begun = time.time()
        found = settings.worked_out(key)
        slow += [key] if time.time() - begun > 3 else []
        assert found is None or all(isinstance(t, str) and t and len(t) < 90 for t in found[0]), (key, found)
    eq(slow, [], "too slow:")
    eq(settings.worked_out("net.rename")[0], [sh("uname -n")])
    has(settings.worked_out("sys.zone")[0][0], sh("timedatectl show -p Timezone --value"))
    has(settings.worked_out("sys.kernel")[0][0], sh("uname -r"))
    has(settings.worked_out("users.list")[0][0], sh("awk -F: '$3 >= 1000 && $3 < 60000' /etc/passwd | wc -l"))


@test()
def about_this_server():
    ui = do("about this server")
    has(ui.pages[-1][1], "## This server", sh("uname -n"), "## Processor", sh("nproc"), "## Memory", "## Debian", sh("uname -r"), sh("cat /etc/debian_version"))
    has(do("cpu version").text, "## Processor")
    has(do("system properties").text, "## Memory")
    has(do("device manager").text, "## Disks", "## Network cards")


@test()
def the_power_button_and_the_lid():
    sh("rm -f /etc/systemd/logind.conf.d/*jpp*; systemctl kill -s HUP systemd-logind", ok=False)
    do("what does the power button do", "Nothing")
    has(sh(f"cat {LOGIND}"), "HandlePowerKey=ignore")
    until_works("busctl get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager HandlePowerKey | grep -q ignore", 10)
    do("keep running when the lid is closed")
    has(sh(f"cat {LOGIND}"), "HandlePowerKey=ignore", "HandleLidSwitch=ignore", "HandleLidSwitchDocked=ignore")
    has(do("ignore the lid").text, "already")
    undo()
    has(sh(f"cat {LOGIND}"), "HandlePowerKey=ignore")
    assert "Lid" not in sh(f"cat {LOGIND}")
    undo()
    until_works("busctl get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager HandlePowerKey | grep -q poweroff", 10)


@test()
def never_sleep():
    sh("systemctl unmask sleep.target suspend.target hibernate.target hybrid-sleep.target", ok=False)
    do("never let the server sleep")
    eq(sh("systemctl is-enabled suspend.target", ok=False), "masked")
    has(do("turn off sleep mode").text, "already")
    undo()
    assert sh("systemctl is-enabled suspend.target", ok=False) != "masked"
    do("power.sleep", "Never")
    do("power.sleep", "Yes, when")
    assert sh("systemctl is-enabled suspend.target", ok=False) != "masked"


@test()
def text_or_a_desktop():
    has(do("start without a desktop").text, "no desktop on this server")


@test("update-grub")
def the_start_menu():
    before = settings.menu_wait()
    do("change the grub timeout", "9")
    eq(settings.menu_wait(), 9)
    has(sh("grep -h 'timeout=9' /boot/grub/grub.cfg"), "timeout=9")
    has(do("start menu waits 9 seconds").text, "already")
    undo()
    eq(settings.menu_wait(), before)


@test("apt:nano")
def the_usual_editor():
    sh("DEBIAN_FRONTEND=noninteractive apt-get install -y -q nano vim-tiny ed")
    sh("update-alternatives --auto editor")
    now = os.path.basename(os.path.realpath("/etc/alternatives/editor"))
    other = "vim.tiny" if "nano" in now else "nano"
    do("change the default editor", *([other] if sh("update-alternatives --list editor | wc -l") != "0" else []))
    has(os.path.realpath("/etc/alternatives/editor"), other)
    undo()
    has(os.path.realpath("/etc/alternatives/editor"), now)
    has(sh("update-alternatives --query editor"), "Status: auto")


@test("sysctl")
def ipv6_off_and_on():
    if not works("sysctl -w net.ipv6.conf.all.disable_ipv6=0"):
        print("   (IPv6 can't be changed here)")
        return
    sh("sysctl -w net.ipv6.conf.default.disable_ipv6=0")
    do("turn off ipv6")
    eq(sh("sysctl -n net.ipv6.conf.all.disable_ipv6"), "1")
    has(sh("cat /etc/sysctl.d/*jpp*"), "net.ipv6.conf.all.disable_ipv6 = 1")
    eq(settings.worked_out("net.ipv6")[0], ["Off"])
    undo()
    eq(sh("sysctl -n net.ipv6.conf.all.disable_ipv6"), "0")


@test("apt:locales")
def dates_and_numbers():
    sh("DEBIAN_FRONTEND=noninteractive apt-get install -y -q locales")
    before = read_text("/etc/default/locale") or ""
    do("change the date format", "2026-12-31  14:05  1.234,50")
    has(read_text("/etc/default/locale"), "LC_TIME=en_DK.UTF-8", "LC_PAPER=en_DK.UTF-8")
    eq(sh("LC_ALL=en_DK.UTF-8 date -d 2026-12-31 +%x"), "2026-12-31")
    undo()
    eq(sorted(re.findall(r"(?m)^\w+=.*$", read_text("/etc/default/locale") or "")), sorted(re.findall(r"(?m)^\w+=.*$", before)))


@test()
def who_is_logged_in_on_the_home_screen():
    gone("gina")
    look = ["sh", "-c", "export LC_ALL=C; turn=1\n" + pulse.SLOW]

    def seen():
        m = pulse.Machine({"name": "x", "host": "", "user": "", "port": 22, "groups": []})
        m.slow([ln for ln in system.run(look, timeout=60)[1].splitlines() if not ln.startswith("@")])
        return m.number("users"), m.number("here"), m.number("rooted")
    first = seen()
    person("gina")
    eq(seen(), (first[0] + 1, first[1], first[2]))
    p = subprocess.Popen(["script", "-qec", "su - gina -c 'sleep 25'", "/dev/null"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        until_works("loginctl list-sessions --no-legend | grep gina | grep -qv manager", 10)
        eq(seen(), (first[0] + 1, first[1] + 1, first[2]))
    finally:
        p.terminate()
        p.wait()
    until_works("! loginctl list-sessions --no-legend | grep gina | grep -qv manager", 25)
    sh("loginctl enable-linger gina; sleep 2")                         # her programs go on, but she is gone
    eq(seen(), (first[0] + 1, first[1], first[2]))
    sh("loginctl disable-linger gina", ok=False)
    gone("gina")


@test()
def the_page_with_the_alerts():
    unit = "/etc/systemd/system/jumpy.service"
    write_text(unit, "[Unit]\nDescription=Falls over\n[Service]\nExecStart=/bin/false\n[Install]\nWantedBy=multi-user.target\n")
    sh("systemctl daemon-reload; systemctl start jumpy; sleep 1", ok=False)
    try:
        assert any("jumpy" in str(p) for p in watch.health()[1]), watch.health()
        ui = do("alerts.current", "-")
        has(ui.text, "jumpy")
        write_text(unit, read_text(unit).replace("/bin/false", "/bin/sleep 999"))
        sh("systemctl daemon-reload; systemctl restart jumpy; sleep 1")
        assert not any("jumpy" in str(p) for p in watch.health()[1]), watch.health()
    finally:
        sh(f"systemctl stop jumpy; systemctl reset-failed jumpy; rm {unit}; systemctl daemon-reload", ok=False)
