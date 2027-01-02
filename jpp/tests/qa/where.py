"""Where the test servers are. Everything can be set with variables of the same name, with QA_ in front."""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ.get("QA_WORK", "/tmp/jpp-qa")                     # results, and the package: jpp.deb
DEB = os.environ.get("QA_DEB", WORK + "/jpp.deb")
PROXY = os.environ.get("QA_PROXY", "")                              # only for a network that needs one, like http://172.17.0.1:3128
CA = os.environ.get("QA_CA", "")                                    # the authority of that network, when it has one of its own
SECOND = os.environ.get("QA_SECOND", "172.17.0.10")                 # h2, as h1 reaches it
BIG = os.environ.get("QA_BIG", "172.17.0.1")                        # a whole virtual machine with Debian 13, as h1 reaches it
BIG_PORT = int(os.environ.get("QA_BIG_PORT", "2502"))
BIG_LOGIN = os.environ.get("QA_BIG_LOGIN", "jo")                    # may use sudo without a password
BIG_SSH = os.environ.get("QA_BIG_SSH", f"ssh -p {BIG_PORT} {BIG_LOGIN}@{BIG}")      # the same machine, from here
VERSION = re.search(r"(?m)^Version: (.+)$", open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../packaging/DEBIAN/control")).read()).group(1)        # the one under test
