"""The QA case of every job. Run it after every new job: it writes JOBS.md.

    python3 jobs.py

A new job needs a check that does it for real: in ../areas_*.py, ../menus_*.py or gaps/*.py. Without one, this program
says so and writes nothing, and the unit tests (../test_qa.py) fail. So no feature can come without its QA case.
"""
import ast
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = os.path.dirname(HERE)
LIST = os.path.join(HERE, "JOBS.md")

# Opened, looked at and left by mouse and keys at every check, but no program here does them and compares the result yet.
# Take a job out of this list when it has its check. Never add one.
NOT_YET = """
admin.can alerts.mute apache.add apache.edit apache.https apache.list apache.php apache.remove apache.toggle apps.state backup.copies backup.delete
backup.export backup.size backup.unfile ban.longer ban.why boot.password browser.open compose.restart db.advice db.blockers db.charts db.fromother
db.growth db.memory db.persecond db.tofar db.took db.whomay db.why dbaudit.show dbfiles.remove dblook.deadlocks dblook.encrypted dblook.failed
dblook.hit dblook.often dblook.transactions dbset.files dbtable.check disks.format disks.fsck disks.swaptoggle domains.site fw.edit fw.log fw.words
groups.folders groups.rename https.one https.sites images.apps keys.finger keys.whose kube.shell logs.around mail.clear mail.retry mongo.open
net.cardip net.dropdns net.owner otherdb.console printer.default proc.about redis.clients redis.live redis.save report.daily roles.about roles.who
sec.address server.restarts services.check shares.change sitelogs.today sitelogs.visitor sys.sync sys.syncnow sys.uptime text.follow updates.files
updates.one updates.removesource updates.service updates.testsource usb.allow vm.console volumes.apps volumes.size whole.remove
""".split()

# Done by the right mouse button, where the menu has another word for it than the job itself.
IN_MENUS = """
admin.one alerts.test apps.live apps.shell domains.lookup files.details jobs.result ldap.refresh logs.live net.speed net.testdns perm.readonly perm.run
proc.find sec.person sitelogs.live sites.folder sites.test updates.secwait
""".split()

LINE = re.compile(r"(?m)^- `([a-z0-9_.]+)` (.*?): (done for real|opened only)(.*)$")


def listed():
    """{job: done for real?} as JOBS.md says it."""
    with open(LIST) as f:
        return {job: how == "done for real" for job, _, how, _ in LINE.findall(f.read())}


def places():
    """{job: where it is done}, found in the sources of the checks."""
    from jpp import match, spec
    label = {}
    for job, o in spec.JOBS.items():
        label.setdefault(o["label"], []).append(job)

    def jobs(text):
        if text in spec.JOBS:
            return [text]
        if text in label:
            return label[text]
        if " " not in text or len(text) > 90 or "\n" in text or re.search(r"[|$<>=;]|^(systemctl|docker|grep|cat|echo|ls|apt|test|id|getent|ip|curl|rm|cp|mv|mkdir|chmod|chown|touch|nginx|mysql|psql|kubectl|virsh|/)\b", text):
            return []
        sure = match.understand(text)
        if not sure:
            sure = match.match(text)[0]
            sure = sure if sure and match.sure(sure) else []
        return [sure[0][1]] if sure and sure[0][1] in spec.JOBS else []

    out, named = {}, {}            # started there, or named in a list that is gone through
    for path in sorted(glob.glob(f"{TESTS}/areas_*.py") + glob.glob(f"{TESTS}/menus_*.py") + glob.glob(f"{HERE}/gaps/*.py") + glob.glob(f"{HERE}/s_*.py")):
        with open(path) as f:
            tree = ast.parse(f.read())
        for part in tree.body:
            where = os.path.relpath(path, TESTS) + (f", {part.name}" if isinstance(part, ast.FunctionDef) else "")
            started = {id(k) for c in ast.walk(part) if isinstance(c, ast.Call) and getattr(c.func, "id", "") in ("do", "open_", "pick", "ck", "thing") for a in c.args[:2] for k in ast.walk(a)}
            for k in ast.walk(part):
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    for job in jobs(k.value):
                        (out if id(k) in started else named).setdefault(job, where)
    for job, where in named.items():
        out.setdefault(job, where)
    for job in IN_MENUS:
        out.setdefault(job, "menus_test.py")
    for job in spec.JOBS:
        if job.startswith("dbset."):                # it takes every setting that there is
            out.setdefault(job, "qa/gaps/database_settings.py")
    return out


def main():
    sys.path.insert(0, os.path.join(TESTS, "..", "src"))
    from jpp import spec
    found, before = places(), listed() if os.path.exists(LIST) else {}
    new = [j for j in spec.JOBS if j not in found and j not in NOT_YET and not before.get(j)]
    if new:
        sys.exit("These jobs have no check that does them for real. Write one first, in areas_*.py or gaps/*.py:\n  " + "\n  ".join(f"{j}  ({spec.JOBS[j]['label']})" for j in new))
    real = [j for j in spec.JOBS if j not in NOT_YET]
    lines = ["# The QA case of every job", "",
             f"j++ has {len(spec.JOBS)} jobs. At every check, each one is opened by mouse and by keys, answered, and left with Esc. {len(real)} are also done for real: a program does the job, and looks with "
             f"ordinary Linux commands whether the result is right. For {len(spec.JOBS) - len(real)} that check is still missing: they are marked \"opened only\".", "",
             "`jobs.py` writes this list. A new job without a check makes the unit tests fail."]
    seen = set()
    for area in spec.AREAS:
        rows = []
        for a, _, o in spec.every():
            job = o["action"]
            if a is area and job not in seen:
                seen.add(job)
                rows.append(f"- `{job}` {spec.JOBS[job]['label']}: " + ("opened only" if job in NOT_YET else "done for real" + (f" ({found[job]})" if job in found else "")))
        if rows:
            lines += ["", f"## {area['name']}", ""] + rows
    with open(LIST, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"{len(spec.JOBS)} jobs, {len(real)} done for real, {len(spec.JOBS) - len(real)} opened only")


if __name__ == "__main__":
    main()
