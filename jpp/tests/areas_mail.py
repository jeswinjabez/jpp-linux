"""The jobs of the area Mail server, for real. "out" (see areas_network.py) plays the internet: another mail server
there takes the mail for far.test, and sends some to this server. The names come from a small DNS server here."""
import email
import glob
import imaplib
import os
import re
import smtplib
import ssl
import subprocess
import time

from areas_network import nets
from really import do, eq, has, read_text, sh, test, undo, until_works, works, write_text

ME, FAR, WORD = "192.168.78.1", "192.168.78.2", "Mail-Word-77"
SINK = '''
import os, socketserver
class Peer(socketserver.StreamRequestHandler):
    def handle(self):
        say = lambda t: (self.wfile.write(t.encode() + b"\\r\\n"), self.wfile.flush())
        say("220 mx.far.test"); to = []
        while True:
            ln = self.rfile.readline().decode("utf-8", "replace")
            if not ln:
                return
            w = ln[:4].upper()
            if w == "RCPT":
                to.append(ln.split("<")[1].split(">")[0])
                if to[-1].startswith("nobody@"):
                    to.pop(); say("550 no such person"); continue
            if w == "DATA":
                say("354 go on"); text = b""
                while not text.endswith(b"\\r\\n.\\r\\n"):
                    text += self.rfile.readline()
                n = len(os.listdir("/tmp/sink"))
                open(f"/tmp/sink/{n:03d}", "wb").write(b"X-To: " + ",".join(to).encode() + b"\\r\\n" + text); to = []
            say("221 bye" if w == "QUIT" else "250 ok")
            if w == "QUIT":
                return
class S(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
S(("0.0.0.0", 25), Peer).serve_forever()
'''


def world():
    """The internet: names, and a mail server for far.test."""
    nets()
    sh("rm -rf /tmp/sink; mkdir -p /tmp/sink")
    write_text("/tmp/sink.py", SINK)
    sh("setsid ip netns exec out python3 /tmp/sink.py >/dev/null 2>&1 & sleep 0.3")
    if not works("command -v dnsmasq"):
        sh("DEBIAN_FRONTEND=noninteractive apt-get install -yq dnsmasq-base bind9-dnsutils >/dev/null 2>&1")
    names()


def names(*more):
    sh("[ ! -e /tmp/dns.pid ] || kill $(cat /tmp/dns.pid) 2>/dev/null; sleep 0.2; systemctl stop dnsmasq 2>/dev/null; true")
    lines = ["mx-host=far.test,mx.far.test,10", f"address=/mx.far.test/{FAR}", f"ptr-record=2.78.168.192.in-addr.arpa,mx.far.test", "txt-record=far.test,v=spf1 mx ~all", f"address=/mail.firma.test/{ME}", *more]
    write_text("/tmp/dns.conf", "\n".join(["no-resolv", "no-hosts", "listen-address=127.0.0.1", "bind-interfaces", "pid-file=/tmp/dns.pid", *lines]) + "\n")
    sh("dnsmasq -C /tmp/dns.conf")
    if not os.path.exists("/tmp/resolv.old"):
        sh("cat /etc/resolv.conf > /tmp/resolv.old")
    sh("echo nameserver 127.0.0.1 > /etc/resolv.conf; [ ! -d /var/spool/postfix/etc ] || cp /etc/resolv.conf /var/spool/postfix/etc/")


def outside(sender, to, subject, text="hello", more=""):
    """The other server sends a mail to this one. The answer, or "250"."""
    script = f"""
import smtplib
s = smtplib.SMTP({ME!r}, 25, "mx.far.test", timeout=40)
try:
    s.sendmail({sender!r}, [{to!r}], "From: <{sender}>\\r\\nTo: <{to}>\\r\\nSubject: {subject}\\r\\nDate: Tue, 29 Dec 2026 12:00:00 +0000\\r\\nMessage-Id: <{time.time()}@far.test>\\r\\n{more}\\r\\n{text}\\r\\n")
    print("250 taken")
except smtplib.SMTPException as e:
    print(e)
"""
    return sh("ip netns exec out python3 -", data=script)


def send(user, to, subject, sender=None, word=WORD, port=465):
    c = ssl._create_unverified_context()
    s = smtplib.SMTP_SSL("127.0.0.1", 465, context=c, timeout=40) if port == 465 else smtplib.SMTP("127.0.0.1", 587, timeout=40)
    if port == 587:
        s.starttls(context=c)
    s.login(user, word)
    s.sendmail(sender or user, [to], f"From: <{sender or user}>\r\nTo: <{to}>\r\nSubject: {subject}\r\nDate: Tue, 29 Dec 2026 12:00:00 +0000\r\nMessage-Id: <{time.time()}@firma.test>\r\n\r\nhi\r\n")
    s.quit()


def subjects(user, folder="INBOX", word=WORD):
    """What a phone sees."""
    c = imaplib.IMAP4_SSL("127.0.0.1", 993, ssl_context=ssl._create_unverified_context())
    try:
        c.login(user, word)
        if c.select(folder, readonly=True)[0] != "OK":
            return []
        ids = c.search(None, "ALL")[1][0].split()
        return [email.message_from_bytes(c.fetch(i, "(BODY[HEADER.FIELDS (SUBJECT)])")[1][0][1])["Subject"] for i in ids]
    finally:
        c.logout()


def soon(fn, seconds=20):
    end = time.time() + seconds
    while not fn() and time.time() < end:
        time.sleep(0.5)
    return fn()


def may_log_in(user, word=WORD):
    try:
        subjects(user, word=word)
        return True
    except imaplib.IMAP4.error:
        return False


def sink():
    return [open(f, errors="replace").read() for f in sorted(glob.glob("/tmp/sink/*"))]


@test("apt:rspamd")
def a_mail_server():
    world()
    has(do("show mailboxes", fails=True).text, "no mail server yet")
    ui = do("set up a mail server", "firma.test", "", "anita@firma.test", WORD, WORD)
    has(ui.text, "anita@firma.test", "mail.firma.test, port 993", "v=spf1 mx", "v=DKIM1", "reverse DNS")
    for u in ("postfix", "dovecot", "rspamd"):
        eq(sh(f"systemctl is-active {u}"), "active", u)
    has(do("mail server status").text, "takes and sends mail", "mail.firma.test", "Mailboxes")

    # in, out, and never for strangers
    until_works("ss -ltn | grep -q :11332")
    has(outside("ben@far.test", "anita@firma.test", "first"), "250 taken")
    assert soon(lambda: "first" in subjects("anita@firma.test")), sh("journalctl -u postfix@- -n 20 -o cat; journalctl -u dovecot -n 20 -o cat")
    has(outside("ben@far.test", "nobody@firma.test", "x"), "550")
    has(outside("ben@far.test", "carl@other.test", "x"), "Relay access denied")
    has(outside("ben@far.test", "postmaster@firma.test", "for the postmaster"), "250 taken")
    assert soon(lambda: "for the postmaster" in subjects("anita@firma.test"))
    send("anita@firma.test", "ben@far.test", "going out")
    send("anita@firma.test", "ben@far.test", "going out 2", port=587)
    assert soon(lambda: len(sink()) == 2), sh("postqueue -p; journalctl -t postfix/smtp -n 10 -o cat")
    has(sink()[0], "X-To: ben@far.test", "DKIM-Signature:", "d=firma.test", "s=jpp")
    try:
        send("anita@firma.test", "ben@far.test", "fake", sender="boss@firma.test")
        raise AssertionError("anita may send as somebody else")
    except smtplib.SMTPException as e:
        has(str(e), "not owned by user")
    assert soon(lambda: not may_log_in("anita@firma.test", "wrong"), 5)

    # what happened
    has(do("show sent and received mail").text, "ben@far.test", "delivered", "refused")
    has(do("what happened to a mail", "ben@far").text, "delivered", "anita@firma.test")
    has(do("show refused mail").text, "nobody@firma.test", "refused")
    assert re.search(r"anita@firma.test  \d", do("who sends the most mail").text)
    has(do("show the mail that is waiting").text, "waiting")


@test("doveadm")
def mailboxes():
    world()
    do("mailbox.add", "ben", WORD, WORD, "200M")
    assert may_log_in("ben@firma.test")
    has(do("show mailboxes").text, "anita@firma.test", "ben@firma.test", "of 200M")
    undo()
    assert soon(lambda: not may_log_in("ben@firma.test"), 5)
    has(do("add mailbox ben@firma.test", "", "?").text, "password")
    do("change the password of ben@firma.test", WORD, WORD)
    assert may_log_in("ben@firma.test")
    do("mailbox.size", "ben@firma.test", "1M")
    has(outside("a@far.test", "ben@firma.test", "small"), "250 taken")
    big = outside("a@far.test", "ben@firma.test", "big", text="line of text\\r\\n" * 120000)
    has(big, "250 taken")
    assert soon(lambda: "small" in subjects("ben@firma.test") and "big" in subjects("ben@firma.test"))                 # the last one may go over it
    outside("a@far.test", "ben@firma.test", "too much")
    assert soon(lambda: "Quota exceeded" in do("show refused mail").text) and "too much" not in subjects("ben@firma.test")
    do("mailbox.size", "ben@firma.test", "")
    do("lock mailbox ben@firma.test")
    assert soon(lambda: not may_log_in("ben@firma.test"), 5)
    has(outside("a@far.test", "ben@firma.test", "while locked"), "250 taken")
    has(do("show mailboxes").text, "locked")
    do("unlock mailbox ben@firma.test")
    assert may_log_in("ben@firma.test") and soon(lambda: "while locked" in subjects("ben@firma.test"))

    before = len(sink())
    do("away message for ben@firma.test", 'Back on 7 January. "Bye"')
    outside("carl@far.test", "ben@firma.test", "are you there")
    assert soon(lambda: len(sink()) > before), sh("journalctl -u dovecot -n 10 -o cat; postqueue -p")
    has(sink()[-1], "X-To: carl@far.test", 'Back on 7 January. "Bye"')
    do("stop the away message of ben@firma.test")
    before = len(sink())
    outside("dora@far.test", "ben@firma.test", "and now")
    assert soon(lambda: "and now" in subjects("ben@firma.test"))
    time.sleep(1)
    eq(len(sink()), before)


@test("doveadm")
def more_mail_addresses():
    world()
    if not may_log_in("ben@firma.test"):
        do("mailbox.add", "ben", WORD, WORD, "")
    do("add mail address info@firma.test", "ben@firma.test")
    outside("a@far.test", "info@firma.test", "to info")
    assert soon(lambda: "to info" in subjects("ben@firma.test"))
    send("ben@firma.test", "anita@firma.test", "from info", sender="info@firma.test")
    assert soon(lambda: "from info" in subjects("anita@firma.test"))
    has(do("show mail aliases").text, "info@firma.test", "postmaster@firma.test")
    before = len(sink())
    do("mailname.add", "team@firma.test", "Somewhere else", "anita@firma.test, zoe@far.test")
    outside("a@far.test", "team@firma.test", "to the team")
    assert soon(lambda: "to the team" in subjects("anita@firma.test")) and soon(lambda: len(sink()) > before)
    do("mailname.add", "anita@firma.test", "ben@firma.test", "Also to")                  # her mail also to ben
    outside("a@far.test", "anita@firma.test", "for both")
    assert soon(lambda: "for both" in subjects("ben@firma.test")) and "for both" in subjects("anita@firma.test")
    undo()
    do("mailname.rest", "It goes to ben@firma.test")
    outside("a@far.test", "whatever@firma.test", "to nobody")
    assert soon(lambda: "to nobody" in subjects("ben@firma.test"))
    outside("a@far.test", "anita@firma.test", "only hers")
    assert soon(lambda: "only hers" in subjects("anita@firma.test")) and "only hers" not in subjects("ben@firma.test")
    do("mailname.rest", "back to the sender")
    has(outside("a@far.test", "whatever@firma.test", "x"), "550")
    do("remove mail address team@firma.test")
    has(outside("a@far.test", "team@firma.test", "x"), "550")

    do("add mail domain firma2.test", "The same people")
    outside("a@far.test", "ben@firma2.test", "second domain")
    assert soon(lambda: "second domain" in subjects("ben@firma.test"))
    names("mx-host=firma2.test,mail.firma.test,10", "txt-record=firma2.test,v=spf1 mx ~all", "txt-record=_dmarc.firma2.test,v=DMARC1; p=none")
    text = do("mailserver.dns", "firma2.test").text
    has(text, "Who takes the mail   \u2713 right", "(SPF)   \u2713 right", "The signature (DKIM)   missing", "(DMARC)   \u2713 right")
    do("remove mail domain firma2.test")
    has(outside("a@far.test", "ben@firma2.test", "x"), "Relay access denied")


@test("rspamc")
def spam_in_the_mail():
    world()
    write_text("/etc/rspamd/local.d/options.inc", 'gtube_patterns = "all";\n')          # a second magic text: "maybe spam"
    sh("systemctl restart rspamd")
    until_works("ss -ltn | grep -q :11332")
    time.sleep(2)
    gtube = "XJS*C4JDBQADN1.NSBN3*2IDNEN*GTUBE-STANDARD-ANTI-UBE-TEST-EMAIL*C.34X"
    has(outside("evil@far.test", "anita@firma.test", "buy", text=gtube), "55")
    has(outside("evil@far.test", "anita@firma.test", "maybe spam", text="YJS*C4JDBQADN1.NSBN3*2IDNEN*GTUBE-STANDARD-ANTI-UBE-TEST-EMAIL*C.34X"), "250")
    assert soon(lambda: "maybe spam" in subjects("anita@firma.test", "Junk")), sh("journalctl -u rspamd -n 5 -o cat; journalctl -u dovecot -n 5 -o cat")
    do("block mail from pest@far.test")
    until_works("ss -ltn | grep -q :11332")
    time.sleep(2)
    has(outside("pest@far.test", "anita@firma.test", "pest"), "55")
    has(outside("nice@far.test", "anita@firma.test", "nice"), "250")
    do("spam.block", "bad.test")
    do("always allow mail from evil@far.test")
    until_works("ss -ltn | grep -q :11332")
    time.sleep(2)
    has(outside("x@bad.test", "anita@firma.test", "bad"), "55")
    has(sh("rspamc --from evil@far.test --ip 192.168.78.2 symbols", data="From: <evil@far.test>\r\nTo: <anita@firma.test>\r\nSubject: x\r\n\r\nhi\r\n"), "JPP_ALLOW")
    has(do("spam status").text, "pest@far.test", "@bad.test", "evil@far.test", "Refused as spam")
    do("unblock sender pest@far.test")
    until_works("ss -ltn | grep -q :11332")
    time.sleep(2)
    has(outside("pest@far.test", "anita@firma.test", "not a pest"), "250")
    do("make the spam filter stricter", "strict")
    has(sh("rspamadm configdump actions"), "reject = 10")
    undo()


@test(["doveadm", "nginx"])
def webmail():
    world()
    ui = do("install webmail", "webmail.firma.test")
    has(ui.text, "http://webmail.firma.test")
    until_works("curl -s -H 'Host: webmail.firma.test' http://127.0.0.1/ | grep -q _token")
    script = '''
import http.cookiejar, re, urllib.parse, urllib.request
o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def get(path, data=None):
    r = urllib.request.Request("http://127.0.0.1" + path, headers={"Host": "webmail.firma.test"}, data=urllib.parse.urlencode(data).encode() if data else None)
    return o.open(r, timeout=30).read().decode()
page = get("/")
token = re.search(r'name="_token" value="([^"]+)"', page).group(1)
page = get("/?_task=login", {"_token": token, "_task": "login", "_action": "login", "_timezone": "UTC", "_url": "", "_user": "anita@firma.test", "_pass": "''' + WORD + '''"})
print("in" if "_task=logout" in page or "logout" in page and "rcmloginuser" not in page else page[:3000])
'''
    eq(sh("python3 -", data=script), "in")
    has(do("install webmail").text, "is here already")


@test("doveadm")
def mail_server_settings():
    world()
    has(do("mail settings for phones").text, "port 993", "port 587")
    # its certificate from a site
    sh("mkdir -p /etc/ssl/crt && cd /etc/ssl/crt && openssl req -x509 -newkey rsa:2048 -nodes -days 90 -keyout k.pem -out c.pem -subj /CN=mail.firma.test -addext subjectAltName=DNS:mail.firma.test 2>/dev/null")
    if works("systemctl is-active -q nginx"):
        write_text("/etc/nginx/sites-available/crt", "server { listen 8099 ssl; server_name mail.firma.test; ssl_certificate /etc/ssl/crt/c.pem; ssl_certificate_key /etc/ssl/crt/k.pem; }\n")
        sh("ln -sf ../sites-available/crt /etc/nginx/sites-enabled/crt && systemctl reload nginx")
        do("mail server certificate", "The one for mail.firma.test")
        want = sh("openssl x509 -in /etc/ssl/crt/c.pem -noout -fingerprint")
        look = "echo | openssl s_client -connect 127.0.0.1:{} 2>/dev/null | openssl x509 -noout -fingerprint"
        assert soon(lambda: sh(look.format(993)) == want, 5) and soon(lambda: sh(look.format(465)) == want, 5)
        undo()
        assert soon(lambda: sh(look.format(993)) != want, 5)
        sh("rm -f /etc/nginx/sites-*/crt; systemctl reload nginx")
    # through a provider
    before = len(sink())
    do("send mail through a provider", "?Through a provider", "mx.far.test", "25", "")
    send("anita@firma.test", "somebody@third.test", "through the provider")
    assert soon(lambda: len(sink()) > before), sh("postqueue -p")
    has(sink()[-1], "X-To: somebody@third.test")
    has(do("mail server status").text, "through [mx.far.test]:25")
    do("mailserver.relay", "Straight")
    eq(sh("postconf -h relayhost"), "")
    send("anita@firma.test", "somebody@third.test", "cannot arrive")
    has(do("let this server send mail").text, "has its own mail server")

    do("turn off the mail server")
    assert not works("systemctl is-active -q postfix")
    has(do("mail server status").text, "OFF")
    do("turn on the mail server")
    assert may_log_in("anita@firma.test")
    do("mailbox.remove", "ben@firma.test", "Keep") if may_log_in("ben@firma.test") else None
    has(outside("a@far.test", "ben@firma.test", "x"), "550")
    undo()
    assert may_log_in("ben@firma.test")
    do("mailbox.remove", "ben@firma.test", "Delete")
    assert not os.path.exists("/var/mail/jpp/firma.test/ben")

    do("remove the mail server", "Keep")
    assert not works("systemctl is-active -q dovecot") and read_text("/etc/postfix/jpp-domains") is None
    has(do("show mailboxes", fails=True).text, "no mail server yet")
    undo()
    assert soon(lambda: may_log_in("anita@firma.test")) and "first" in subjects("anita@firma.test")
    do("mailserver.remove", "Delete")
    eq(sh("ls -A /var/mail/jpp"), "")
    sh("cat /tmp/resolv.old > /etc/resolv.conf; kill $(cat /tmp/dns.pid)")
