# Testing j++ 0.2.1 in the UTM Debian VM

1. Download jpp_0.2.1_all.deb to your Mac (Downloads folder).
2. In the Debian VM, install SSH and find its address:
   sudo apt install openssh-server
   ip -br addr          (look for an address like 192.168.64.5)
   If sudo says you're not allowed, run: su -   then   apt install sudo && usermod -aG sudo YOURNAME
   then log out and back in.
3. On the Mac, in Terminal:
   scp ~/Downloads/jpp_0.2.1_all.deb YOURNAME@192.168.64.5:~
4. In the VM:
   sudo apt install ./jpp_0.2.1_all.deb
5. Run: j++
6. Things to try:
   - In PuTTY, j++ first asks which corners look right. Type theme to change it later.
   - 8 then 1: Upkeep > Services. Arrows move, Enter opens, Esc goes back.
   - The same with the number pad
   - Capital A and Enter (everything in the chosen area), /logs and Enter (search), Tab (suggestions)
   - restrat ssh            (typo is fixed, ssh restarts)
   - what is filling the disk
   - serv                   (partial word: numbered list)
   - install nginx, then: add a site, test a site
   - turn a site on or off, then: undo
   - ls -la                 (Linux command, runs as typed)
   - rm -r /tmp/test        (asks you to type yes)
   - sudo systemctl stop nginx, then type fix and press Enter
   - capital L and Enter for the Linux shell, then type j++ to come back
   - help, search, mouse off, exit
   New in 0.2.0:
   - The boxes on the home screen show counts after a few seconds
   - what's wrong              (checks the whole server)
   - What's wrong? with a mistake in a settings file. Restart nginx once in j++ first, so
     it has a copy that works. Then, as a test, put a mistake in it and ask:
       echo oops | sudo tee -a /etc/nginx/nginx.conf
       sudo systemctl restart nginx
       nginx won't start
     It shows the line and offers the last copy that worked.
   - Paste an error message, like: touch: cannot touch '/srv/x': Permission denied
   - create a report           (one file in ~/jpp-reports)
   - open the folder /tmp      (Ctrl+C or Ctrl+X on a file, open another folder, Ctrl+V, then undo)
   - lock                      (look-only mode: ls still runs, touch x asks for the password)
     unlock opens it for 5 minutes. Security > More > Look-only mode turns it off.
   - sudo ufw deny 22          (refused)
   - sudo deluser YOURNAME sudo   (refused when you're the only admin)
7. Optional, open j++ at every login:
   sudo mkdir -p /etc/jpp && sudo touch /etc/jpp/autostart     (sudo rm /etc/jpp/autostart turns it off)
8. Remove it: sudo apt remove jpp      (sudo apt purge jpp also removes /etc/jpp)

History and undo data: ~/.local/share/jpp/   Settings: ~/.config/jpp/settings.json
Rebuild the .deb from source: sh build.sh  (needs dpkg-deb)
