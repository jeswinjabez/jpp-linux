import os
import tempfile
import unittest

import helpers  # noqa: F401
from jpp import guard


class Facts(guard.Facts):
    def __init__(self, admins=("jo",), ufw=None, client=None, ports=(22,), iptables=(), numbered=""):
        self._admins, self._ufw, self.client_ip = set(admins), ufw, client
        self.ssh_ports, self._ipt, self._num = frozenset(ports), list(iptables), numbered

    def admins(self):
        return self._admins

    def client_card(self):
        return self.card

    card = None

    def ufw_rules(self):
        return self._ufw

    def ufw_numbered(self, number):
        return self._num

    def iptables_input(self):
        return self._ipt


class Danger(unittest.TestCase):
    def test_what_the_server_needs(self):
        for line in ["sudo rm /etc/passwd", "sudo mv /etc/fstab /tmp", "rm -f /usr/bin/python3", "sudo unlink /etc/ssh/sshd_config", "sudo rm /var/lib/dpkg/status", "sudo rm /boot/vmlinuz"]:
            self.assertTrue(guard.danger(line), line)
        for line in ["rm notes.txt", "rm /tmp/x", "mv a /usr/local/bin/a", "sudo mv jq /usr/bin/", "rm /usr/local/bin/jq", "rm /etc/nginx/sites-available/shop", "sudo rm /etc/cron.d/job",
                     "rm /home/jo/x", "rm /var/log/old.log"]:
            self.assertIsNone(guard.danger(line), line)

    def test_asks(self):
        for line in ["rm -r x", "rm -fr x", "sudo rm -rf /srv/x", "rm --recursive x", "cd /tmp && rm -r x",
                     "find / -name x -delete", "find . -exec rm {} \\;", "ls | xargs rm", "bash -c 'rm -r x'",
                     "echo $(rm -r x)", 'echo "$(rm -r x)"', "sudo -u root rm -r x", "mkfs.ext4 /dev/sdb1",
                     "dd if=a of=/dev/sda", "echo hi > /dev/sda", "echo hi | sudo tee /dev/sda", "wipefs -a /dev/sdb",
                     "shred f", "userdel -r bob", "deluser --remove-home bob", "crontab -r", "docker volume prune",
                     "docker system prune -a", "mysql -e 'DROP DATABASE shop'", "dropdb shop", "redis-cli FLUSHALL",
                     "rsync -a --delete a/ b/", "sudo chmod -R 777 /", "env X=1 rm -r x", "nohup rm -r x &",
                     "if true; then rm -r x; fi", "timeout 5 rm -r x", "LANG=C rm -r x"]:
            self.assertTrue(guard.danger(line), line)

    def test_runs_as_typed(self):
        for line in ["rm x", "grep 'rm -r' notes.txt", "echo 'rm -rf /'", "ls -la", "cat /dev/sda1.txt", "find . -name rm",
                     "dd if=/dev/zero of=file bs=1M count=1", "dd if=a of=/dev/null", "mysql -e 'show databases'",
                     "userdel bob", "crontab -l", "docker ps", "chmod -R 755 /srv/shop", "git commit -m 'rm -r'",
                     "echo it's", "ls 2>/dev/null", "rsync -an --delete a/ b/"]:
            self.assertIsNone(guard.danger(line), line)

    def test_truncate_only_for_existing_files(self):
        with tempfile.NamedTemporaryFile() as f:
            self.assertTrue(guard.danger(f"truncate -s 0 {f.name}"))
            self.assertIsNone(guard.danger(f"truncate -s +1M {f.name}"))
        self.assertIsNone(guard.danger("truncate -s 1G /nowhere/new.img"))


class LockOut(unittest.TestCase):
    def refused(self, line, facts=None):
        v = guard.lockout(line, facts or Facts())
        return bool(v) and v[0] == guard.REFUSE

    def test_refuses_blocking_ssh(self):
        inside = Facts(client="10.66.0.2")
        for card, line, says in [("eth0", "sudo ufw delete allow in on vpn0", False), ("vpn0", "sudo ufw delete allow in on vpn0", True), (None, "sudo ufw delete allow in on vpn0", True),
                                 ("eth0", "sudo ufw deny in on eth0", True), ("eth0", "sudo ufw deny in on lxcbr0", False), ("vpn0", "sudo ufw deny in on vpn0 to any port 80", False)]:
            inside.card = card
            self.assertEqual(bool(guard.lockout(line, inside)), says, (card, line))
        for line in ["ufw deny 22", "sudo ufw deny 22/tcp", "sudo ufw deny ssh", "sudo ufw reject OpenSSH",
                     "sudo ufw deny 20:25/tcp", "sudo ufw deny proto tcp from any to any port 22",
                     "sudo ufw deny from any", "sudo ufw insert 1 deny 22", "sudo ufw delete allow 22/tcp",
                     "sudo ufw --force delete allow ssh", "ls; sudo ufw deny 22", "sudo sh -c 'ufw deny 22'",
                     "sudo iptables -A INPUT -p tcp --dport 22 -j DROP", "sudo iptables -I INPUT 1 -j DROP",
                     "sudo iptables -P INPUT DROP", "sudo iptables -A INPUT -p tcp -m multiport --dports 80,22 -j REJECT",
                     "sudo iptables -D INPUT -p tcp --dport 22 -j ACCEPT",
                     "sudo nft add rule inet filter input tcp dport 22 drop",
                     "sudo nft 'add rule inet filter input tcp dport { 22, 80 } drop'",
                     "sudo firewall-cmd --remove-service=ssh", "sudo firewall-cmd --permanent --remove-port=22/tcp"]:
            self.assertTrue(self.refused(line), line)

    def test_allows_other_firewall_work(self):
        for line in ["sudo ufw allow 22", "sudo ufw deny 80", "sudo ufw deny out 22", "sudo ufw limit ssh",
                     "sudo ufw deny from 203.0.113.9", "sudo ufw deny from 203.0.113.9 to any port 22",
                     "sudo ufw delete deny 22", "sudo ufw status", "sudo ufw disable", "echo ufw deny 22",
                     "sudo iptables -A INPUT -p tcp --dport 80 -j DROP", "sudo iptables -A OUTPUT -p tcp --dport 22 -j DROP",
                     "sudo iptables -A INPUT -s 203.0.113.9 -j DROP", "sudo iptables -L"]:
            self.assertIsNone(guard.lockout(line, Facts()), line)

    def test_enable_needs_an_ssh_rule(self):
        self.assertTrue(self.refused("sudo ufw enable", Facts(ufw=[])))
        self.assertTrue(self.refused("sudo ufw enable", Facts(ufw=None)))
        self.assertTrue(self.refused("sudo ufw enable", Facts(ufw=["ufw allow 80/tcp"])))
        self.assertTrue(self.refused("sudo ufw default deny incoming", Facts(ufw=[])))
        for rule in ["ufw allow 22/tcp", "ufw allow OpenSSH", "ufw limit 22/tcp",
                     "ufw allow from 10.0.0.0/8 to any port 22 proto tcp"]:
            self.assertFalse(self.refused("sudo ufw enable", Facts(ufw=[rule])), rule)

    def test_numbered_rules_and_other_ports(self):
        row = "[ 1] 22/tcp                     ALLOW IN    Anywhere"
        self.assertTrue(self.refused("sudo ufw delete 1", Facts(numbered=row)))
        self.assertFalse(self.refused("sudo ufw delete 1", Facts(numbered=row.replace("22", "80"))))
        self.assertTrue(self.refused("sudo ufw deny 2222", Facts(ports=(22, 2222))))

    def test_blocking_your_own_address(self):
        here = Facts(client="203.0.113.9")
        self.assertTrue(self.refused("sudo ufw deny from 203.0.113.0/24", here))
        self.assertTrue(self.refused("sudo iptables -A INPUT -s 203.0.113.9 -j DROP", here))

    def test_drop_all_is_fine_once_ssh_is_let_in(self):
        ok = Facts(iptables=["-P INPUT ACCEPT", "-A INPUT -p tcp -m tcp --dport 22 -j ACCEPT"])
        self.assertFalse(self.refused("sudo iptables -P INPUT DROP", ok))
        self.assertFalse(self.refused("sudo iptables -A INPUT -j DROP", ok))
        self.assertTrue(self.refused("sudo iptables -I INPUT -j DROP", ok))

    def test_last_admin(self):
        for line in ["sudo deluser jo", "sudo deluser jo sudo", "sudo userdel jo", "sudo userdel -r jo",
                     "sudo gpasswd -d jo sudo", "sudo usermod -G www-data jo", "sudo usermod -L jo",
                     "sudo usermod -rG sudo jo", "sudo passwd -l jo", "sudo usermod -s /usr/sbin/nologin jo",
                     "sudo chage -E 0 jo", "sudo groupdel sudo", "sudo delgroup sudo", "sudo gpasswd -M bob sudo"]:
            self.assertTrue(self.refused(line), line)
        for line in ["sudo deluser bob", "sudo deluser jo www-data", "sudo usermod -aG docker jo", "sudo passwd jo",
                     "sudo usermod -G sudo,docker jo", "sudo usermod -s /bin/zsh jo", "sudo adduser bob"]:
            self.assertFalse(self.refused(line), line)

    def test_one_of_two_admins_may_go_but_not_both(self):
        two = Facts(admins=("jo", "bob"))
        self.assertFalse(self.refused("sudo deluser jo", two))
        self.assertTrue(self.refused("sudo deluser jo; sudo deluser bob", two))
        self.assertTrue(self.refused("sudo passwd -l root", Facts(admins=())))

    def test_turning_ssh_off(self):
        self.assertEqual(guard.lockout("sudo systemctl stop ssh", Facts())[0], guard.ASK)
        self.assertTrue(self.refused("sudo systemctl disable --now ssh.socket", Facts(client="10.0.0.2")))
        self.assertTrue(self.refused("sudo apt remove openssh-server", Facts(client="10.0.0.2")))
        self.assertIsNone(guard.lockout("sudo systemctl restart ssh", Facts(client="10.0.0.2")))


class ReadOnly(unittest.TestCase):
    def test_looking(self):
        for line in ["ls -la", "cat /etc/passwd | grep root", "sudo journalctl -u ssh", "systemctl status nginx",
                     "systemctl --failed", "ip -br addr", "ip route", "df -h 2>/dev/null", "find / -name x", "date",
                     "date +%s", "apt list --upgradable", "dpkg -l", "ufw status", "nginx -t", "ps aux 2>&1 | head",
                     "docker ps", "less /var/log/syslog", "ss -tulpn", "crontab -l", "hostname -I", "timedatectl",
                     "journalctl -f", "top -s", "passwd -S jo", "sudo -l"]:
            self.assertTrue(guard.read_only(line), line)

    def test_changing_or_unknown(self):
        for line in ["touch x", "ls > x", "ls >> x", "cat a | tee b", "systemctl restart nginx", "find . -delete",
                     "find . -exec touch {} ;", "sed -i s/a/b/ x", "awk 1 x", "sort -o a b", "date -s 1", "hostname x",
                     "ip link set eth0 down", "ip addr add 1.1.1.1 dev eth0", "journalctl --vacuum-size=1M", "bash",
                     "sudo -i", "vi x", "top", "python3 -c 1", "./ls", "/tmp/ls", "PAGER=x man ls", "env ls=1 touch x",
                     "echo $(touch x)", "ls; touch x", "ls && touch x", "curl x", "apt update", "ufw allow 22", "ss -K",
                     "docker rm x", "mount /dev/sdb1 /mnt", "sudo less /etc/shadow", "man -P sh ls", "sort --compress-program=x y",
                     "", "echo 'x", "timedatectl set-ntp true", "crontab x", "passwd jo", "passwd"]:
            self.assertFalse(guard.read_only(line), line)


class Shell(unittest.TestCase):
    def test_quotes_and_operators(self):
        words = [c.argv for c in guard.parse("""a 'b c' "d;e" f\\ g; h|i >out 2>&1 # note""")]
        self.assertEqual(words, [["a", "b c", "d;e", "f g"], ["h"], ["i"]])

    def test_never_hangs_or_crashes(self):
        for line in ["(((", ")))", "$(", "`", "'", '"', "|||", ">", "sudo", "env", "xargs", "find -exec", "a=1", "timeout",
                     "bash -c", "bash -c 'bash -c \"rm -r x\"'", "eval", "\\", "{ ls; }", "usermod", "ufw", "ufw insert",
                     "iptables -A", "gpasswd", "passwd -l", "truncate", "chmod -R", "ip", "sudo " * 30 + "ls"]:
            guard.danger(line), guard.lockout(line, Facts()), guard.read_only(line)


if __name__ == "__main__":
    os.umask(0o022)
    unittest.main()
