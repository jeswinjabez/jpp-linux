# Testing j++ 0.3.0 in a Debian virtual machine

1. Copy the file to the virtual machine. On your own computer:

       scp ~/Downloads/jpp_0.3.0_all.deb YOURNAME@192.168.64.5:~

   `ip -br addr` in the virtual machine shows its address. No remote login yet? `sudo apt install openssh-server`.
   If sudo says you're not allowed: `su -`, then `apt install sudo && usermod -aG sudo YOURNAME`, and log out and in.
2. Log in with PuTTY and install it:

       sudo apt install ./jpp_0.3.0_all.deb
       j++

3. In PuTTY, j++ first asks which corners look right. Type `theme` to change it later.

Make a snapshot of the virtual machine first. Then you can try everything and go back.

## The first look

- Click a box: it opens. Esc, Backspace, the left arrow in the first column, and `back` go one level up. `exit` leaves j++.
- `A` and Enter: everything j++ can do. Type a word to find something, Enter starts it.
- `?` explains the screen you are on, also in the file list.
- Open an area: the line above the input box has ready-made questions for that area. Tab or a click fills one in.
- `L` and Enter: the Linux shell. `j++` or `exit` comes back to where you were.

## Things to try, area by area

Type these as they are. j++ asks for the rest, and shows what will happen before you say yes. After each one, `undo` takes it back.

- **Websites:** `install nginx`, `add a website`, `test a site`, `show a back soon page`, `delete a site`
- **Databases:** `install a database`, `create a database`, `back up all databases`, `restore a database`
- **Shared files:** `/tmp` (opens the folder), then Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+R (rename), Del (trash). `folder size`, `share a folder`, `who can open /srv`
- **Users:** `add a user called anita`, `create a group`, `give anita the role operator`, `add a login key`
- **Containers:** `install docker`, `start a new app`, `show my apps`, `logs of an app`
- **Networking:** `show network cards`, `set a fixed ip address` (if you don't say "keep it" within 3 minutes, the old address comes back), `add a server`, `run uptime on all servers`
- **Security:** `turn on the firewall`, `open port 443`, `protect against break-ins`, `who changed what`, `check my security`
- **Upkeep:** `make a backup every night`, `run a command every day`, `take a snapshot`, `warn me when the disk is full`, `install updates every night`, `recent errors`

## Things that must be refused, or asked twice

- `sudo ufw deny 22` (it would lock you out): refused
- `sudo deluser YOURNAME sudo`, when you're the only admin: refused
- `rm -r /tmp/test`: asks you to type yes
- `don't restart ssh`: runs nothing
- `read only mode`, then `touch x`: asks for the admin password. `unlock for 15 minutes` changes how long it stays open.

## When something is broken

    echo oops | sudo tee -a /etc/nginx/nginx.conf
    sudo systemctl restart nginx

Then type `nginx won't start` in j++. It shows the line and offers the last copy that worked (it has one after nginx was restarted in j++ once). `what's wrong` checks the whole server, and `create a report` puts the logs in one file.

## What was tested, and where

Every job in the eight areas was opened by a test program that answers its questions, and nearly all that change something were really carried out, checked with ordinary Linux commands, and undone again.

| Where | What |
|---|---|
| Ubuntu 24.04, in a container | All areas for real: nginx, MariaDB, PostgreSQL, Redis, Docker, Samba, NFS, firewall, fail2ban, certificates (with Let's Encrypt's own test server), LDAP, mail, backups, 27 kinds of trouble that j++ repairs |
| Ubuntu 24.04, virtual machine | What needs a whole machine: network address, new and bigger disks, swap, snapshots, connecting a Windows share, clock and language, all updates, restart and shut down |
| Debian 13, in a container | The screens and every job without crashes, users, roles, files, services, scheduled jobs. **Not** the jobs that install software: the test machine couldn't reach Debian's servers |
| Network address | Netplan, Debian's `/etc/network/interfaces` (with dhclient and dhcpcd) and NetworkManager |
| Company login | Active Directory with a Samba domain controller, and OpenLDAP |
| Screens | PuTTY for Linux at 80 x 24 and larger, with keys and mouse |

Not tested, so please look at these first:

- Debian 13 with real packages: installing nginx, MariaDB, Docker, the firewall and so on from Debian's own servers
- PuTTY on Windows, and an ARM (arm64) machine
- The real Let's Encrypt with a real domain, and a Microsoft domain controller
- Slack, Teams and mail providers for alerts: only a stand-in on the same machine

## Tests for developers

    cd tests && python3 -m unittest                                       quick, changes nothing
    sudo JPP_BREAK_THIS_MACHINE=yes python3 areas_test.py                  does the jobs of every area for real
    sudo JPP_BREAK_THIS_MACHINE=yes python3 machine_test.py                breaks things and lets j++ repair them

The last two are only for a machine you throw away afterwards. Tests for programs that aren't there are skipped. A few need something extra, and are skipped without it:

- `JPP_DISK=/dev/vdb`: an empty disk. `JPP_ADDRESS=ADDRESS/24,ADDRESS/24,GATEWAY`: two free addresses. `JPP_RESTART=yes`: may install all updates. These work only on a whole (virtual) machine.
- `JPP_AD=Administrator:PASSWORD`: a machine that can find the domain `firm.test`.
- `/opt/pebble/pebble` and `/opt/pebble/pebble-challtestsrv`: Let's Encrypt's test server, for free certificates.
- `python3 robot.py look` opens every job and never says yes. `python3 robot.py esc` presses Esc everywhere.

History and undo data: `~/.local/share/jpp/`. Settings: `~/.config/jpp/settings.json`.
Rebuild the .deb: `sh build.sh` (needs dpkg-deb). Remove j++: `sudo apt remove jpp`.
