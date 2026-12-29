"""The map of area 12: long-term monitoring, and the logs of other servers."""
from .spec_base import job, sub

MONITOR = {
    "num": 12, "name": "Monitoring",
    "items": "Graphs over months \u00b7 Other servers \u00b7 Websites \u00b7 Devices \u00b7 Their logs",
    "top": ["graph.show", "graph.all", "monitored.uptime", "monitored.server", "loghost.search"],
    "subs": [
        sub("Graphs", "One server \u00b7 All servers \u00b7 In the browser", [
            job("graph.show", "How busy a server was", "Processor, memory, disk, network", 0, "show graphs", "show a graph of the processor", "how busy was the server last month", "how busy was {server}", "graphs of the last year", "graphs over months", "show graphs of the last month", "graphs of the last week", "graphs of the last day"),
            job("graph.all", "All servers next to each other", "Now, and the most of a week", 0, "how busy are all servers", "compare my servers", "which server is the busiest"),
            job("graph.grafana", "Graphs in the browser", "Grafana", 1, "install grafana", "show graphs in the browser", "set up grafana", "make a dashboard"),
            job("monitor.setup", "Set up monitoring", "Measures from then on", 1, "set up monitoring", "install prometheus", "set up prometheus", "measure this server for a long time"),
            job("monitor.status", "Status of the monitoring", "", 0, "monitoring status", "is the monitoring running", "status of prometheus"),
        ], [
            job("monitor.keep", "How long the numbers are kept", "", 1, "how long are the numbers kept", "keep the measurements for a year", "change how long graphs go back"),
            job("graph.nografana", "Remove Grafana", "", 2, "remove grafana", "uninstall grafana"),
            job("monitor.remove", "Remove the monitoring", "The numbers can stay", 1, "remove the monitoring", "stop measuring", "uninstall prometheus"),
        ]),
        sub("Servers and websites", "What is watched \u00b7 Add \u00b7 How often reachable", [
            job("monitored.list", "Everything that is watched", "Does it answer?", 0, "show what is watched", "list monitored servers", "which websites are monitored"),
            job("monitored.server", "Watch other servers", "From your list of servers", 1, "watch another server", "monitor another server", "monitor {server}", "watch server {server} too", "monitor all my servers"),
            job("monitored.web", "Watch a website", "Does it answer, and how fast", 1, "monitor a website", "watch a website for a long time", "monitor website {url}", "monitor {url}"),
            job("monitored.uptime", "How often they could be reached", "1 day to 1 year", 0, "uptime of my websites", "how often was a website reachable", "how often were my servers reachable", "availability of my servers"),
            job("monitored.speed", "How fast a website answered", "", 0, "how fast is my website", "how fast did a website answer", "response time of a website"),
            job("monitored.remove", "Stop watching something", "", 1, "stop watching a server", "stop monitoring {server}", "stop monitoring {url}", "stop watching a website"),
        ]),
        sub("Routers and switches", "Traffic of each port, over SNMP", [
            job("monitored.ports", "Traffic of a device", "Its busiest ports", 0, "traffic of a device", "traffic of a switch", "how busy is the router", "show the ports of a switch"),
            job("monitored.device", "Watch a router or switch", "Or another device with SNMP", 1, "watch a router or switch", "monitor a router", "monitor a switch", "add an snmp device", "watch a device with snmp"),
        ]),
        sub("Logs of other servers", "Read \u00b7 Search in all \u00b7 Add", [
            job("loghost.list", "Which logs come in", "", 0, "logs of other servers", "which servers send their logs", "show collected logs"),
            job("loghost.show", "The logs of another server", "The last 600 lines", 0, "show the logs of a server", "logs of server {server}", "read the logs of another server"),
            job("loghost.search", "Search in all logs", "Of all servers at once", 0, "search in all logs", "search the logs of all servers for {text}", "find {text} in the logs of all servers"),
            job("loghost.setup", "Collect logs here", "One place for all", 1, "collect the logs of other servers", "collect logs from my servers", "make this a log server", "set up a syslog server"),
            job("loghost.send", "Send the logs of a server here", "From your list of servers", 1, "send the logs of a server here", "collect the logs of {server}", "send the logs of all my servers here"),
            job("loghost.device", "Take the logs of a device", "A router, or another server", 1, "take the logs of a device", "take the logs of a router", "take logs from {ip}"),
        ], [
            job("loghost.me", "Send this server's logs elsewhere", "To another log server", 1, "send the logs of this server to another one", "send my logs to {ip}", "forward the logs to another server", "stop sending the logs of this server"),
            job("loghost.keep", "How long they are kept", "", 1, "how long are the logs of other servers kept", "keep the collected logs for {n} days"),
            job("loghost.stop", "Take no logs from a server any more", "", 1, "take no logs from a server any more", "stop collecting the logs of {server}"),
            job("loghost.off", "Stop collecting logs", "", 1, "stop collecting logs", "remove the log server"),
        ]),
    ],
    "more": [],
}
