"""The jobs of the area Monitoring, for real. A second server is needed for some of them: JPP_PEER=ADDRESS, where
root may log in from here with a key. Without it, those tests are left out."""
import json
import os
import re
import time

from really import do, eq, has, read_text, sh, test, undo, until_works, works, write_text

PEER = os.environ.get("JPP_PEER")
API = "http://127.0.0.1:9090/api/v1/query?query="


def ask(query):
    return json.loads(sh(f"curl -s --data-urlencode {json.dumps('query=' + query)} http://127.0.0.1:9090/api/v1/query"))["data"]["result"]


def soon(query, seconds=70):
    """Until Prometheus knows something about it."""
    end = time.time() + seconds
    while not ask(query) and time.time() < end:
        time.sleep(1)
    return ask(query)


def quick():
    """Once a minute is slow for a test."""
    sh("sed -i 's/_interval: 1m/_interval: 3s/' /etc/prometheus/prometheus.yml; systemctl start prometheus")
    until_works("curl -s http://127.0.0.1:9090/-/ready | grep -q Ready", 60)
    sh("systemctl reload prometheus")


def clean():
    sh("systemctl disable -q --now prometheus prometheus-node-exporter prometheus-blackbox-exporter jpp-snmp.timer; rm -rf /etc/prometheus/jpp /etc/prometheus/jpp.off /etc/jpp/snmp.json /etc/systemd/system/jpp-snmp.*; "
       "find /var/lib/prometheus/metrics2 -mindepth 1 -delete; rm -f /var/lib/prometheus/node-exporter/jpp*; for f in /etc/prometheus/prometheus.yml /etc/default/prometheus /etc/default/prometheus-node-exporter; do [ ! -e $f.before-jpp ] || mv $f.before-jpp $f; done", ok=False)


def an_old_month(name):
    """Numbers of the last 40 days, as if they had been measured: 25% busy, and 75% every noon."""
    now, rows, idle = int(time.time()), {"cpu": [], "free": [], "all": [], "size": [], "avail": []}, 0
    for t in range(now - 40 * 86400, now - 3 * 3600, 600):
        idle += 600 * (0.25 if t % 86400 // 3600 == 12 else 0.75)
        rows["cpu"].append(f'node_cpu_seconds_total{{cpu="0",mode="idle",name="{name}"}} {idle} {t}')
        rows["free"].append(f'node_memory_MemAvailable_bytes{{name="{name}"}} 4e9 {t}')
        rows["all"].append(f'node_memory_MemTotal_bytes{{name="{name}"}} 8e9 {t}')
        full = 0.2 + 0.6 * (t - now + 40 * 86400) / (40 * 86400)
        rows["avail"].append(f'node_filesystem_avail_bytes{{name="{name}",mountpoint="/",fstype="ext4"}} {1e11 * (1 - full)} {t}')
        rows["size"].append(f'node_filesystem_size_bytes{{name="{name}",mountpoint="/",fstype="ext4"}} 1e11 {t}')
    kinds = {"cpu": ("node_cpu_seconds", "counter"), "free": ("node_memory_MemAvailable_bytes", "gauge"), "all": ("node_memory_MemTotal_bytes", "gauge"), "avail": ("node_filesystem_avail_bytes", "gauge"), "size": ("node_filesystem_size_bytes", "gauge")}
    write_text("/tmp/old.om", "".join(f"# TYPE {kinds[k][0]} {kinds[k][1]}\n" + "\n".join(v) + "\n" for k, v in rows.items()) + "# EOF\n")
    sh("systemctl stop prometheus; promtool tsdb create-blocks-from openmetrics --max-block-duration=720h /tmp/old.om /var/lib/prometheus/metrics2 >/dev/null 2>&1; chown -R prometheus: /var/lib/prometheus/metrics2; systemctl start prometheus")
    until_works("curl -s http://127.0.0.1:9090/-/ready | grep -q Ready")


@test("apt:prometheus")
def graphs_of_a_server():
    clean()
    has(do("show graphs", fails=True).text, "set up monitoring")
    ui = do("set up monitoring", "1 year")
    has(ui.text, "once a minute from now on")
    for port, unit in (("9090", "prometheus"), ("9100", "prometheus-node-exporter")):
        until_works(f"ss -ltnH 'sport = :{port}' | grep -q .")
        assert "127.0.0.1:" + port in sh(f"ss -ltnH 'sport = :{port}'"), f"{unit} listens to others: " + sh("ss -ltn")
    has(sh("tr '\\0' ' ' < /proc/$(pgrep -x prometheus)/cmdline"), "retention.time=365d")
    name = sh("hostname")
    an_old_month(name)
    quick()
    text = do("show graphs of the last month", "?").text
    has(text, f"page '{name}: the last month'", "Processor", "most 75%", "usually 27%", "Memory", "50%", "Fullest disk", "now 79%")
    assert soon(f'up{{name="{name}"}} == 1')
    assert soon(f'rate(node_cpu_seconds_total{{name="{name}",mode="user"}}[1m])')
    has(do("graph.show", "The last day").text, "Processor", "now ")
    has(do("how busy are all servers").text, name, "75%", "on")
    has(do("monitoring status").text, "keeps the numbers", "1 server", "1 year")
    do("how long are the numbers kept", "3 months")
    until_works("pgrep -x prometheus")
    has(sh("tr '\\0' ' ' < /proc/$(pgrep -x prometheus)/cmdline"), "retention.time=90d")
    has(do("set up monitoring").text, "here already")


@test("prometheus")
def watch_websites():
    quick()
    if not works("systemctl is-active -q nginx"):
        sh("systemctl start nginx")
    do("monitor website http://127.0.0.1/")
    do("monitored.web", "http://127.0.0.1:9/broken")
    assert soon("probe_success == 1") and soon("probe_success == 0"), sh("systemctl status prometheus-blackbox-exporter; cat /etc/prometheus/jpp/websites.json")
    has(sh("ss -ltnH 'sport = :9115'"), "127.0.0.1:9115")
    text = do("show what is watched").text
    has(text, "127.0.0.1:9/broken", "DOESN'T ANSWER", "answers")
    text = do("uptime of my websites").text
    assert re.search(r"127.0.0.1 +100% ", text) and re.search(r"broken +0.00%", text), text
    has(do("how fast did a website answer", "127.0.0.1", "The last day").text, "Time until it answered", "ms")
    has(sh('cd /usr/lib/jpp && python3 -c "from jpp import monitor; print(monitor.troubles({}))"'), "The website 127.0.0.1:9/broken doesn't answer.")
    do("stop watching a website", "broken")
    assert "broken" not in read_text("/etc/prometheus/jpp/websites.json")
    undo()
    assert "broken" in read_text("/etc/prometheus/jpp/websites.json")
    do("monitored.remove", "broken")


def a_switch():
    """The part of a switch is played by snmpd on this machine."""
    if not works("command -v snmpd"):
        sh("DEBIAN_FRONTEND=noninteractive apt-get install -yq snmpd >/dev/null 2>&1")
    sh("systemctl stop snmpd; sed -i '/usmUser\\|createUser/d' /var/lib/snmp/snmpd.conf; echo 'createUser mona SHA \"Long-Word-1\" AES \"Long-Word-1\"' >> /var/lib/snmp/snmpd.conf")
    write_text("/etc/snmp/snmpd.conf", "agentaddress udp:127.0.0.1:161\nrocommunity Geheim-7 127.0.0.1\nrouser mona priv\nsysName switch-lab\n")
    sh("systemctl start snmpd; sleep 1")


@test(["prometheus", "apt:snmpd"])
def watch_a_switch():
    a_switch()
    quick()
    has(do("watch a router or switch", "lab", "127.0.0.1", "community", "wrong", fails=True).text, "doesn't answer")
    ui = do("watch a router or switch", "lab", "127.0.0.1", "community", "Geheim-7")
    has(ui.text, "switch-lab", "in use")
    eq(sh("stat -c %a /etc/jpp/snmp.json"), "600")
    has(read_text("/var/lib/prometheus/node-exporter/jpp-snmp.prom"), 'jpp_device_up{device="lab"} 1', 'jpp_port_in_bytes_total{device="lab",port="lo"}')
    do("monitored.device", "secure", "127.0.0.1", "SNMP 3", "mona", "Long-Word-1")
    has(read_text("/var/lib/prometheus/node-exporter/jpp-snmp.prom"), 'jpp_device_up{device="secure"} 1')
    assert works("systemctl is-active jpp-snmp.timer")
    assert soon('jpp_device_up{device="lab"} == 1') and soon('rate(jpp_port_in_bytes_total{device="lab"}[2m])', 130)
    has(do("traffic of a switch", "lab", "The last day").text, "in: ", "out: ", "bit")
    has(do("show what is watched").text, "lab", "device")
    sh("systemctl stop snmpd; systemctl start jpp-snmp")
    has(read_text("/var/lib/prometheus/node-exporter/jpp-snmp.prom"), 'jpp_device_up{device="lab"} 0')
    do("monitored.remove", "secure")
    do("monitored.remove", "lab")
    assert not works("systemctl is-active jpp-snmp.timer")


def peer():
    """The second server is in the list, as "peer1"."""
    if "peer1" not in (read_text("/etc/jpp/servers.json") or ""):
        for other in re.findall(rf'"name": "([^"]+)",\s*"host": "{re.escape(PEER)}"', read_text("/etc/jpp/servers.json") or ""):            # another test may have added it, with its own name
            do("servers.remove", "?" + other)
        do("servers.add", PEER, "peer1", "root", "22", "", "?No")


@test("prometheus")
def watch_another_server():
    if not PEER:
        print("   (no JPP_PEER, so this is left out)")
        return
    peer()
    quick()
    ui = do("watch another server", "peer1")
    has(ui.text, "peer1: measured once a minute")
    assert soon('up{name="peer1"} == 1'), sh("cat /etc/prometheus/jpp/servers.json")
    has(sh(f"ssh -o BatchMode=yes root@{PEER} systemctl show prometheus-node-exporter -p IPAddressAllow -p IPAddressDeny"), "127.0.0.0/8", "0.0.0.0/0")
    has(do("how busy are all servers").text, "peer1", "on")
    assert soon('rate(node_cpu_seconds_total{name="peer1"}[1m])')
    has(do("graph.show", "peer1", "The last day").text, "page 'peer1", "Memory")
    do("stop watching a server", "?peer1", "Take it away")
    assert not works(f"curl -s -m 5 http://{PEER}:9100/metrics"), "it still answers"


@test("prometheus")
def graphs_in_the_browser():
    if not works("docker info"):
        print("   (no Docker, so this is left out)")
        return
    if not works("docker image inspect grafana/grafana-oss") and not works("timeout 300 docker pull -q grafana/grafana-oss"):
        print("   (Grafana can't be downloaded here, so this is left out)")
        return
    ui = do("install grafana", "Graf-Word-9", "Graf-Word-9")
    has(ui.text, ":3000 in a browser")
    until_works("curl -s http://127.0.0.1:3000/api/health | grep -q ok", 60)
    board = json.loads(sh("curl -s -u admin:Graf-Word-9 http://127.0.0.1:3000/api/dashboards/uid/jpp-servers"))
    eq(board["dashboard"]["title"], "Servers")
    got = sh("curl -s -u admin:Graf-Word-9 'http://127.0.0.1:3000/api/datasources/proxy/uid/jpp/api/v1/query?query=up'")
    has(got, '"status":"success"', sh("hostname"))
    assert "Graf-Word-9" not in sh("ps axww")
    do("remove grafana")
    assert not works("docker inspect grafana") and not os.path.exists("/etc/jpp/grafana")


@test("prometheus")
def stop_monitoring():
    do("remove the monitoring", "Keep")
    assert not works("systemctl is-active prometheus") and not os.path.exists("/etc/prometheus/jpp")
    has(do("show graphs", fails=True).text, "set up monitoring")
    undo()
    assert works("systemctl is-active prometheus") and os.path.exists("/etc/prometheus/jpp/servers.json")
    do("monitor.remove", "Delete")
    eq(sh("ls -A /var/lib/prometheus/metrics2"), "")


# ---------- logs of other servers ----------

@test("apt:rsyslog")
def logs_of_other_servers():
    sh("rm -rf /var/log/servers /etc/rsyslog.d/*jpp*", ok=False)
    has(do("logs of other servers", fails=True).text, "doesn't collect logs yet")
    do("collect the logs of other servers", "20")
    has(read_text("/etc/logrotate.d/jpp-servers"), "rotate 20")
    until_works("ss -ltn | grep -q ':514 '")
    # this server itself sends some, like a router would (it may always)
    sh("logger -n 127.0.0.1 -T -P 514 --rfc5424 -t kitchen 'the soup is hot'; logger -n 127.0.0.1 -d -P 514 --rfc3164 -t kitchen 'the soup is cold'; sleep 1.5")
    name = sh("hostname")
    has(do("logs of other servers").text, name)
    has(do("show the logs of a server", "?" + name).text, "the soup is hot", "the soup is cold")
    has(do("find soup in the logs of all servers", "Today").text, "the soup is hot")
    eq(sh(f"stat -c '%a %G' /var/log/servers/{name}.log"), "640 adm")
    sh("logrotate -f /etc/logrotate.d/jpp-servers; logger -n 127.0.0.1 -T -P 514 --rfc5424 -t kitchen 'the soup is gone'; sleep 1.5")
    has(do("loghost.search", "soup", "Everything").text, "the soup is hot", "the soup is gone")
    do("loghost.device", "router1", "192.168.77.2")
    has(read_text("/etc/rsyslog.d/30-jpp-receive.conf"), "192.168.77.2")
    undo()
    assert "192.168.77.2" not in read_text("/etc/rsyslog.d/30-jpp-receive.conf")
    do("loghost.keep", "10")
    has(read_text("/etc/logrotate.d/jpp-servers"), "rotate 10")

    do("send the logs of this server to another one", "127.0.0.1", "514")
    sh("logger -t kitchen 'sent on by rsyslog'; sleep 1.5")
    has(do("loghost.search", "sent on by", "Today").text, "sent on by rsyslog")
    do("stop sending the logs of this server")
    assert not os.path.exists("/etc/rsyslog.d/60-jpp-send.conf")

    if PEER:
        peer()
        sh(f"ssh root@{PEER} 'logger -n {sh('hostname -I').split()[0]} -T -P 514 -t kitchen not allowed'", ok=False)
        assert not works("grep -rq 'not allowed' /var/log/servers"), "a stranger may send"
        has(do("send the logs of a server here", "peer1").text, "the logs come here from now on")
        sh(f"ssh root@{PEER} 'logger -t kitchen peer says hello'; sleep 2")
        has(do("loghost.search", "peer says", "Today").text, "peer says hello")
        do("take no logs from a server any more", "peer1")
        sh(f"ssh root@{PEER} 'logger -t kitchen after the end'; sleep 2")
        assert not works("grep -rq 'after the end' /var/log/servers")
    do("stop collecting logs", "Delete")
    assert not os.path.exists("/var/log/servers") and not works("ss -ltn | grep -q ':514 '")
