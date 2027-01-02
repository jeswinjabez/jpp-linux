"""{name of a real test: (area, [jobs it does], file)}, read out of the source of the tests."""
import ast, collections, glob, json, re, sys
from where import HERE, WORK
sys.path.insert(0, HERE + "/../../src")
from jpp import match, spec
T = HERE + "/../"
found = {}
def job_of(text):
    if text in spec.JOBS:
        return text
    if " " not in text:
        return None
    u = match.understand(text)
    if u:
        return u[0][1]
    m = match.match(text)[0]
    return m[0][1] if m and m[0][0] > 0.9 and m[0][1] in spec.JOBS else None
for path in sorted(glob.glob(T + "areas_*.py")) + [T + "menus_test.py", T + "menus_deep.py"]:
    for node in ast.parse(open(path).read()).body:
        if not isinstance(node, ast.FunctionDef) or not node.decorator_list:
            continue
        jobs, menus = [], []
        for c in ast.walk(node):
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.args:
                first = c.args[0]
                if c.func.id in ("do", "open_") and isinstance(first, ast.Constant) and isinstance(first.value, str):
                    j = job_of(first.value)
                    if j and j in spec.JOBS and j not in jobs:
                        jobs.append(j)
                if c.func.id == "pick" and len(c.args) > 1 and isinstance(c.args[1], ast.Constant):
                    menus.append(str(c.args[1].value))
        where = collections.Counter(match.find_label(j)[1] for j in jobs)
        everything = [spec.JOBS[j]["label"] for j in jobs]
        found[("menus:" if "menus" in path else "areas:") + node.name] = (where.most_common(1)[0][0] if where else "", [spec.JOBS[j]["label"] for j in jobs], path.split("/")[-1], list(dict.fromkeys(menus)), (ast.get_docstring(node) or "").split("\n")[0])
json.dump(found, open(WORK + "/groups.json", "w"), indent=1)
print(len(found), sum(1 for v in found.values() if not v[1] and not v[3]))
print([k for k, v in found.items() if not v[1] and not v[3]])
for k in list(found)[:12]: print(k, found[k])
