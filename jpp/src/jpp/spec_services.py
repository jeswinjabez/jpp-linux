"""The map of area 10: what this server does for other computers in the network."""
from .spec_base import job, sub

SERVICES = {
    "num": 10, "name": "Local network",
    "items": "VPN \u00b7 Addresses (DHCP) \u00b7 Names (DNS) \u00b7 Internet sharing \u00b7 Web proxy \u00b7 Time",
    "top": ["vpn.add", "vpn.status", "forward.add", "dhcp.status", "names.add"],
    "subs": [
        sub("VPN", "Set up \u00b7 Add a laptop or phone \u00b7 Who's connected", [
            job("vpn.status", "Who's connected", "And how much they used", 0, "vpn status", "who is connected to the vpn", "show the vpn", "show vpn devices", "is the vpn running"),
            job("vpn.setup", "Set up a VPN", "A safe way in from everywhere", 1, "set up a vpn", "install a vpn", "make a vpn", "set up wireguard", "install wireguard", "set up openvpn", "install openvpn"),
            job("vpn.add", "Add a laptop or phone", "With a code to scan", 1, "add a device to the vpn", "add {device} to the vpn", "add a laptop to the vpn", "add a phone to the vpn",
                "vpn for {device}", "give {device} vpn access"),
            job("vpn.show", "Show the settings of a device", "The code or the file again", 0, "vpn settings of {device}", "show the vpn code", "show the vpn settings of a device", "vpn qr code"),
            job("vpn.drop", "Remove a device", "It can't get in any more", 1, "remove a device from the vpn", "remove {device} from the vpn", "block {device} from the vpn"),
            job("vpn.toggle", "Turn the VPN on or off", "", 1, "turn off the vpn", "turn on the vpn", "stop the vpn", "start the vpn", "restart the vpn"),
            job("vpn.join", "Connect this server to a VPN", "With a file you got", 1, "connect this server to a vpn", "connect to a vpn", "join a vpn", "use vpn file {path}"),
            job("vpn.leave", "Disconnect from a VPN", "", 1, "disconnect from a vpn", "leave the vpn"),
        ], [
            job("vpn.reach", "What VPN devices may reach", "Only this server, the network, or everything", 1, "what may vpn devices reach", "change what the vpn can reach"),
            job("vpn.remove", "Remove the VPN", "All devices lose it", 1, "remove the vpn", "delete the vpn"),
        ]),
        sub("Addresses (DHCP)", "Set up \u00b7 Who has which \u00b7 Always the same", [
            job("dhcp.status", "Who has which address", "", 0, "who has which address", "show dhcp addresses", "dhcp status", "show dhcp leases", "which computers are in my network"),
            job("dhcp.setup", "Give out addresses", "This server becomes the DHCP server", 1, "set up a dhcp server", "give out addresses", "install a dhcp server", "make this a dhcp server"),
            job("dhcp.fixed", "Always the same address", "For a printer or a server", 1, "always give a device the same address", "fixed address for a device", "reserve an address", "reserve address {ip}"),
            job("dhcp.unfix", "Stop a fixed address", "", 1, "stop a reserved address", "remove a reserved address"),
            job("dhcp.look", "Look for DHCP servers", "Is there another one?", 0, "look for dhcp servers", "is there another dhcp server", "find dhcp servers"),
            job("dhcp.off", "Stop giving out addresses", "", 1, "stop the dhcp server", "turn off the dhcp server", "stop giving out addresses", "remove the dhcp server"),
        ]),
        sub("Names (DNS)", "Set up \u00b7 Own names \u00b7 Block a website", [
            job("names.list", "Own names and blocked ones", "", 0, "show own dns names", "show blocked websites", "dns server status", "show names of the dns server"),
            job("names.setup", "Answer names for the network", "This server becomes the DNS server", 1, "set up a dns server", "install a dns server", "make this a dns server"),
            job("names.add", "Add a name", "Like printer.home", 1, "add a dns name", "add name {host} for {ip}", "add dns record {host} for {ip}", "add a dns record"),
            job("names.drop", "Remove a name", "", 1, "remove a dns name", "remove dns name {host}", "remove a dns record", "remove dns record {host}"),
            job("names.block", "Block a website", "For everybody who asks this server", 1, "block a website", "block website {domain}", "block the site {domain}", "block domain {domain}"),
            job("names.unblock", "Allow a blocked website", "", 1, "unblock a website", "unblock website {domain}", "unblock domain {domain}"),
            job("names.ask", "Which DNS servers it asks", "", 1, "which dns servers does the dns server ask", "change upstream dns servers"),
            job("names.off", "Stop answering names", "", 1, "stop the dns server", "turn off the dns server", "remove the dns server"),
        ]),
        sub("Internet sharing", "Share \u00b7 Send a port on \u00b7 All", [
            job("router.status", "What is shared and sent on", "", 0, "show forwarded ports", "show port forwarding", "router status", "is the internet shared"),
            job("router.share", "Share the internet", "This server becomes the router", 1, "share the internet connection", "share the internet", "make this server a router", "turn on nat"),
            job("router.stop", "Stop sharing the internet", "", 1, "stop sharing the internet", "turn off nat"),
            job("forward.add", "Send a port to another computer", "Port forwarding", 1, "forward a port", "forward port {port} to {ip}", "port forwarding",
                "forward a port to another computer"),
            job("forward.remove", "Stop sending a port on", "", 1, "stop forwarding a port", "stop forwarding port {port}", "remove a port forward"),
        ]),
        sub("Web proxy", "Set up \u00b7 Block a site \u00b7 Who visits what", [
            job("proxy.status", "Status", "Who may use it, and how to", 0, "proxy status", "show the web proxy", "is the proxy running"),
            job("proxy.setup", "Set up a web proxy", "Others browse through this server", 1, "set up a web proxy", "set up a proxy", "install a proxy", "install squid"),
            job("proxy.block", "Block a site in the proxy", "", 1, "block a site in the proxy", "block {domain} in the proxy"),
            job("proxy.unblock", "Allow a blocked site", "", 1, "allow a site in the proxy", "allow {domain} in the proxy", "unblock {domain} in the proxy"),
            job("proxy.log", "Who visits what", "The last visits", 0, "who visits what through the proxy", "proxy log", "show the proxy log"),
            job("proxy.top", "Most visited sites", "", 0, "most visited sites in the proxy"),
            job("proxy.toggle", "Turn it on or off", "", 1, "turn off the proxy", "turn on the proxy", "stop the proxy", "start the proxy"),
            job("proxy.remove", "Remove the web proxy", "", 1, "remove the proxy", "remove the web proxy"),
        ]),
        sub("Time", "Give others the right time", [
            job("clock.setup", "Give others the time", "This server becomes the time server", 1, "start a time server", "set up a time server", "set up an ntp server", "install a time server"),
            job("clock.who", "Who asks for the time", "", 0, "who uses the time server", "time server clients"),
            job("clock.off", "Stop giving the time", "", 1, "stop the time server", "turn off the time server", "remove the time server"),
        ]),
    ],
    "more": [],
}
