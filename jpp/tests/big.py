"""A very big server: does j++ stay quick?

    sudo JPP_BREAK_THIS_MACHINE=yes python3 big.py fill     thousands of people, sites, services, files, containers ...
    sudo python3 big.py time                                how long the home screen, every folder view and every look takes
"""
import json
import os
import subprocess
import sys
import time

MB = b"10.0.0.%d - - [01/Jan/2027:%02d:%02d:%02d +0000] \"GET /page/%d HTTP/1.1\" %d 5123 \"-\" \"Mozilla/5.0\" 0.0%d\n"


def sh(line, data=None, ok=True):
    p = subprocess.run(["bash", "-c", line], input=data, capture_output=True, text=True)
    if p.returncode and ok:
        print(f"!! {line[:100]}: {(p.stderr or p.stdout)[-300:]}")
    return p.stdout.strip()


def step(name):
    print(f"{time.strftime('%H:%M:%S')}  {name}", flush=True)


def fill():
    if os.environ.get("JPP_BREAK_THIS_MACHINE") != "yes":
        sys.exit(__doc__)
    step("3000 people, 300 groups")
    sh("newusers", "".join(f"emp{n}:Word-{n}-x:{20000 + n}:{20000 + n}:Employee {n}:/home/emp{n}:/bin/bash\n" for n in range(3000)))
    sh("for g in $(seq 300); do echo \"team$g:x:$((40000 + g)):emp$g,emp$((g + 1)),emp$((g + 2))\"; done >> /etc/group")
    step("400 websites, a big log")
    if os.path.isdir("/etc/nginx"):
        for n in range(400):
            os.makedirs(f"/var/www/site{n}", exist_ok=True)
            with open(f"/var/www/site{n}/index.html", "w") as f:
                f.write(f"site {n}\n")
            with open(f"/etc/nginx/sites-available/site{n}", "w") as f:
                f.write(f"server {{\n    listen 80;\n    server_name site{n}.example.com www.site{n}.example.com;\n    root /var/www/site{n};\n    access_log /var/log/nginx/site{n}.access.log;\n    location / {{ try_files $uri $uri/ =404; }}\n}}\n")
            if not os.path.exists(f"/etc/nginx/sites-enabled/site{n}"):
                os.symlink(f"/etc/nginx/sites-available/site{n}", f"/etc/nginx/sites-enabled/site{n}")
        with open("/var/log/nginx/access.log", "ab") as f:
            for n in range(3_000_000):
                f.write(MB % (n % 250, n // 125000, n // 2083 % 60, n // 35 % 60, n % 9000, 200 if n % 50 else 500, n % 9))
        sh("systemctl reload nginx || systemctl restart nginx")
    step("1500 services, 300 timers, 500 cron jobs")
    for n in range(1500):
        with open(f"/etc/systemd/system/worker{n}.service", "w") as f:
            f.write(f"[Unit]\nDescription=Worker {n}\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/bin/true\n[Install]\nWantedBy=multi-user.target\n")
    for n in range(300):
        with open(f"/etc/systemd/system/worker{n}.timer", "w") as f:
            f.write(f"[Timer]\nOnCalendar=*-*-* 03:{n % 60:02}:00\n[Install]\nWantedBy=timers.target\n")
    with open("/etc/cron.d/many", "w") as f:
        f.write("".join(f"{n % 60} 4 * * * root /bin/true {n}\n" for n in range(500)))
    sh("systemctl daemon-reload; systemctl start $(seq -f 'worker%g.service' 300 1499); systemctl enable -q --now $(seq -f 'worker%g.timer' 0 299)")
    step("100000 files in one folder, 200000 in many")
    sh("mkdir -p /srv/big /srv/tree; cd /srv/big && seq -f 'picture-%06g.jpg' 100000 | xargs touch; cd /srv/tree && for d in $(seq 400); do mkdir -p d$d/a/b; (cd d$d/a/b && seq -f 'f%g.txt' 500 | xargs touch); done")
    step("a text of 300 MB, 400000 lines in the journal")
    sh("yes 'a line of a big text, with a number of words in it' | head -c 300000000 > /srv/big.txt; for i in $(seq 400000); do echo \"message $i from a busy program\"; done | systemd-cat -t busy")
    step("600 rules in the firewall")
    if os.path.exists("/etc/ufw/user.rules"):
        rules = "".join(f"### tuple ### allow tcp {3000 + n} 0.0.0.0/0 any 10.{n // 250}.{n % 250}.0/24 in\n-A ufw-user-input -p tcp --dport {3000 + n} -s 10.{n // 250}.{n % 250}.0/24 -j ACCEPT\n\n" for n in range(600))
        with open("/etc/ufw/user.rules") as f:
            text = f.read()
        with open("/etc/ufw/user.rules", "w") as f:
            f.write(text.replace("### RULES ###\n", "### RULES ###\n\n" + rules, 1))
        sh("ufw allow 22/tcp; ufw --force enable")
    step("150 databases, 2000 tables")
    if os.path.isdir("/etc/postgresql"):
        sh("systemctl start postgresql; runuser -u postgres -- psql -q", "".join(f"CREATE DATABASE shop{n};\n" for n in range(150)))
        sh("runuser -u postgres -- psql -q shop0", "".join(f"CREATE TABLE t{n} (id int primary key, word text);\n" for n in range(2000)) + "INSERT INTO t0 SELECT n, 'word ' || n FROM generate_series(1, 1000000) n;\n")
    step("120 containers")
    if sh("command -v docker", ok=False):
        sh("for i in $(seq 120); do docker run -d --name box$i busybox:latest sleep 100000; done")
    step("200 shares")
    if os.path.exists("/etc/samba/smb.conf"):
        with open("/etc/samba/smb.conf", "a") as f:
            f.write("".join(f"\n[share{n}]\n   path = /srv/tree/d{n + 1}\n   read only = no\n   valid users = emp{n}\n" for n in range(200)))
        sh("systemctl restart smbd")
    step("150 servers in the list, 3000 notes in the history")
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
    if os.path.isdir("/usr/lib/jpp"):
        sys.path.insert(0, "/usr/lib/jpp")
    from jpp import history, servers
    os.makedirs(os.path.dirname(servers.FILE), exist_ok=True)
    with open(servers.FILE, "w") as f:
        json.dump([{"name": f"web{n}", "host": f"10.255.{n // 250}.{n % 250 + 1}", "user": "root", "port": 22, "groups": [f"rack{n % 10}"]} for n in range(150)], f)
    os.makedirs(os.path.dirname(history.FILE), exist_ok=True)
    with open(history.FILE, "a") as f:
        f.write("".join(json.dumps({"time": "2027-01-01 01:00:00", "what": f"Changed thing {n}", "command": f"true {n}", "undo": None, "undo_what": None, "root": False, "undone": False}) + "\n" for n in range(3000)))
    step("done")


def clock():
    from helpers import QuietApp
    from jpp import folders, history, live, lookup, match, notepad, places, system
    rows = []

    def took(name, fn):
        start = time.time()
        try:
            fn()
        except Exception as e:
            name += f"   ({type(e).__name__}: {e})"
        rows.append((time.time() - start, name))
        print(f"{rows[-1][0]:7.2f}s  {name}", flush=True)

    def part(fn):
        with system.asked_once(live.ASKED):
            fn()
    data = live.Live()
    for name, fn in live.Live.AREAS.items():
        took(f"home: {name}", lambda: part(fn))
    took("home: security and upkeep", data._security_and_upkeep)
    with system.asked_once(live.ASKED):
        took("the whole home screen", data.look)
    ui = QuietApp()
    took("the home screen drawn", lambda: (setattr(ui, "stack", [ui.home()]), ui.draw()))
    for line in ("show websites", "who uses the disk", "restart nginx", "delete the person emp77", "a word that means nothing at all"):
        took(f"understand: {line}", lambda: match.match(line))
    for name in ("emp77", "site200.example.com", "worker900", "box50", "shop77"):
        took(f"look for the thing {name}", lambda: lookup.things(ui, name))
    for folder in ("/srv/big", "/srv/tree", "/home", "/var/log", "/etc", "/usr/bin"):
        took(f"folder {folder}", lambda: folders.Window(ui, places.Folder(folder)) and places.Folder(folder).tiles(ui))
    took("the history", history.load)
    took("open a text of 300 MB", lambda: notepad.load(ui, "/srv/big.txt"))
    print(f"\n{sum(r[0] for r in rows):.1f}s in all")


if __name__ == "__main__":
    {"fill": fill, "time": clock}.get(sys.argv[-1], lambda: sys.exit(__doc__))()
