"""The map of area 9: virtual machines, and small Linux systems next to this one (LXC)."""
from .spec_base import job, sub

MACHINES = {
    "num": 9, "name": "Virtual machines",
    "items": "Machines \u00b7 Size and parts \u00b7 Snapshots \u00b7 Installation discs \u00b7 Linux systems",
    "top": ["vm.new", "vm.start", "vm.stop", "vm.console", "vmsnap.make"],
    "subs": [
        sub("Machines", "All \u00b7 Make one \u00b7 Start \u00b7 Stop \u00b7 Its screen", [
            job("vm.list", "All virtual machines", "Running or not", 0, "show virtual machines", "all virtual machines", "list vms", "which virtual machines are running"),
            job("vm.new", "Make a virtual machine", "Debian, or any system from a disc", 1, "create a virtual machine", "new virtual machine {vm}",
                "make a virtual machine called {vm}", "create a vm", "new vm", "add a virtual machine"),
            job("vm.start", "Start one", "", 1, "start a virtual machine", "start virtual machine {vm}", "start vm {vm}", "turn on virtual machine {vm}"),
            job("vm.stop", "Stop one", "Properly, or pull the plug", 1, "stop a virtual machine", "stop virtual machine {vm}", "stop vm {vm}", "shut down virtual machine {vm}",
                "shut down vm {vm}", "turn off virtual machine {vm}"),
            job("vm.restart", "Restart one", "", 1, "restart a virtual machine", "restart virtual machine {vm}", "restart vm {vm}", "reboot virtual machine {vm}", "reboot vm {vm}"),
            job("vm.console", "Its text screen", "Right here in this window", 0, "open the screen of a virtual machine", "text screen of virtual machine {vm}", "console of vm {vm}",
                "log in to virtual machine {vm}", "open vm {vm}"),
            job("vm.vnc", "Its graphical screen", "How to see it on your own computer", 0, "graphical screen of a virtual machine", "graphical screen of virtual machine {vm}",
                "vnc of vm {vm}", "graphical screen of vm {vm}"),
            job("vm.details", "Details of one", "Size, address, disks", 0, "details of virtual machine {vm}", "details of a virtual machine", "address of virtual machine {vm}", "address of vm {vm}"),
        ], [
            job("vm.boot", "Start with the server on or off", "", 1, "start a virtual machine with the server", "start virtual machine {vm} with the server"),
            job("vm.pause", "Pause or go on", "It keeps its memory", 1, "pause a virtual machine", "pause virtual machine {vm}", "resume virtual machine {vm}"),
            job("vm.copy", "Copy one", "A second one, the same", 1, "copy a virtual machine", "clone virtual machine {vm}", "copy vm {vm} to {name}", "copy virtual machine {vm} to {name}"),
            job("vm.rename", "Rename one", "", 1, "rename a virtual machine", "rename virtual machine {vm}", "rename vm {vm} to {name}", "rename virtual machine {vm} to {name}"),
            job("vm.remove", "Delete one", "With its disks", 2, "delete a virtual machine", "delete virtual machine {vm}", "remove vm {vm}", "delete vm {vm}"),
            job("vm.check", "Can this server do it?", "Processor, memory and room", 0, "can this server run virtual machines", "is kvm available"),
        ]),
        sub("Size and parts", "Memory \u00b7 Processors \u00b7 Disks \u00b7 Network", [
            job("vm.size", "Memory and processors", "", 1, "change the memory of a virtual machine", "give virtual machine {vm} more memory", "change the size of virtual machine {vm}",
                "more processors for a virtual machine", "give vm {vm} more memory"),
            job("vm.grow", "Make a disk bigger", "", 1, "make the disk of a virtual machine bigger", "bigger disk for virtual machine {vm}", "bigger disk for vm {vm}"),
            job("vm.disk", "Add a disk", "", 1, "add a disk to a virtual machine", "add a disk to virtual machine {vm}", "add a disk to vm {vm}"),
            job("vm.cd", "Put in or take out a disc", "An .iso file", 1, "put a disc in a virtual machine", "take the disc out of virtual machine {vm}", "put a disc in virtual machine {vm}"),
            job("vm.net", "Which network it uses", "Behind this server, or in your own network", 1, "change the network of a virtual machine", "change the network of virtual machine {vm}"),
        ]),
        sub("Snapshots", "Make \u00b7 Go back \u00b7 All", [
            job("vmsnap.list", "All machine snapshots", "What you can go back to", 0, "snapshots of virtual machines", "show vm snapshots", "snapshots of virtual machine {vm}"),
            job("vmsnap.make", "Snapshot a machine", "To go back to later", 1, "make a snapshot of a virtual machine", "snapshot virtual machine {vm}", "take a snapshot of vm {vm}",
                "take a snapshot of virtual machine {vm}"),
            job("vmsnap.back", "Put a machine back", "What came later is lost", 1, "go back to a snapshot of a virtual machine", "put virtual machine {vm} back to a snapshot"),
            job("vmsnap.remove", "Delete a machine's snapshot", "The machine stays as it is", 1, "delete a snapshot of a virtual machine", "delete a snapshot of virtual machine {vm}"),
        ]),
        sub("Installation discs", "All \u00b7 Download one", [
            job("iso.list", "All discs", "The .iso files on this server", 0, "installation discs", "show iso files", "list iso files"),
            job("iso.get", "Download a disc", "From a web address", 1, "download an installation disc", "download iso {url}", "get an iso file"),
            job("iso.remove", "Delete a disc", "", 1, "delete an iso file", "delete an installation disc"),
        ]),
        sub("Linux systems", "Small and quick (LXC) \u00b7 Make \u00b7 Go inside", [
            job("lxc.list", "All Linux systems", "Running or not", 0, "show linux systems", "list lxc containers", "all lxc systems"),
            job("lxc.new", "Make a Linux system", "Debian, Ubuntu and others", 1, "make a linux system", "create an lxc container", "new linux system {lxc}", "new lxc container {lxc}"),
            job("lxc.start", "Start one", "", 1, "start a linux system", "start linux system {lxc}", "start lxc {lxc}"),
            job("lxc.stop", "Stop one", "", 1, "stop a linux system", "stop linux system {lxc}", "stop lxc {lxc}"),
            job("lxc.shell", "Go inside", "Type exit to come back", 0, "go inside a linux system", "go inside linux system {lxc}", "open linux system {lxc}", "shell in lxc {lxc}"),
            job("lxc.details", "Details of one", "Address, memory, room", 0, "details of a linux system", "details of linux system {lxc}", "address of linux system {lxc}"),
            job("lxc.copy", "Copy one", "", 1, "copy a linux system", "copy linux system {lxc} to {name}"),
            job("lxc.remove", "Delete one", "With everything in it", 2, "delete a linux system", "delete linux system {lxc}", "delete lxc {lxc}"),
        ], [
            job("lxc.boot", "Start with the server on or off", "", 1, "start a linux system with the server", "start linux system {lxc} with the server"),
            job("lxc.limit", "Most memory it may use", "", 1, "limit the memory of a linux system", "limit the memory of linux system {lxc}"),
        ]),
    ],
    "more": [],
}
