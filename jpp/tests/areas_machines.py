"""The jobs of the area Virtual machines, for real. Needs a small disk image with a Linux that starts quickly, like
CirrOS, in /root/cirros.img, else these tests are left out."""
import os
import re
import time

from really import do, eq, has, read_text, sh, test, undo, until_works, works

IMAGE, ROOM = "/root/cirros.img", "/var/lib/libvirt/images"
V = "virsh -c qemu:///system "


def state(name):
    return sh(V + f"domstate {name}", ok=False).strip()


def awake(name):
    """Wait until its login shows on the text screen, so that it listens."""
    until_works(f"[ -n \"$({V} domifaddr {name} | grep ipv4)\" ]", 240 * int(os.environ.get("SLOWER", 1)))      # a machine in a machine
    if "SLOWER" in os.environ:                                    # it has an address long before it listens to the power button
        was, calm = -99, 0
        for _ in range(120):
            now = int(re.search(r"cpu.time=(\d+)", sh(f"{V} domstats {name} --cpu-total"))[1]) / 1e9
            calm = calm + 1 if now - was < 2 else 0
            if calm == 3:
                break
            was = now
            time.sleep(10)


def no_machines(*names):
    for n in names:
        sh(f"{V} destroy {n}; {V} undefine {n} --nvram --snapshots-metadata; rm -f {ROOM}/{n}.qcow2 {ROOM}/{n}-2.qcow2", ok=False)


@test("virt-install")
def a_virtual_machine():
    if not os.path.exists(IMAGE):
        print("   (no /root/cirros.img, so this is left out)")
        return
    no_machines("web2", "web3", "web4")
    has(do("can this server run virtual machines").text, "Memory:", "Processors:")
    ui = do("new virtual machine web2", "disk image", IMAGE, "0.25", "1", "1", "?Behind this server", "No")
    has(ui.text, "web2 is on")
    eq(state("web2"), "running")
    has(do("show virtual machines").text, "web2", "running", "256 MB", "1 processor")
    awake("web2")
    has(do("details of virtual machine web2").text, "192.168.122.", "Disk", f"{ROOM}/web2.qcow2", "behind this server", "1.1 GB")
    has(do("graphical screen of virtual machine web2").text, "localhost:59", "Tunnels", "ssh -L 59")
    do("snapshot virtual machine web2", "first")
    has(do("snapshots of virtual machine web2").text, "first", "while it was running")
    has(do("rename vm web2 to web4", fails=True).text, "web2 is running", "works when it is off")
    do("shut down virtual machine web2", "properly")
    eq(state("web2"), "shut off")
    undo()
    eq(state("web2"), "running")
    do("pause virtual machine web2")
    eq(state("web2"), "paused")
    do("resume virtual machine web2")
    eq(state("web2"), "running")
    do("restart vm web2", "At once")
    eq(state("web2"), "running")
    do("stop vm web2", "Pull the plug")
    eq(state("web2"), "shut off")
    has(do("stop vm web2").text, "off already")
    do("give virtual machine web2 more memory", "0.5", "2")
    has(sh(V + "dominfo web2"), "524288 KiB")
    assert re.search(r"CPU\(s\): +2", sh(V + "dominfo web2")), sh(V + "dominfo web2")
    undo()
    has(sh(V + "dominfo web2"), "262144 KiB")
    do("start virtual machine web2 with the server")
    has(sh(V + "dominfo web2"), "Autostart:      enable")
    undo()
    has(sh(V + "dominfo web2"), "Autostart:      disable")
    do("copy vm web2 to web3")
    assert os.path.exists(f"{ROOM}/web3.qcow2") and state("web3") == "shut off"
    do("rename vm web3 to web4")
    eq(state("web4"), "shut off")
    do("bigger disk for vm web4", "3")
    has(sh(f"qemu-img info -U {ROOM}/web3.qcow2"), "3 GiB")
    do("add a disk to vm web4", "1")
    has(sh(V + "domblklist web4"), "web4-2.qcow2")
    undo()
    assert "web4-2" not in sh(V + "domblklist web4") and not os.path.exists(f"{ROOM}/web4-2.qcow2")
    do("start vm web4")
    eq(state("web4"), "running")
    do("add a disk to vm web4", "1")
    has(sh(V + "domblklist web4"), "web4-2.qcow2")
    do("delete virtual machine web4", "Delete them too")
    assert state("web4") != "running" and not os.path.exists(f"{ROOM}/web3.qcow2") and not os.path.exists(f"{ROOM}/web4-2.qcow2")
    do("bigger disk for vm web2", "2")
    do("put virtual machine web2 back to a snapshot", "Forget it")
    eq(state("web2"), "running")
    do("delete a snapshot of virtual machine web2")
    has(do("snapshots of virtual machine web2").text, "no snapshots")
    do("stop vm web2", "Pull the plug")
    do("bigger disk for vm web2", "4")
    do("delete vm web2", "Keep the files")
    assert os.path.exists(f"{ROOM}/web2.qcow2")
    has(do("show virtual machines").text, "no virtual machines")
    no_machines("web2", "web3", "web4")


@test("virt-install")
def discs_for_virtual_machines():
    if not os.path.exists(IMAGE):
        return
    no_machines("web2")
    sh(f"mkdir -p /tmp/iso && echo hi > /tmp/iso/readme && genisoimage -quiet -o {ROOM}/little.iso /tmp/iso && cp {ROOM}/little.iso {ROOM}/other.iso")
    has(do("show iso files").text, "little.iso", ROOM)
    do("new virtual machine web2", "installation disc", "little.iso", "0.25", "1", "1", "?Behind this server", "Yes")
    eq(state("web2"), "running")
    has(sh(V + "domblklist web2 --details"), "little.iso")
    has(sh(V + "dominfo web2"), "Autostart:      enable")
    has(do("delete an iso file", "little.iso", fails=True).text, "still in web2")
    do("put a disc in virtual machine web2", "other.iso")
    has(sh(V + "domblklist web2 --details"), "other.iso")
    do("take the disc out of virtual machine web2", "Take out other.iso")
    assert "other.iso" not in sh(V + "domblklist web2 --details")
    undo()
    has(sh(V + "domblklist web2 --details"), "other.iso")
    do("delete virtual machine web2", "Delete them too")
    assert os.path.exists(f"{ROOM}/other.iso") and not os.path.exists(f"{ROOM}/web2.qcow2")
    do("delete an iso file", "other.iso")
    do("delete an iso file", "little.iso")
    assert not os.path.exists(f"{ROOM}/little.iso")


@test("lxc-create")
def a_small_linux_system():
    if not works("ip link show lxcbr0") and not works("systemctl start lxc-net"):
        print("   (LXC can't work here, so this is left out)")
        return
    sh("lxc-destroy -f -n test1; lxc-destroy -f -n test2", ok=False)
    ui = do("new linux system test1", "Debian 13", "No")
    has(ui.text, "test1 is on")
    until_works("lxc-info -n test1 -iH | grep -q 10.0.3", 60)
    has(do("show linux systems").text, "test1", "running", "Debian 13", "10.0.3.")
    has(sh("lxc-attach -n test1 -- cat /etc/os-release"), "trixie")
    has(do("details of linux system test1").text, "Memory", "no limit", "/var/lib/lxc/test1/rootfs")
    do("limit the memory of linux system test1", "200M")
    limits = os.path.exists("/sys/fs/cgroup/cgroup.controllers")          # else an old kind of kernel settings
    if limits:
        eq(sh("lxc-cgroup -n test1 memory.max"), str(200 * 1024 * 1024))
    has(read_text("/var/lib/lxc/test1/config"), "lxc.cgroup2.memory.max = 200M")
    undo()
    if limits:
        eq(sh("lxc-cgroup -n test1 memory.max"), "max")
    do("start linux system test1 with the server")
    has(read_text("/var/lib/lxc/test1/config"), "lxc.start.auto = 1")
    has(do("copy linux system test1 to test2", fails=True).text, "test1 is running")
    do("stop linux system test1")
    has(sh("lxc-info -n test1 -sH"), "STOPPED")
    do("copy linux system test1 to test2")
    do("start linux system test2")
    has(sh("lxc-info -n test2 -sH"), "RUNNING")
    do("delete linux system test2")
    assert not os.path.exists("/var/lib/lxc/test2")
    do("start linux system test1")
    do("go inside linux system test1")
    do("delete linux system test1")
    has(do("show linux systems").text, "no small Linux systems")
