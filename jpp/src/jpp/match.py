"""Plain-English matching for j++.

Decides whether a line is a Linux command, a description of something broken
or a plain-English request, and turns requests into a ranked list of actions.
Handles synonyms, small typos, partial words and "not" (which runs nothing).
"""
import difflib
import re
import shlex
import shutil

from . import spec

STOP_WORDS = {"a", "an", "the", "my", "me", "please", "is", "are", "to", "for",
              "of", "on", "in", "it", "this", "that", "i", "want", "can", "you",
              "do", "does", "from", "all", "and", "now", "up"}

_CANON = {}
for head, words in spec.SYNONYMS.items():
    for w in words:
        _CANON.setdefault(w, head)

_VOCAB = set()
for _phrases in spec.PHRASES.values():
    for _p in _phrases:
        _VOCAB.update(re.findall(r"[a-z0-9']+", _p.lower()))
for _words in spec.SYNONYMS.values():
    _VOCAB.update(_words)
for _area in spec.AREAS:
    _VOCAB.update(re.findall(r"[a-z0-9']+", _area["name"].lower()))
    for _s in _area["subs"]:
        _VOCAB.update(re.findall(r"[a-z0-9']+", _s["name"].lower()))
_VOCAB = sorted(w for w in _VOCAB if len(w) > 2)


def words(text):
    text = text.lower().replace("\u2019", "'")
    text = text.replace("turn off", "turnoff").replace("turn on", "turnon")
    return re.findall(r"[a-z0-9'.\-]+", text)


def fix_typo(word):
    """Return (word, fixed) where fixed says a typo was corrected."""
    if len(word) <= 2 or word in _CANON or word in _VOCAB or word in STOP_WORDS:
        return word, False
    if any(ch.isdigit() for ch in word) or "." in word or len(word) < 5:
        return word, False
    if any(v.startswith(word) for v in _VOCAB):
        return word, False
    close = difflib.get_close_matches(word, _VOCAB + list(_CANON), n=1, cutoff=0.8)
    if close:
        return close[0], True
    return word, False


# "called anita", "named shop"
NAMED = re.compile(r"\b(?:called|named)\s+(\S+)", re.I)
PATH = re.compile(r"(?<!\S)~?/\S*")
NAME_LIKE = re.compile(r"\d|\w[.@]\w")


def canon(word):
    return _CANON.get(word, word)


def key_words(text):
    """Meaningful words, typo-fixed and reduced to their head synonym.

    In "a user called anita" or "ping google.com" the name says nothing about what to
    do, so it is left out."""
    text = NAMED.sub(" ", text)
    out, fixes = [], []
    found = [w for w in words(PATH.sub(" ", text)) if w not in STOP_WORDS]
    # google.com, shop-01 and 80 are names too, unless there is nothing else to go by.
    for w in [w for w in found if not NAME_LIKE.search(w)] or found:
        fw, fixed = fix_typo(w)
        if fixed:
            fixes.append((w, fw))
        w2 = canon(fw)
        if w2.endswith("s") and canon(w2[:-1]) != w2[:-1]:
            w2 = canon(w2[:-1])
        out.append(w2)
    return out, fixes


def has_negation(text):
    ws = words(text)
    return any(w in ("not", "don't", "dont", "never", "no") for w in ws)


def _score(query_words, phrase):
    pw, _ = key_words(phrase)
    if not pw:
        return 0.0
    qset, pset = set(query_words), set(pw)
    common = qset & pset
    if not common:
        # partial words: "serv" matches "service"
        part = [q for q in qset if len(q) >= 3 and any(p.startswith(q) for p in pset)]
        if not part:
            return 0.0
        return 0.35 * len(part) / max(len(pset), 1)
    covered = len(common) / len(pset)
    precision = len(common) / len(qset)
    return 0.6 * covered + 0.4 * precision


STUBS = {}
for _a in spec.AREAS:
    for _s in _a["subs"]:
        for _o in _s["options"] + _s["more"]:
            if _o["action"] is None:
                STUBS[f"stub:{_a['name']}/{_s['name']}/{_o['label']}"] = (_o, _a["name"], _s["name"])


# Screens can be asked for by name. A screen with nothing on it yet also answers to its
# own example, so the example never leads somewhere else.
SCREENS = {}
for _a in spec.AREAS:
    SCREENS[f"go:{_a['name']}"] = (_a, None, [_a["name"]])
    for _s in _a["subs"]:
        SCREENS[f"go:{_a['name']}/{_s['name']}"] = (
            _a, _s, [_s["name"]] + ([] if _s["options"] else [_s["example"]]))


def find_label(action_id):
    if action_id in STUBS:
        o, area, sub = STUBS[action_id]
        return o["label"] + " (soon)", area, sub
    for area in spec.AREAS:
        for s in area["subs"]:
            for o in s["options"] + s["more"]:
                if o["action"] == action_id:
                    return o["label"], area["name"], s["name"]
        for o in area["more"]:
            if o["action"] == action_id:
                return o["label"], area["name"], "More"
    return action_id, "", ""


def match(text, limit=6):
    """Return (results, fixes). results is a list of (score, action_id, label, where)."""
    qw, fixes = key_words(text)
    if not qw:
        return [], fixes
    scored = []
    for action_id, phrases in spec.PHRASES.items():
        best = max(_score(qw, p) for p in phrases)
        if any(key_words(p)[0] == qw for p in phrases):
            best += 0.2
        if best > 0:
            label, area, sub = find_label(action_id)
            where = f"{area} \u203a {sub}" if area else ""
            scored.append((best, action_id, label, where))
    for stub_id, (o, area, sub) in STUBS.items():
        sc = _score(qw, o["label"]) * 0.9
        if sc > 0.3:
            scored.append((sc, stub_id, o["label"] + " (soon)", f"{area} \u203a {sub}"))
    for go_id, (area, sub, phrases) in SCREENS.items():
        if any(key_words(p)[0] == qw for p in phrases):
            # Just under a full match, so an action with the same words comes first.
            scored.append((1.05, go_id, f"Open {(sub or area)['name']}", area["name"]))
    scored.sort(key=lambda r: -r[0])
    return scored[:limit], fixes


# Words that are hardly ever the name of the thing meant. They are only skipped when
# another word is left, so a service that is really called "backup" still works.
FILLER = {"add", "create", "new", "make", "give", "take", "let", "open", "close", "find", "share", "zip", "unzip",
          "back", "backup", "download", "upload", "reset", "restore", "rename", "move", "copy", "cut", "paste",
          "turn", "put", "set", "change", "edit", "check", "test", "look", "need", "help", "how", "why", "when",
          "with", "at", "into", "folder", "file", "files", "database", "databases", "app", "apps", "container",
          "containers", "image", "key", "password", "login", "access", "admin", "group", "today", "yesterday",
          "before", "after", "every", "night", "called", "named", "has", "keeps", "won't", "can't", "cannot",
          "doesn't", "isn't", "not", "no", "working", "broken", "down", "server", "using", "point", "here", "there"}


def _names(text):
    """The words of a sentence as typed, without quotes, end marks and a final 's."""
    out = []
    for w in re.findall(r"[^\s\"\u201c\u201d]+", text.replace("\u2019", "'")):
        w = w.strip("'`,;!?()").rstrip(".:")
        out.append(w[:-2] if w.lower().endswith("'s") and w.lower() not in ("what's", "who's") else w)
    return [w for w in out if w]


def extract_target(text, action_id):
    """Pull a name out of the sentence, like the service in 'restart nginx'."""
    m = NAMED.search(text)
    if m:
        return _names(m.group(1))[0] if _names(m.group(1)) else None
    names = _names(re.sub(r"\b(turn)\s+(on|off)\b", " ", text, flags=re.I))
    path = next((w for w in names if w.startswith(("/", "~/")) or w == "~"), None)
    if path:
        return path
    skip = set(STOP_WORDS)
    for phrases in spec.PHRASES.get(action_id, []):
        skip.update(words(phrases))
    if action_id in STUBS:
        o, area, sub = STUBS[action_id]
        skip.update(words(f"{o['label']} {area} {sub}"))
    for head, syn in spec.SYNONYMS.items():
        skip.update(syn)
    rest = [w for w in names if w.lower() not in skip and fix_typo(w.lower())[0] not in skip]
    if len(rest) > 1 or action_id in STUBS:
        rest = [w for w in rest if w.lower() not in FILLER]
    return rest[0] if rest else None


# ---------- something is broken ----------

_BROKEN = re.compile(
    r"\b(?:(?:is|are|was)\s+(?:not|down|broken|dead|full|stuck|slow|failing|crashing|unreachable)"
    r"|(?:isn't|isnt|won't|wont|doesn't|doesnt|can't|cant|cannot|couldn't|didn't|not|never|stopped|no longer)\s+"
    r"(?:\w+\s+)?(?:work|start|load|open|connect|respond|resolv|reach|run|boot|updat|install|log|writ|sav|find)\w*"
    r"|no\s+(?:space|room|internet|network|connection|dns|memory|answer|response)"
    r"|keeps?\s+(?:crashing|stopping|failing|restarting|dying)"
    r"|(?:has\s+)?(?:crashed|failed)$)", re.I)
# Error texts people paste in.
_ERROR_TEXT = re.compile(
    r"permission denied|address already in use|port \S+ (?:is )?(?:already )?in use|no space left|disk (?:is )?full"
    r"|out of memory|temporary failure in name resolution|could not resolve|connection refused|no such file"
    r"|read-only file system|too many open files|could not get lock|dpkg was interrupted|unmet dependencies"
    r"|start request repeated|certificate has expired|bad gateway|status=\d+/|\[emerg\]|\berror:", re.I)
_WHATS_WRONG = re.compile(r"^(?:what(?:'s|s| is)\s+(?:wrong|broken)|why (?:is|does|did|won't|can't|doesn't|isn't))\b", re.I)
_SAYS = {"is", "isn't", "isnt", "are", "won't", "wont", "doesn't", "doesnt", "can't", "cant", "cannot", "keeps",
         "not", "has", "says", "crashed", "failed", "stopped", "gives", "shows", "was"}
_QUOTERS = {"echo", "printf", "grep", "egrep", "fgrep", "man", "journalctl", "git", "mail", "write", "say"}


def is_trouble(line):
    """Is this somebody describing a problem ("nginx won't start") or pasting an error?"""
    line = line.replace("\u2019", "'").strip()
    tokens = line.lower().split()
    if not tokens or tokens[0] in _QUOTERS or tokens[0] in ("never", "don't", "dont"):
        return False
    if _WHATS_WRONG.search(line):
        return True
    command = shutil.which(tokens[0]) is not None
    if command and tokens[1:2] and tokens[1] not in _SAYS and not tokens[0].endswith(":"):
        return False
    return bool(_ERROR_TEXT.search(line) or _BROKEN.search(line)) and len(tokens) > 1


# ---------- Linux or English? ----------

BUILTINS = {"cd", "export", "echo", "source", ".", "alias", "unset", "set", "pwd", "type",
            "ulimit", "umask", "jobs", "fg", "bg", "wait", "read", "printf", "[", "true",
            "false", "exec", "sudo", "for", "while", "if", "command", "eval", "time"}
# Linux commands that are also plain English words.
ENGLISH = {"install", "find", "who", "last", "top", "free", "test", "time", "date", "users",
           "groups", "kill", "host", "ping", "watch", "sort", "yes", "more", "less", "look",
           "see", "mail", "write", "show", "check", "stop", "start", "restart", "list",
           "what", "which", "open", "run", "clean", "update", "add", "remove", "turn", "share",
           "lock", "unlock", "change", "move", "copy", "rename", "help", "history", "undo"}
# These are nearly always meant as commands ("make install"), so only a real sentence
# ("make anita an admin") counts as English.
MOSTLY_LINUX = {"make", "reset", "zip", "unzip", "split", "join", "cut", "paste", "compress", "file",
                "link", "at", "batch", "stat", "locate", "service", "passwd"}
_ARTICLES = {"a", "an", "the", "my", "me", "our", "please", "called", "named"}
_STRONG_SHELL = re.compile(r"[|><;`]|&&|\$\(")


def is_linux(line):
    """Should this line go to Linux as typed? Real commands do, unless the command is
    also an English word and the rest of the line reads like a sentence."""
    line = line.replace("\u2019", "'")
    try:
        tokens = shlex.split(line)
    except ValueError:
        # An apostrophe inside a word ("anita's") is English: no shell could run the line.
        if re.search(r"\w'\w", line) and not _STRONG_SHELL.search(line):
            return False
        tokens = line.split()
    if not tokens:
        return False
    first = tokens[0]
    strong = bool(_STRONG_SHELL.search(line))
    if re.match(r"[A-Za-z_]\w*=", first):
        return True
    known = first in BUILTINS or first.startswith(("./", "/", "~/")) or shutil.which(first) is not None or \
        shutil.which(first, path="/usr/local/sbin:/usr/sbin:/sbin") is not None
    if not known:
        return strong and not is_trouble(line)
    if first in ENGLISH | MOSTLY_LINUX and len(tokens) >= 2 and not strong and \
            not any(t.startswith("-") for t in tokens[1:]):
        if any(t.lower() in _ARTICLES for t in tokens[1:]) or re.search(r"\w's\b", line):
            return False
        if first == "kill" and all(re.fullmatch(r"%?\d+", t) for t in tokens[1:]):
            return True
        results, _ = match(line)
        if first in ENGLISH and results and results[0][0] >= 0.6:
            return False
    return True
