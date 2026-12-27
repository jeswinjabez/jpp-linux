"""Breaks a real machine in many ways and checks that "What's wrong?" repairs it.

ONLY for a throwaway test machine with systemd: it breaks nginx, redis, SSH and
the package list on purpose. Needs root, and: nginx redis-server openssh-server.

    sudo JPP_BREAK_THIS_MACHINE=yes python3 machine_test.py [name of one test]
"""
import os
import subprocess
import sys
import time

if os.environ.get("JPP_BREAK_THIS_MACHINE") != "yes" or os.geteuid() != 0:
    sys.exit(__doc__)

os.umask(0o022)

from helpers import QuietApp  # noqa: E402
from jpp import configs, doctor, history, system  # noqa: E402


def sh(cmd, check=False):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if check and p.returncode:
        raise AssertionError(f"{cmd}: {p.stdout}{p.stderr}")
    return p.stdout + p.stderr


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def unit(name, body, start=True):
    write(f"/etc/systemd/system/{name}.service", f"[Unit]\nDescription=j++ test {name}\n[Service]\n{body}\n")
    sh("systemctl daemon-reload")
    if start:
        sh(f"systemctl reset-failed {name}; systemctl start {name}")
        time.sleep(0.6)


def drop(name):
    sh(f"systemctl stop {name}; systemctl reset-failed {name}; rm -rf /etc/systemd/system/{name}.service "
       f"/etc/systemd/system/{name}.service.d; systemctl daemon-reload")


def look(service, key, line=""):
    """Ask what's wrong; the first finding must be of this kind. Returns (ui, finding)."""
    ui = QuietApp()
    if line:
        ui.findings = None
        look_ = doctor.Look(service, True)
        found = doctor.from_text(look_, [line])
    elif service:
        look_, found = doctor.check_service(service, True)
    else:
        found, _ = doctor.check_everything(True)
        found = [f for f in found if f.key == key] or found
    assert found, f"nothing found, expected {key}"
    assert found[0].key == key, f"found {[(f.key, f.cause) for f in found]}, expected {key}"
    return ui, found[0]


def fix(ui, finding, service, n=0):
    doctor.apply(ui, finding, finding.fixes[n], service, 1)
    assert ui.said[-1].startswith("Fixed."), f"{ui.said[-1]} | {ui.details}"


def undo(ui):
    ui.run_action("history.undo")
    assert ui.said[-1].startswith("Undone"), f"{ui.said[-1]} {ui.details}"


def active(name):
    return system.is_active(name) == "active"


TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


@test
def nginx_typo_in_settings():
    path = "/etc/nginx/nginx.conf"
    good = open(path).read()
    sh("systemctl restart nginx", True)
    configs.keep_working("nginx")
    write(path, good.replace("http {", "http {\n    foo bar;", 1))
    sh("systemctl restart nginx")
    assert not active("nginx")
    ui, f = look("nginx", "config")
    assert '"foo" means nothing' in f.cause, f.cause
    assert any(s.startswith(">") and "foo bar" in s for s in f.show), f.show
    assert f.fixes[0].label == "Put back the last working copy"
    fix(ui, f, "nginx")
    assert active("nginx") and open(path).read() == good
    undo(ui)
    assert "foo bar" in open(path).read()
    write(path, good)
    sh("systemctl reset-failed nginx; systemctl restart nginx", True)


@test
def nginx_new_site_with_mistake():
    site = "/etc/nginx/sites-available/newsite"
    write(site, "server {\n  listen 8088;\n  root /var/www/html\n  index x;\n}\n")
    sh(f"ln -sf {site} /etc/nginx/sites-enabled/newsite; systemctl restart nginx")
    ui, f = look("nginx", "config")
    assert "newsite" in f.cause, f.cause
    n = [x.label for x in f.fixes].index("Turn off the site newsite for now")
    fix(ui, f, "nginx", n)
    assert active("nginx")
    sh("rm -f /etc/nginx/sites-enabled/newsite " + site)


@test
def port_taken_by_a_service():
    sh("systemctl stop nginx")
    unit("webby", "ExecStart=/usr/bin/python3 -m http.server 80")
    sh("systemctl start nginx")
    assert not active("nginx")
    ui, f = look("nginx", "port")
    assert "webby already uses it" in f.cause, f.cause
    fix(ui, f, "nginx")
    assert active("nginx") and not active("webby")
    undo(ui)
    assert active("webby") and not active("nginx")
    drop("webby")
    sh("systemctl reset-failed nginx; systemctl start nginx", True)


@test
def port_taken_by_a_program():
    sh("systemctl stop nginx")
    p = subprocess.Popen(["python3", "-m", "http.server", "80"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.5)
    sh("systemctl start nginx")
    ui, f = look("nginx", "port")
    fix(ui, f, "nginx")
    p.wait(3)
    assert active("nginx")


@test
def permission_on_a_file():
    write("/srv/jt/app/data.txt", "x", 0o600)
    os.chmod("/srv/jt/app", 0o700)
    unit("reader", "User=www-data\nExecStart=/bin/sh -c 'cat /srv/jt/app/data.txt && exec sleep 99'")
    ui, f = look("reader", "permission")
    fix(ui, f, "reader")
    assert active("reader")
    undo(ui)
    assert os.stat("/srv/jt/app").st_mode & 0o777 == 0o700
    assert os.stat("/srv/jt/app/data.txt").st_mode & 0o777 == 0o600
    drop("reader")
    sh("rm -rf /srv/jt")


@test
def permission_to_write():
    os.makedirs("/var/lib/jt", exist_ok=True)
    unit("writer", "User=www-data\nExecStart=/bin/sh -c 'touch /var/lib/jt/new && exec sleep 99'")
    ui, f = look("writer", "permission")
    fix(ui, f, "writer")
    undo(ui)
    assert os.stat("/var/lib/jt").st_uid == 0
    drop("writer")
    sh("rm -rf /var/lib/jt")


@test
def permission_on_secrets_is_left_alone():
    unit("nosy", "User=www-data\nExecStart=/bin/cat /etc/shadow")
    ui, f = look("nosy", "permission")
    assert not f.fixes and "secrets" in f.cause, f.cause
    drop("nosy")


@test
def missing_folder():
    site = "/etc/nginx/sites-available/logsite"
    write(site, "server { listen 8089; access_log /var/log/nginx/jt/a.log; }\n")
    sh(f"ln -sf {site} /etc/nginx/sites-enabled/logsite; systemctl restart nginx")
    ui, f = look("nginx", "missing")
    fix(ui, f, "nginx")
    assert active("nginx") and os.path.isdir("/var/log/nginx/jt")
    sh(f"rm -rf /etc/nginx/sites-enabled/logsite {site} /var/log/nginx/jt; systemctl restart nginx")


@test
def missing_file_comes_back():
    path = "/etc/nginx/mime.types"
    good = open(path).read()
    sh("systemctl restart nginx", True)
    configs.keep_working("nginx")
    os.unlink(path)
    sh("systemctl restart nginx")
    ui, f = look("nginx", "missing")
    fix(ui, f, "nginx")
    assert open(path).read() == good


@test
def program_not_marked():
    write("/usr/local/bin/jt-app", "#!/bin/sh\nexec sleep 99\n", 0o644)
    unit("app1", "ExecStart=/usr/local/bin/jt-app")
    ui, f = look("app1", "exec")
    fix(ui, f, "app1")
    undo(ui)
    assert os.stat("/usr/local/bin/jt-app").st_mode & 0o777 == 0o644
    write("/usr/local/bin/jt-app", "#!/bin/sh\r\nexec sleep 99\r\n", 0o755)
    sh("systemctl reset-failed app1; systemctl restart app1")
    time.sleep(0.5)
    ui, f = look("app1", "exec")
    assert "Windows" in f.cause, f.cause
    fix(ui, f, "app1")
    os.unlink("/usr/local/bin/jt-app")
    sh("systemctl restart app1")
    ui, f = look("app1", "exec")
    assert "doesn't exist" in f.cause, f.cause
    drop("app1")


@test
def missing_user():
    unit("app2", "User=jtuser\nExecStart=/bin/sleep 99")
    ui, f = look("app2", "user")
    fix(ui, f, "app2")
    sh("systemctl stop app2")
    undo(ui)
    assert "jtuser" not in open("/etc/passwd").read()
    drop("app2")


@test
def missing_work_folder():
    unit("app3", "User=www-data\nWorkingDirectory=/srv/jt3/run\nExecStart=/bin/sleep 99")
    ui, f = look("app3", "workdir")
    fix(ui, f, "app3")
    drop("app3")
    sh("rm -rf /srv/jt3")


@test
def masked_stopped_and_not_installed():
    sh("systemctl stop redis-server; systemctl mask --runtime redis-server")
    ui, f = look("redis-server", "masked")
    sh("systemctl unmask --runtime redis-server")
    ui, f = look("redis-server", "stopped")
    fix(ui, f, "redis-server")
    undo(ui)
    assert not active("redis-server")
    sh("systemctl start redis-server")
    ui, f = look("apache2", "not_installed")


@test
def too_many_open_files():
    code = "import time;f=[open(\"/dev/null\") for i in range(500)];time.sleep(99)"
    unit("app4", f"LimitNOFILE=64\nExecStart=/usr/bin/python3 -c '{code}'")
    ui, f = look("app4", "open_files")
    fix(ui, f, "app4")
    undo(ui)
    assert not os.path.exists("/etc/systemd/system/app4.service.d/jpp-open-files.conf")
    drop("app4")


@test
def redis_settings():
    path = "/etc/redis/redis.conf"
    good = open(path).read()
    sh("systemctl restart redis-server")
    configs.keep_working("redis-server")
    write(path, "foo 1\n" + good, 0o640)
    sh("chown redis:redis " + path + "; systemctl restart redis-server")
    ui, f = look("redis-server", "config")
    assert "line 1" in f.cause, f.cause
    fix(ui, f, "redis-server")
    assert open(path).read() == good


@test
def ssh_settings():
    path = "/etc/ssh/sshd_config"
    good = open(path).read()
    configs.check("ssh", lambda cmd: system.run(cmd))
    write(path, good + "\nPermitRootLoginn no\n")
    ui, f = look("ssh", "config")
    assert "PermitRootLoginn" in f.cause and "typo" in f.cause, f.cause
    fix(ui, f, "ssh")
    assert open(path).read() == good


@test
def database_is_down():
    sh("systemctl stop redis-server")
    unit("app5", "ExecStart=/bin/sh -c 'redis-cli ping || { echo Error: connect ECONNREFUSED 127.0.0.1:6379; exit 1; }; "
                 "exec sleep 99'")
    ui, f = look("app5", "database")
    fix(ui, f, "app5")
    assert active("redis-server")
    drop("app5")


@test
def app_behind_the_site():
    site = "/etc/nginx/sites-available/proxy"
    write(site, "server { listen 8090; location / { proxy_pass http://127.0.0.1:3999; } }\n")
    sh(f"ln -sf {site} /etc/nginx/sites-enabled/proxy; systemctl restart nginx; sleep 1")
    out = sh("python3 -c \"import urllib.request as u; u.urlopen('http://127.0.0.1:8090/')\"")
    assert "502" in out, out
    ui, f = look("nginx", "upstream")
    assert "3999" in f.cause, f.cause
    sh(f"rm -f /etc/nginx/sites-enabled/proxy {site}; systemctl restart nginx")


@test
def slow_start_and_repeated_failure():
    unit("app6", "Type=notify\nTimeoutStartSec=2\nExecStart=/bin/sleep 99")
    sh("systemctl start app6")
    ui, f = look("app6", "timeout")
    drop("app6")
    unit("app7", "Restart=always\nRestartSec=0\nExecStart=/bin/sh -c 'exit 1'")
    time.sleep(1)
    ui, f = look("app7", "too_often")
    drop("app7")


@test
def only_its_own_folders():
    os.makedirs("/srv/jt8", exist_ok=True)
    unit("app8", "ProtectSystem=strict\nExecStart=/bin/sh -c 'touch /srv/jt8/x && exec sleep 99'")
    ui, f = look("app8", "readonly")
    fix(ui, f, "app8")
    undo(ui)
    drop("app8")
    sh("rm -rf /srv/jt8")


@test
def certificate_missing_and_expired():
    site = "/etc/nginx/sites-available/tls"
    write(site, "server {\n listen 8443 ssl;\n server_name tls.example;\n ssl_certificate /etc/ssl/jt/c.pem;\n"
                " ssl_certificate_key /etc/ssl/jt/k.pem;\n}\n")
    sh(f"ln -sf {site} /etc/nginx/sites-enabled/tls; systemctl restart nginx")
    ui, f = look("nginx", "cert")
    fix(ui, f, "nginx")
    undo(ui)
    os.makedirs("/etc/ssl/jt", exist_ok=True)
    sh("openssl req -x509 -newkey rsa:2048 -nodes -keyout /etc/ssl/jt/k.pem -out /etc/ssl/jt/c.pem -days 1 "
       "-subj /CN=tls.example; systemctl reset-failed nginx; systemctl restart nginx", True)
    found = doctor.check_certs(doctor.Look(None, True))
    assert found and "expires within" in found[0].cause, found
    sh(f"rm -rf /etc/nginx/sites-enabled/tls {site} /etc/ssl/jt; systemctl restart nginx")


@test
def software_half_installed():
    base = "/tmp/jtpkg"
    write(f"{base}/DEBIAN/control", "Package: jt-half\nVersion: 1\nArchitecture: all\nMaintainer: j <j@localhost>\n"
                                    "Description: test\n")
    sh(f"dpkg-deb -b {base} /tmp/jt.deb && dpkg --unpack /tmp/jt.deb", True)
    ui, f = look(None, "apt_interrupted")
    fix(ui, f, None)
    assert system.installed("jt-half")
    sh("dpkg -P jt-half")
    write(f"{base}/DEBIAN/control", "Package: jt-half\nVersion: 1\nArchitecture: all\nMaintainer: j <j@localhost>\n"
                                    "Depends: jt-does-not-exist\nDescription: test\n")
    sh(f"dpkg-deb -b {base} /tmp/jt.deb && dpkg --force-depends -i /tmp/jt.deb", True)
    ui, f = look(None, "apt_broken")
    sh(f"dpkg -P jt-half; rm -rf {base} /tmp/jt.deb")


@test
def disk_in_fstab_is_gone():
    good = open("/etc/fstab").read() if os.path.exists("/etc/fstab") else ""
    write("/etc/fstab", good + "UUID=0000-JT  /mnt/jt  ext4  defaults  0  2\n")
    ui, f = look(None, "fstab")
    fix(ui, f, None)
    assert "defaults,nofail" in open("/etc/fstab").read()
    undo(ui)
    assert "nofail" not in open("/etc/fstab").read()
    write("/etc/fstab", good)


@test
def full_disk():
    sh("truncate -s 20M /tmp/jt.img; mkfs.ext4 -q /tmp/jt.img; mkdir -p /mnt/jtfull; mount /tmp/jt.img /mnt/jtfull; "
       "head -c 30M /dev/zero > /mnt/jtfull/x")
    try:
        ui, f = look(None, "disk_full")
        assert "/mnt/jtfull" in f.cause, f.cause
    finally:
        sh("umount /mnt/jtfull; rm -rf /mnt/jtfull /tmp/jt.img")


@test
def no_network():
    route = sh("ip route show default").strip()
    sh("ip route del default")
    try:
        ui, f = look(None, "network")
    finally:
        sh(f"ip route add {route}", True)


@test
def restart_needed():
    write("/run/reboot-required", "")
    try:
        look(None, "reboot")
    finally:
        os.unlink("/run/reboot-required")


@test
def memory_limit():
    unit("app9", "MemoryMax=20M\nMemorySwapMax=0\nExecStart=/usr/bin/python3 -c 'x=bytearray(200000000)'")
    time.sleep(1)
    if "oom-kill" in sh("journalctl -u app9 --no-pager"):
        look("app9", "oom")
    drop("app9")


def main():
    history_file = history.FILE
    only = sys.argv[1:]
    bad = 0
    for fn in TESTS:
        if only and fn.__name__ not in only:
            continue
        t = time.time()
        try:
            fn()
            print(f"ok    {fn.__name__} ({time.time() - t:.1f}s)", flush=True)
        except Exception as e:
            bad += 1
            print(f"FAIL  {fn.__name__}: {e.__class__.__name__}: {e}", flush=True)
    ran = [fn for fn in TESTS if not only or fn.__name__ in only]
    print(f"{len(ran) - bad} of {len(ran)} fine, history in {history_file}")
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
