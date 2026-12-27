# Testing j++ 0.1.0 in the UTM Debian VM

1. Download jpp_0.1.0_all.deb to your Mac (Downloads folder).
2. In the Debian VM, install SSH and find its address:
   sudo apt install openssh-server
   ip -br addr          (look for an address like 192.168.64.5)
   If sudo says you're not allowed, run: su -   then   apt install sudo && usermod -aG sudo YOURNAME
   then log out and back in.
3. On the Mac, in Terminal:
   scp ~/Downloads/jpp_0.1.0_all.deb YOURNAME@192.168.64.5:~
4. In the VM:
   sudo apt install ./jpp_0.1.0_all.deb
5. Run: j++
6. Things to try:
   - 8 then 1: Upkeep > Services. Arrows move, Enter opens, Left or Esc goes back.
   - restrat ssh            (typo is fixed, ssh restarts)
   - what is filling the disk
   - serv                   (partial word: numbered list)
   - install nginx, then: add a site, test a site
   - turn a site on or off, then: undo
   - ls -la                 (Linux command, runs as typed)
   - rm -r /tmp/test        (asks you to type yes)
   - sudo systemctl stop nginx, then press Up and Enter on the red status bar for fixes
   - capital L and Enter for the Linux shell, then type j++ to come back
   - help, search, mouse off, exit
7. Optional, open j++ at every login:
   sudo mkdir -p /etc/jpp && sudo touch /etc/jpp/autostart     (sudo rm /etc/jpp/autostart turns it off)
8. Remove it: sudo apt remove jpp      (sudo apt purge jpp also removes /etc/jpp)

History and undo data: ~/.local/share/jpp/   Settings: ~/.config/jpp/settings.json
Rebuild the .deb from source: sh build.sh  (needs dpkg-deb)
