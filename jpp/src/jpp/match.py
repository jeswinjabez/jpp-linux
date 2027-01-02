"""Plain-English matching for j++.

Decides whether a line is a Linux command, a description of something broken
or a plain-English request, and turns requests into a ranked list of actions.
Handles synonyms, small typos, partial words and "not" (which runs nothing).
"""
import difflib
import functools
import math
import os
import pwd
import re
import shlex
import shutil

from . import spec, system

STOP_WORDS = {"a", "an", "the", "my", "me", "our", "please", "is", "are", "to", "for", "of", "on", "in", "it", "this", "that",
              "i", "want", "can", "you", "do", "does", "from", "all", "and", "now", "up", "called", "named", "with", "at",
              "by", "as", "be", "how", "am", "was", "there", "some", "into", "s", "its", "here", "every", "again", "still"}

_CANON = {}
for head, words_ in spec.SYNONYMS.items():
    for w in words_:
        _CANON.setdefault(w, head)

# Two words that mean one thing.
JOINED = [(re.compile(r"\bturn(?:ed)? off\b|\bswitch off\b"), "turnoff"), (re.compile(r"\bturn(?:ed)? on\b|\bswitch on\b"), "turnon"),
          (re.compile(r"\bturn (\S+(?: \S+){0,3}) off$"), r"turnoff \1"), (re.compile(r"\bturn (\S+(?: \S+){0,3}) on$"), r"turnon \1"),
          (re.compile(r"\blog(?:ging)? in\b"), "login"), (re.compile(r"\blog(?:ging)? out\b"), "logout"),
          (re.compile(r"\blogged in\b"), "loggedin"), (re.compile(r"\bback(?:ing)? up\b"), "backup"),
          (re.compile(r"\bset(?:ting)? up\b"), "setup"), (re.compile(r"\bshut down\b"), "shutdown"),
          (re.compile(r"\bget rid of\b"), "remove"), (re.compile(r"\bput back\b"), "restore"),
          (re.compile(r"\bback[- ]up\b"), "backup"), (re.compile(r"\bwho's\b"), "who is"), (re.compile(r"\bwhat's\b"), "what is"),
          (re.compile(r"\b(?:[Ww]i ?[Ff]i|[Ww][Ll][Aa][Nn])\b"), "wi-fi"), (re.compile(r"\blook up\b"), "lookup"), (re.compile(r"\btimezone\b"), "time zone"),
          (re.compile(r"\b(?:disk )?space (?:is )?left\b"), "free space")]
POLITE = re.compile(r"^(?:(?:hi|hey|hello|ok|okay|so|and|then|please|pls|kindly|can you|could you|would you|will you|can i|could i|"
                    r"i want to|i want you to|i'd like to|i would like to|i need to|we need to|i have to|how do i|how can i|how to|"
                    r"how do you|help me to|help me|let's|just|now|i want|i need|give me|show me how to)[ ,]+)+(?=\S)", re.I)


ASKED = re.compile(r"^(?:hi|hey|hello|ok|okay|please|pls|kindly|can you|could you|would you|will you|i want to|i want you to|i'd like to|i would like to|i need to|"
                   r"how do i|how can i|how to|help me to|help me|show me|give me|open)[ ,]+(?=\S)")


def forms(text):
    """What was typed in small letters and without the marks at the end, and then without the polite words before it, one after the
    other. The name of a job can start with such a word itself, like "Can this server do it?"."""
    low = " ".join(text.replace("\u2019", "'").lower().split()).rstrip(" .!?\u2026")
    out = [low]
    while ASKED.match(out[-1]):
        out.append(ASKED.sub("", out[-1]))
    return out


def tidy(text):
    """The sentence without politeness, with words that belong together joined."""
    text = text.replace("\u2019", "'").strip().rstrip("?!. ")
    text = POLITE.sub("", text) or text
    for pattern, word in JOINED:
        text = pattern.sub(word, text)
    return text


def words(text):
    return re.findall(r"[a-z0-9'.\-]+", tidy(text.lower()))


# ---------- sentences with names in them ----------

_NAME = r"[A-Za-z0-9_][A-Za-z0-9_.@\\-]*"
SLOTS = {
    "person": r"[A-Za-z_][A-Za-z0-9_.@\\-]*", "port": r"\d{1,5}(?:[:-]\d{1,5})?(?:/(?:tcp|udp))?|website|web|https?|ssh|mysql|mail|dns",
    "ip": r"\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?|[0-9a-fA-F]*:[0-9a-fA-F:]+(?:/\d{1,3})?", "path": r"~?/\S*|~|\.{1,2}/\S*|[\w-]+\.\w{1,5}",
    "to": r"\S+", "domain": r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+", "url": r"https?://\S+|[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+\S*",
    "host": r"[A-Za-z0-9][A-Za-z0-9.:-]*", "package": r"[a-z0-9][a-z0-9+.-]+", "image": r"[a-z0-9][a-z0-9._/-]*(?::[\w.-]+)?",
    "role": r"(?:admin|operator|viewer)", "n": r"\d+", "size": r"\d+\s*[kmgKMG][bB]?", "time": r"\d{1,2}(?::\d\d)?(?:am|pm)?", "date": r"\d{4}-\d\d-\d\d", "zone": r"[A-Za-z_]+/\S+", "email": r"[^@\s]+@[^@\s]+",
}
SERVICES = {"docker", "podman", "mysql", "mariadb", "postgresql", "redis", "ssh", "sshd", "nginx", "apache2", "apache", "cron", "ufw",
            "fail2ban", "samba", "backup", "networking"}
APPS = {"grafana", "prometheus", "roundcube", "wordpress", "nextcloud", "gitlab", "gitea", "traefik", "portainer", "registry", "trivy", "adminer", "mongodb", "mongo", "webmail", "haproxy", "cups", "k3s", "keepalived", "dovecot", "postfix", "rspamd", "squid", "dnsmasq", "chrony"}      # so may an app be called
APPS |= {_m.group(1) for _p in spec.PHRASES["shop.new"] if (_m := re.fullmatch(r"install ([a-z\d]{3,})", _p))} - {"actual"}         # memos, jellyfin ...: names, in every sentence
WHEN = {"tonight", "tomorrow", "today", "yesterday", "later", "now", "soon", "monday", "sunday", "night", "day", "week", "hour"}
WIDE = {"text"}                     # takes several words
OPEN_SLOTS = {"name", "to", "text", "path", "package", "image", "host", "role", "server"}      # may be a word j++ also uses itself


def my_servers():
    """Names, addresses and groups of the servers in the list, for "run uptime on web1"."""
    from . import servers
    return {str(n).lower() for s in servers.load() for n in (s["name"], s["host"], *s["groups"])}


def is_here(kind, name):
    """Is this really the name of a site or a person on this server? Then it is a name, also when j++ knows the word: "turn off
    site second"."""
    if kind == "site":
        return name in {n for n, _, _ in system.nginx_sites()}
    if kind == "person":
        try:
            return 1000 <= pwd.getpwnam(name).pw_uid < 60000
        except KeyError:
            return False
    return False


class Sentence:
    """One way to ask for a job, like "add {person} to group {group}"."""

    def __init__(self, action, text):
        self.action, self.text = action, text
        self.parts = []             # ("word", canon, may be left out) or ("slot", name)
        self.joint = {}             # {part number of a name: the small words between it and the name before it, like "to"}
        self.small = {}             # {part number of a name: the small words before it}
        m = re.search(r"\{text\}((?: \w+)*)", text)
        self.after = m.group(1).split() if m else []
        text = re.sub(r"\((\w+)\)", r"?\1", text)
        small = []
        for raw in tidy(text.lower()).split():
            if raw in STOP_WORDS:
                small.append(raw)
                continue
            if raw.startswith("{"):
                if small and self.parts and self.parts[-1][0] == "slot":
                    self.joint[len(self.parts)] = set(small)
                self.small[len(self.parts)] = set(small)
                self.parts.append(("slot", raw.strip("{}?")))
            else:
                w = raw.lstrip("?")
                if w not in STOP_WORDS:
                    self.parts.append(("word", canon(w), raw.startswith("?")))
            small = []
        self.exact = {w for w in re.findall(r"[a-z']+", re.sub(r"\{\w+\}", " ", text.lower()))}
        self.literals = [p[1] for p in self.parts if p[0] == "word"]
        self.slots = [p[1] for p in self.parts if p[0] == "slot"]
        self.need = {p[1] for p in self.parts if p[0] == "word" and not p[2]}          # without these it can't fit

    def fits(self, tokens, known):
        """tokens: [(as typed, simple form)]. Returns the names found, or None."""
        def go(i, j, found):
            start = i
            wide = j < len(self.parts) and self.parts[j][0] == "slot" and self.parts[j][1] in WIDE
            while i < len(tokens) and tokens[i][1] in STOP_WORDS and not (wide and tokens[i][0].lower() not in self.small[j]):
                i += 1
            if j == len(self.parts):
                return found if i == len(tokens) else None
            if i == len(tokens):
                return go(i, j + 1, found) if self.parts[j][0] == "word" and self.parts[j][2] else None
            part = self.parts[j]
            if part[0] == "word":
                if tokens[i][1] == part[1]:
                    r = go(i + 1, j + 1, found)
                    if r is not None:
                        return r
                return go(i, j + 1, found) if part[2] else None
            name = part[1]
            if j in self.joint and not any(t[0].lower() in STOP_WORDS for t in tokens[start:i]):
                return None             # "make a flying carpet" doesn't add flying to the group carpet
            if name in WIDE:
                for end in range(len(tokens), i, -1):
                    tail = self.after[:next((n for n, w in enumerate(self.after) if w not in STOP_WORDS), len(self.after))]
                    typed = [t[0].lower() for t in tokens[i:end]]
                    if not typed or tail and typed[-1] in tail:
                        continue
                    r = go(end, j + 1, dict(found, **{name: " ".join(t[0] for t in tokens[i:end])}))
                    if r is not None:
                        return r
                return None
            typed, simple = tokens[i]
            if name == "daemon":            # a service that everybody knows: "limit the memory of nginx" isn't about a person
                return go(i + 1, j + 1, dict(found, service=typed.lower())) if typed.lower() in SERVICES else None
            if not re.fullmatch(SLOTS.get(name, _NAME), typed) or \
                    name not in OPEN_SLOTS and simple in known and not typed.isdigit() and name != "port" and \
                    not (name == "service" and typed.lower() in SERVICES | APPS or name in ("app", "site") and typed.lower() in SERVICES | APPS or is_here(name, typed)):
                return None
            if name == "server" and typed.lower() not in my_servers() or name == "person" and typed.lower() in SERVICES - {"backup"}:
                return None
            return go(i + 1, j + 1, dict(found, **{name: typed}))
        return go(0, 0, {})


def canon(word):
    if word in _CANON:
        return _CANON[word]
    if word.endswith("s") and word[:-1] in _CANON:
        return _CANON[word[:-1]]
    return word


SENTENCES = [Sentence(_a, _p) for _a, _ps in spec.PHRASES.items() for _p in _ps]
_NAMING = {_s.action for _s in SENTENCES if _s.slots}           # jobs that a name can be said for
KNOWN = {w for _s in SENTENCES for w in _s.literals} | STOP_WORDS | set(_CANON.values())
_VOCAB = sorted({w for w in set(_CANON) | {w for _ps in spec.PHRASES.values() for _p in _ps
                                          for w in re.findall(r"(?<!\{)\b[a-z]{3,}\b(?!\})", _p.lower())} if len(w) > 2})
_VOCAB_SET = set(_VOCAB) | {w for _a in spec.AREAS for w in re.findall(r"[a-z]{3,}", _a["name"].lower())}          # "upkeep" isn't a typo of "keep"
_RARE = {}
KNOWN |= WHEN
_JOBS_OF = {}                       # {word: the jobs that are asked for with it}
for _s in SENTENCES:
    for _w in _s.literals:
        _JOBS_OF.setdefault(_w, set()).add(_s.action)
for _w in KNOWN:
    _RARE[_w] = math.log(1 + len(spec.PHRASES) / (1 + len(_JOBS_OF.get(_w, ()))))


def typed_tokens(text):
    """[(as typed, simple form)] of a sentence. "anita's" becomes "anita"."""
    out = []
    for w in re.findall(r"[^\s\"\u201c\u201d,;!?]+", tidy(text)):
        w = w.strip("'`()").rstrip(".:") or w
        low = w.lower()
        if low.endswith("'s"):
            w, low = w[:-2], low[:-2]
        if w:
            out.append((w, canon(low)))
    for i, (w, simple) in enumerate(out):
        if simple in ("named", "called") and (i + 1 == len(out) or out[i + 1][1] in ("from", "in", "on", "to", "at", "of")):
            out[i] = (w, w + "!")           # "restart named": here it is a name itself
    return out


KERNEL = re.compile(r"(?i)(?:please\s+)?(?:set|change)\s+(?:the\s+)?(?:vm|net|fs|kernel)\.[\w.-]+(?:\s|=|$)")       # "set vm.swappiness to 1"


NO_DATABASE = re.compile(r"(?i)\bdatabase\s+(?:users?|admins?|administrators?|roles?|accounts?)\b")            # "add a database user" isn't about a database called user


RIGHT_NOW = re.compile(r"(?i)[\s,]+(?:right now|just now|now|currently|at the moment|at this moment)[\s.!?]*$")


def understand(text):
    """Sentences that fit exactly: [(score, action, {name: value})], best first."""
    if KERNEL.match(text.strip()):
        return [(3, "kernel.set", {})]
    tokens = typed_tokens(text)
    raw = set(re.findall(r"[a-z']+", (POLITE.sub("", text) or text).lower().replace("\u2019", "'")))
    found = {}
    for variant in (tokens, [(t, canon(fix_typo(t.lower())[0])) for t, _ in tokens]):
        forms = {simple for _, simple in variant}
        for s in SENTENCES:
            if not s.need <= forms:
                continue
            if "text" in s.slots and s.parts[0][0] == "word" and variant and variant[0][0].lower() not in s.exact and s.parts[0][1] == variant[0][1]:
                continue                # "run {text} on web": only "run", not "turn on the web server"
            said = s.fits(variant, KNOWN) if s.parts else None
            if said is None or s.action.startswith("db") and NO_DATABASE.search(text) and NO_DATABASE.search(f"database {said.get('database', said.get('name', ''))}"):
                continue
            exact = sum(1 for n in s.slots if n in SLOTS and n not in ("person", "host", "package", "image", "to"))
            score = 1.5 + 0.2 * len(s.literals) + 0.12 * exact + 0.3 * ("server" in s.slots) + 0.05 * len(s.slots) - (0.15 if "text" in s.slots else 0)
            values = {w for v in said.values() for w in re.findall(r"[a-z']+", v.lower())}
            asked = raw - (values - s.exact)
            score += 0.4 * len(asked & s.exact) / len(asked | s.exact) + 0.1 * (not s.slots)      # the very same words decide between two that fit
            if score > found.get(s.action, (0,))[0]:
                found[s.action] = (score, s.action, said)
        if found:
            break
    shorter = RIGHT_NOW.sub("", text)
    if not found and shorter != text and shorter.strip():
        return understand(shorter)
    return sorted(found.values(), key=lambda r: -r[0])


SHORT = {"show", "open", "list", "stop", "make", "find", "copy", "move", "read", "edit", "user", "disk", "port", "file", "back", "test", "mail", "give", "take"}


@functools.lru_cache(maxsize=4096)
def fix_typo(word):
    """Return (word, fixed) where fixed says a typo was corrected."""
    if len(word) <= 2 or word in _CANON or word in _VOCAB_SET or word in STOP_WORDS:
        return word, False
    swapped = [word[:i] + word[i + 1] + word[i] + word[i + 2:] for i in range(1, len(word) - 1)] if len(word) == 4 else []
    if any(w in SHORT for w in swapped):                    # "shwo" and "opne"
        return next(w for w in swapped if w in SHORT), True
    if any(ch.isdigit() for ch in word) or "." in word or "/" in word or len(word) < 5:
        return word, False
    if any(v.startswith(word) for v in _VOCAB):
        return word, False
    close = difflib.get_close_matches(word, _VOCAB, n=1, cutoff=0.8)
    if close:
        return close[0], True
    return word, False


# "called anita", "named shop"
NAMED = re.compile(r"\b(?:called|named)\s+(?!(?:from|in|on|to|at|of|for|and)\b)(\S+)", re.I)
PATH = re.compile(r"(?<!\S)~?/\S*")
NAME_LIKE = re.compile(r"\d|\w[.@]\w")


def key_words(text):
    """Meaningful words, typo-fixed and reduced to their head synonym.

    In "a user called anita" or "ping google.com" the name says nothing about what to
    do, so it is left out."""
    text = NAMED.sub(" ", text)
    out, fixes = [], []
    found = [re.sub(r"'s$", "", w) for w in words(PATH.sub(" ", text)) if w not in STOP_WORDS]
    # google.com, shop-01 and 80 are names too, unless there is nothing else to go by.
    for w in [w for w in found if not NAME_LIKE.search(w)] or found:
        fw, fixed = fix_typo(w)
        if fixed:
            if not fw.startswith(w) and not w.startswith(fw):             # "locks" for "lock" isn't worth a word
                fixes.append((w, fw))
        out.append(canon(fw))
    return out, fixes


def without_names(text, fixes):
    """The corrections worth telling. In "a database owned by sales", sales is a name and wasn't read as something else."""
    said = next((s for _, _, s in understand(text)), {})
    names = {v.lower() for k, v in said.items() if k in ("database", "dbuser", "person", "group", "name")}
    return [f for f in fixes if f[0] not in names]


def has_negation(text):
    """Does it say not to do something? "users with no password" and "packages that are no longer needed" only describe."""
    low = " ".join(text.lower().replace("\u2019", "'").split())
    return bool(re.match(r"(?:please |no,? |oh |well,? |and |but |i (?:said|told you) )*(?:don't|dont|do not|never|not|no)\b(?! longer)", low) or re.search(r"\b(?:but|please|and) (?:don't|do not|never)\b|\bi (?:don't|do not) want\b", low))


def _weight(found):
    return sum(_RARE.get(w, 0) for w in found)


# Words that say what to do, but not with what.
VERBS = {canon(w) for w in ("add", "remove", "change", "show", "start", "stop", "restart", "install", "get", "use", "find", "check", "test", "open", "close", "look",
                            "allow", "block", "give", "take", "put", "copy", "move", "make", "limit", "download", "turn", "send", "save", "go", "run")}


def strange(text):
    """Words in a request that j++ doesn't know at all, like "raid" in "make a raid". Names of things look the same."""
    return [w for w in key_words(text)[0] if w not in KNOWN and not NAME_LIKE.search(w) and not any(v.startswith(w) for v in _VOCAB)]


def _score(asked, literals):
    """How well the words that were typed fit a sentence, from 0 to 1. Rare words count more."""
    need, have = set(literals), {w for w in asked if w in KNOWN}
    common = need & have
    if not common:
        part = [q for q in asked if len(q) >= 3 and any(p.startswith(q) for p in need)]     # "serv" for "service"
        return 0.35 * len(part) / max(len(need), 1) if part else 0.0
    return 0.55 * _weight(common) / _weight(need) + 0.45 * _weight(common) / max(_weight(have), 0.01)


# Screens can be asked for by name.
SCREENS = {}
for _a in spec.AREAS:
    SCREENS[f"go:{_a['name']}"] = (_a, None, [_a["name"]])
    for _s in _a["subs"]:
        SCREENS[f"go:{_a['name']}/{_s['name']}"] = (_a, _s, [_s["name"]])

@functools.lru_cache(maxsize=None)
def words_of_screen(go_id):
    return [key_words(name)[0] for name in SCREENS[go_id][2]]


_WHERE = {}
for _a, _s, _o in spec.every():
    _WHERE.setdefault(_o["action"], (_o["label"], _a["name"], _s))


_LABELS = {}
for _a, _s, _o in spec.every():
    if _a is spec.SETTINGS:         # shorter names, which only count in there
        continue
    _same = _LABELS.setdefault(_o["label"].lower().rstrip("?"), [])
    if _o["action"] not in [_r[0] for _r in _same]:
        _same.append((_o["action"], _o["label"], f"{_a['name']} \u203a {_s}"))


def named(text):
    """Jobs whose name in the lists is exactly this text: [(1.0, action, name, where)]."""
    return [(1.0, *row) for row in next((_LABELS[f] for f in forms(text) if f in _LABELS), [])]


def nearly(text, label):
    """(the word as it was typed, as it is in the name) when this is the name of a job with one wrong word that looks almost the same."""
    typed, real = text.split(), label.split()
    other = [(a, b) for a, b in zip(typed, real) if a != b]
    if len(typed) != len(real) or len(other) != 1:
        return None
    (a, b), = other
    return (a, b) if min(len(a), len(b)) >= 3 and a[:1] == b[:1] and not any(ch.isdigit() for ch in a + b) and difflib.SequenceMatcher(None, a, b).ratio() >= 0.8 else None


@functools.lru_cache(maxsize=512)
def misspelt(text):
    """Jobs whose name this is with a typing mistake: [(job, name, where, (typed, meant))]."""
    for f in forms(text):
        found = [(*row, pair) for label, rows in _LABELS.items() for pair in [nearly(f, label)] if pair for row in rows]
        if found:
            return found
    return []


def is_word(word):
    """Does j++ know this word, so it isn't a typing mistake?"""
    return word in _CANON or word in _VOCAB_SET or word in STOP_WORDS


def find_label(action_id):
    """(name of the job, area, screen)"""
    return _WHERE.get(action_id, (action_id, "", ""))


def match(text, limit=9):
    """Return (results, fixes). results is a list of (score, action_id, label, where)."""
    if named(text):                 # the name of a job as it is in the lists: that one, and nothing that looks like it
        same = named(text)
        meant = next((a for _, a, _ in understand(text) if a in [r[1] for r in same]), None) if len(same) > 1 else None
        return [r for r in same if r[1] == meant] or same, []
    scored, fixes = {}, []
    for score, action, _ in understand(text):
        scored[action] = score
    qw, fixes = key_words(text)
    if qw:
        odd, asked = strange(text), set(qw)
        for s in SENTENCES:
            sc = _score(qw, s.literals) * (0.9 if s.slots else 1)     # its names didn't fit, or it would have matched above
            if odd and sc >= 0.75 and (s.action not in _NAMING or not (set(s.literals) & asked) - VERBS):
                sc = 0.7                # it doesn't say anything about the word that matters most, so this job never starts by itself
            if s.literals and not s.slots and set(s.literals) == set(qw):
                sc += 0.2
            if sc > 0.2 and sc > scored.get(s.action, 0):
                scored[s.action] = sc
        for go_id in SCREENS:
            if qw in words_of_screen(go_id):
                scored[go_id] = 1.05            # just under a full match, so a job with the same words comes first
    wrong = misspelt(text)
    for action, _, _, (typed, meant) in wrong:
        scored[action] = max(scored.get(action, 0), 0.74 if is_word(typed) else 1.45)
    if wrong and not is_word(wrong[0][3][0]):
        fixes = [wrong[0][3]]
    results = []
    for action, score in scored.items():
        if action in SCREENS:
            area, sub, _ = SCREENS[action]
            results.append((score, action, f"Open {(sub or area)['name']}", area["name"] if sub else area["inside"] or "Home"))
        else:
            label, area, sub = find_label(action)
            results.append((score, action, label, f"{area} \u203a {sub}"))
    results.sort(key=lambda r: -r[0])
    return results[:limit], fixes


# ---------- places: a few names that work in every window ----------

# Other words for an area or a section. The names on the cards work too. Nothing else jumps.
ALSO = {
    "Websites": "website web", "Databases": "database db sql mysql mariadb postgres postgresql", "Files and storage": "files file folders storage", "People and access": "user users people persons accounts", "Containers": "container docker podman apps app",
    "Network": "networking", "Security": "safety", "Keep it running": "upkeep maintenance", "Virtual machines": "vm vms", "Local network": "lan", "Mail server": "mail email postfix dovecot", "Monitoring": "graphs prometheus grafana",
    "Server basics": "basics", "Logs": "log",
    "Wi-Fi": "wi-fi wifi wlan wireless", "RAID and volumes": "raid lvm zfs btrfs", "Kernel and Debian": "kernel kernels", "Encrypted disks": "encryption luks", "Viruses and changes": "virus viruses antivirus rootkits", "Passwords and keys": "safe",
    "Locks": "apparmor usb", "Ready-made apps": "appstore", "Registry and scan": "registry", "Encrypted backups": "restic", "Heat and power": "temperature ups", "Traffic": "bandwidth", "Cards and routes": "vlan vlans routes",
    "HTTPS certificates": "https ssl tls certificate certificates certbot letsencrypt", "Web server": "nginx", "Apache": "apache2 httpd", "IP address": "ip address", "Many servers": "servers", "Remote login": "ssh", "Break-in protection": "fail2ban", "Security updates": "",
    "Disks and swap": "disk disks swap", "Updates and sources": "updates", "Scheduled jobs": "cron jobs timers", "Backups and snapshots": "backup backups", "Processes": "programs", "Kubernetes": "k8s", "Network shares": "shares samba nfs",
    "Addresses (DHCP)": "dhcp", "Internet sharing": "router", "Web proxy": "proxy squid", "VPN": "wireguard openvpn wg", "Firewall": "ufw", "Printers": "printer cups", "Installation discs": "iso", "Linux systems": "lxc", "Login keys": "keys", "Company login": "ldap", "Domains": "domain",
}
OPENING = re.compile(r"^(?:open|goto|(?:go|jump|switch|move|take me|bring me)(?: over| back)? to)\s+(?:the |my )?", re.I)


def _places():
    out = {}
    names = [(a["name"], f"go:{a['name']}") for a in spec.AREAS] + [(s["name"], f"go:{a['name']}/{s['name']}") for a in spec.AREAS for s in a["subs"]]
    for name, where in names:                               # other words first: outside Databases, "backups" are those of the server
        for w in ALSO.get(name, "").split():
            out.setdefault(w, [where])
    for name, where in names:
        for w in {name.lower(), re.sub(r" \(.*", "", name.lower())}:
            if where not in out.setdefault(w, []):
                out[w].append(where)
    return out


PLACES = _places()


def place(line, area=""):
    """(a place that this line names, was it asked to open?): "open database", "go to vpn" or just "vpn". The section of the
    area that is open comes first. (None, False) when it is about something else."""
    text = " ".join(re.sub(r"[?!.,]", " ", line.lower()).split())
    said = OPENING.sub("", text)
    asked = said != text and (said in ("database", "databases") or not understand(line))           # "open trash" shows what is in it
    said = re.sub(r" (?:area|section|page|screen|part|side)$", "", said)
    found = PLACES.get(said) or PLACES.get(said.removesuffix("s")) or PLACES.get(said + "s") or []
    if not found:
        return None, False
    return next((w for w in found if w.startswith(f"go:{area}/")), found[0]), asked


# ---------- five looks at the server that are wanted from every window ----------

QUICK = {
    "net.ip": r"(?:show |what'?s |what is )?(?:me )?(?:my |the |this |our )?(?:server'?s? |own )?ip(?: address(?:es)?| addr)?(?: of (?:the|this|my) server| here)?",
    "disks.free": r"(?:show |check |how much )?(?:me )?(?:the )?(?:free )?(?:disk|storage) (?:space|usage|room)(?: left| free| is left| is free)?|(?:how much )?(?:free )?space(?: left| is left| is free)|free space|how full is the disk|is the disk full",
    "users.who": r"(?:show |see |list )?(?:me )?who(?:'?s| is| are)? (?:logged ?(?:in|on)|online|here)(?: now| right now)?|logged ?in(?: now| users| people)?|(?:users|people) (?:logged ?in|online)",
    "sys.uptime": r"(?:show |what is |what'?s )?(?:me )?(?:the |my )?(?:server |system )?uptime(?: of (?:the|this|my) server)?|how long (?:has|is) (?:the|this|my) server (?:been )?(?:up|on|running)|(?:running|up) since when",
    "net.ports": r"(?:show |list |which |what )?(?:me )?(?:the |all )?(?:open|listening|used) ports(?: are open)?|(?:which|what) ports are (?:open|used|listening)",
}


def quick(text):
    """The job of these five that somebody means, or None."""
    plain = " ".join(text.replace("\u2019", "'").lower().split()).rstrip(".!?\u2026")
    return next((a for a, words_ in QUICK.items() if re.fullmatch(words_, plain)), None)


# ---------- only the jobs of the window that is open ----------

_WINDOWS = {}


def hints(texts):
    """The jobs that j++ itself told somebody to type, like "Next: test site shop"."""
    said = [m.strip(' ."') for t in texts for m in re.findall(r"(?:\b[Tt]ype:|First:|Next:|then:|[Tt]ry:) ([a-z][^\"\n]*?)(?=\"|\n|\. |\.$|\)|, or: |$)", t)]
    return {found[0][1] for found in (match(h)[0] for h in dict.fromkeys(said)) if found}


def _window(area, screen):
    """([(area, screen, job)] of this window, with the topics in it, how much each word says there, words that go without saying)"""
    if (area, screen) not in _WINDOWS:
        inside = [(a["name"], s, o) for a, s, o in spec.every() if spec.belongs(a, area)]
        rows, clear = [r for r in inside if not screen or r[:2] == (area, screen)], set()
        for some in (inside, rows):
            jobs = {o["action"] for _, _, o in some}
            mine = [s for s in SENTENCES if s.action in jobs]
            many = {w: len({s.action for s in mine if w in s.literals}) for w in {w for s in mine for w in s.literals}}
            clear |= {w for w, n in many.items() if n > max(3, len(jobs) * 0.25)}
        says = {w: math.log(1 + len(jobs) / (1 + n)) for w, n in many.items()}
        clear |= {canon(w) for w in words(f"{area} {screen}") if w not in STOP_WORDS}
        _WINDOWS[area, screen] = rows, says, clear - VERBS
    return _WINDOWS[area, screen]


def within(text, area, screen="", limit=9):
    """Search only the jobs of one window: ([(score, action, label, where)] with the best first, is it clear which one is
    meant?). In Databases, "add a user" is about a user of the database: the words of the window itself can be left out.
    A single word gives every job there that has to do with it."""
    rows, says, clear = _window(area, screen)
    jobs = {}
    for topic, sub, o in rows:
        jobs.setdefault(o["action"], (f"{topic} \u203a {sub}", o))
    plain = forms(text)[0]
    label = next((a for f in forms(text) for a, (_, o) in jobs.items() if o["label"].lower().rstrip("?") == f), None)
    asked, scored, clearly = set(key_words(text)[0]), {}, False
    if label:                                                   # the name of a job, as it is in the lists
        scored, clearly = {label: 2.5}, True
    elif len(asked) == 1 and not NAME_LIKE.search(text):
        word = next(iter(asked))
        for a, (sub, o) in jobs.items():
            title, said = [canon(w) for w in words(o["label"])], {w for p in o["say"] for w in words(re.sub(r"\{\w+\}", " ", p))}
            hit = 3 if word in title else 2 if any(w.startswith(word) for w in title) else 1 if word in {canon(w) for w in said} or len(word) > 2 and any(w.startswith(word) for w in said) else 0
            if hit:
                scored[a] = hit / 10 + (0.4 if plain in o["say"] else 0)
        clearly = len(scored) == 1
        limit = len(scored)
    else:
        scored = {a: sc for sc, a, _ in understand(text) if a in jobs}
        named_ = {w for w in asked if w in SERVICES | APPS or w not in KNOWN}   # "nginx" in "restart nginx" is a name
        for s in SENTENCES:
            need = set(s.literals)
            same, more = need & asked, need - asked
            if s.action not in jobs or not same:
                continue
            odd = named_ - need
            if odd & (SERVICES | APPS) and s.action not in _NAMING:
                continue                                        # "restart nginx" isn't about restarting the network
            if asked - named_ <= need and more <= clear and (not odd or s.action in _NAMING and same - clear):
                sc = 1.2 + 0.2 * len(same) / len(need)          # everything that was typed fits
            else:
                worth = sum(says.get(w, 0) for w in same)
                sc = 0.55 * worth / (worth + sum(says.get(w, 0) for w in more - clear) or 1) + 0.45 * worth / (worth + sum(_RARE.get(w, 1.5) for w in asked - need) or 1)
                sc *= 0.7 if odd else 1
            scored[s.action] = max(scored.get(s.action, 0), sc)
        best = sorted(scored.values(), reverse=True) + [0, 0]
        clearly = best[0] >= 0.85 and best[0] - best[1] > 0.099
        scored = {a: sc for a, sc in scored.items() if sc >= max(0.45, best[0] - 0.45)}
    if not label:
        for a, (_, o) in jobs.items():                          # its name with a typing mistake
            pair = next((p for f in forms(text) for p in [nearly(f, o["label"].lower().rstrip("?"))] if p), None)
            if pair:
                scored[a] = max(scored.get(a, 0), 0.5 if is_word(pair[0]) else 2.0)
    found = [(sc, a, jobs[a][1]["label"], jobs[a][0]) for a, sc in scored.items()]
    found.sort(key=lambda r: -r[0])
    return found[:limit], clearly


def find(text, area="", screen="", places=False):
    """Everything with one of these words in it, the best first: [(score, job, name, where)]. Only in this window, when one is
    given. places: also the areas and screens themselves. A whole word says more than the start of one, and a name says more
    than an example: "port" is about ports, and only then about a report."""
    found, asked = {}, [w for w in text.lower().split() if w not in STOP_WORDS] or text.lower().split()
    ways = [{w, w.removesuffix("s"), fix_typo(w)[0]} - {""} for w in asked]

    def in_(some, hay):
        """1 for a whole word (or more of them), 0.7 for the start of one, 0.2 for a piece in the middle."""
        parts = {p for w in re.findall(r"[\w.+-]+", hay) for p in (w, w.removesuffix("s"))}
        return 1 if some & parts else 0.7 if any(p.startswith(v) for v in some if len(v) > 1 for p in parts) else 0.2 if any(len(v) > 2 and v in hay for v in some) else 0

    def score(name, also, rest):
        return sum(max(2 * in_(w, name), 1.2 * in_(w, also), in_(w, rest)) for w in ways) / len(ways)
    meant = place(text)[0]
    for go_id, (a, sub, _) in SCREENS.items() if places else ():
        name = (sub or a)["name"]
        sc = 2.5 if go_id == meant else score(name.lower(), ALSO.get(name, "").lower(), "") + 0.2
        if sc >= 1:
            found[go_id] = (sc, go_id, f"Open {name}", a["name"] if sub else a["inside"] or "Home")
    for a, name, o in spec.every():
        if area and (not spec.belongs(a, area) or screen and (a["name"], name) != (area, screen)):
            continue
        sc = score(o["label"].lower(), re.sub(r"\{\w+\}", " ", " ".join(o["say"])).lower(), f"{o['desc']} {name} {a['name']}".lower())
        if sc and o["action"] not in found:
            found[o["action"]] = (sc, o["action"], o["label"], f"{a['name']} \u203a {name}")
    rows = sorted(found.values(), key=lambda r: -r[0])
    return [r for r in rows if r[0] >= rows[0][0] - 1 and (r[0] >= 0.5 or rows[0][0] < 0.5)]


def sure(results):
    """Is the first result clearly the one that was meant?"""
    if not results:
        return False
    second = results[1][0] if len(results) > 1 else 0
    return results[0][0] >= 0.75 and results[0][0] - second > 0.099


# These don't change what is there, but they ask something or start working at once. One word alone doesn't start them.
AT_ONCE = {"backup.now", "pass.mine", "virus.scan", "virus.rootkit", "files.open"}


def only_shows(job):
    """Can one word alone start this? Yes when it is a place, or a job that only shows something."""
    return job in SCREENS or job not in AT_ONCE and spec.JOBS[job]["level"] == 0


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


# "run a command every day" doesn't say which one yet.
_NOTHING_YET = re.compile(r"(?:(?:a|an|some|my|the|this|one|another)\s+)?(?:commands?|scripts?|programs?|jobs?|tasks?|something|it)", re.I)


def names_in(text, action_id):
    """The names a job needs, found in the sentence: ("anita", {"person": "anita", "group": "developers"})."""
    for _, action, said in understand(text):
        if action == action_id:
            if not said:                                        # "make a symbolic link" names nothing yet
                return None, {}
            said = {k: v for k, v in said.items() if k != "text" or not _NOTHING_YET.fullmatch(v)}
            first = next(iter(said.values()), None)
            return first or _guess(text, action_id), said
    return _guess(text, action_id), {}


def extract_target(text, action_id):
    return names_in(text, action_id)[0]


def _guess(text, action_id):
    """Pull a name out of a sentence that fits no pattern, like the service in 'restart the nginx thing'."""
    m = NAMED.search(text)
    if m:
        return _names(m.group(1))[0] if _names(m.group(1)) else None
    names = _names(re.sub(r"\b(turn)\s+(on|off)\b", " ", text, flags=re.I))
    path = next((w for w in names if w.startswith(("/", "~/")) or w == "~"), None)
    if path:
        return path
    skip = STOP_WORDS | {"another", "other", "others", "else", "elsewhere", "always", "never"}
    for phrase in spec.PHRASES.get(action_id, []):
        plain = re.sub(r"\{\w+\}", " ", phrase.lower())
        skip.update(re.findall(r"[a-z0-9']+", plain) + re.findall(r"[a-z0-9'-]+", plain))
    for syn in spec.SYNONYMS.values():
        skip.update(syn)
    rest = [w for w in names if w.lower() not in skip and tidy(w.lower()) not in skip and fix_typo(w.lower())[0] not in skip]
    if len(rest) > 1:
        rest = [w for w in rest if w.lower() not in FILLER]
    kinds = {n for phrase in spec.PHRASES.get(action_id, []) for n in re.findall(r"\{(\w+)\}", phrase)}
    if kinds:                                       # "always allow" isn't an address
        rest = [w for w in rest if any(re.fullmatch(SLOTS.get(n, r".+"), w) for n in kinds)]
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


_NEGATED = re.compile(r"\b(does|do|is|are|can|will) not\b|\b(doesn't|don't|isn't|aren't|won't|can't|cannot|too) ", re.I)


def is_trouble(line):
    """Is this somebody describing a problem ("nginx won't start") or pasting an error?"""
    line = line.replace("\u2019", "'").strip()
    if re.match(r"(?i)(?:which|show|list|find) .+ (?:are|is|was|were) (?:not|never) (?:used|read|needed)\b", line):
        return False                    # "which indexes are not used" asks something
    tokens = line.lower().split()
    if not tokens or tokens[0] in _QUOTERS or tokens[0] in ("never", "don't", "dont"):
        return False
    if _WHATS_WRONG.search(line):
        return True
    command = shutil.which(tokens[0]) is not None
    if command and tokens[1:2] and tokens[1] not in _SAYS and not _NEGATED.search(line) and not tokens[0].endswith(":"):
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
           "lock", "unlock", "change", "move", "copy", "rename", "help", "history", "undo",
           "set", "read", "login", "clear", "mount", "reboot", "patch", "sync", "wait"}
# After these, what follows is never a sentence of j++, also when it looks like one ("docker compose up").
ONLY_LINUX = {"docker", "podman", "docker-compose", "git", "apt", "apt-get", "systemctl", "journalctl", "ip", "sudo", "ufw", "man"}
# These are nearly always meant as commands ("make install"), so only a real sentence
# ("make anita an admin") counts as English.
MOSTLY_LINUX = {"make", "reset", "zip", "unzip", "split", "join", "cut", "paste", "compress", "file", "export",
                "link", "at", "batch", "stat", "locate", "service", "passwd"}
# Programs that show something useful when they are typed alone. Any other name of a program that j++ knows, like "nginx",
# "docker" or "mail", is a search on its own: Linux would only complain, or start a service a second time.
ALONE = set("""ls dir vdir pwd cd ll la top htop btop atop iotop iftop nethogs glances nmon mc ncdu ranger nano vim vi emacs micro
tmux screen byobu bash sh zsh fish dash python python3 node bc w who whoami id last lastb lastlog date cal hostname
hostnamectl timedatectl localectl loginctl systemctl journalctl dmesg free df du lsblk lsusb lspci lscpu lsmem lsmod lsof lsns
blkid findmnt mount swapon vmstat iostat mpstat pidstat nproc arch uname env printenv alias clear reset tty exit logout su
ifconfig route arp netstat ss nmtui nmcli locale tree finger passwd neofetch fastfetch screenfetch inxi lshw dmidecode psql
redis-cli sqlite3 virsh make strace reboot poweroff halt shutdown sync""".split())
PLAIN_PROGRAMS = {"less", "more", "mount", "time", "watch", "which", "host", "mail", "write", "link", "locate", "read", "sort", "file", "stat", "split", "cut", "test"}
_ARTICLES = {"a", "an", "the", "my", "me", "our", "please", "called", "named"}
_STRONG_SHELL = re.compile(r"[|><;`]|&&|\$\(")


def _like_an_argument(word):
    """A file, a program, a number or an address: "less notes.txt", "time ls", "host debian.org"."""
    return word.startswith(("/", "~", "./", "../")) or not word.startswith("http") and bool(re.search(r"\w\.\w|^\d|^.$", word)) or os.path.exists(word) or \
        word not in _VOCAB_SET and word not in STOP_WORDS and shutil.which(word) is not None


def is_program(word):
    return shutil.which(word) is not None or shutil.which(word, path="/usr/local/sbin:/usr/sbin:/sbin") is not None


def only_a_search(word):
    """One word, and nothing else: "docker", "mail" or "cron" is about what j++ has for it, also when a program has that name."""
    low = word.lower()
    if low in ALONE or not re.fullmatch(r"[a-z][\w+-]*", low):
        return False
    return low in PLACES or low in SERVICES | APPS or canon(low) in KNOWN or low in _VOCAB_SET or \
        any(os.path.exists(f"{d}/{low}.service") for d in ("/etc/systemd/system", "/usr/lib/systemd/system"))


# Small words that stand in sentences, and hardly ever behind a command.
_SMALL = {"of", "in", "to", "by", "the", "may", "is", "are", "with", "without", "from", "for", "and", "that", "my", "has", "do", "does", "every", "again", "when", "into", "at", "their", "its"}


def like_english(tokens):
    """The name of a program, and then a sentence: "replace berlin by hamburg in customers"."""
    rest = tokens[1:]
    if any(re.match(r"[~/.]", t) or t.isdigit() and len(tokens) < 4 or os.path.exists(t) for t in rest) and tokens[0] not in ("sort", "head", "tail", "count", "make"):
        return False
    if tokens[0] == "which":
        return len(rest) > 1 and not any(is_program(t) for t in rest)
    small = [t for t in rest if t.lower() in _SMALL]
    return len(tokens) >= 4 and bool(small) and all(re.fullmatch(r"[\w'%.,:@/-]+\??", t) for t in rest) and rest[-1].lower() not in _SMALL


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
    known = first in BUILTINS or first.startswith(("./", "/", "~/")) or is_program(first)
    if not known:
        return strong and not is_trouble(line)
    if tokens in (["ping"], ["users"], ["groups"], ["history"]) or first == "kill" and len(tokens) == 2 and re.fullmatch(r"[A-Za-z][\w-]*", tokens[1]):
        return False                        # Linux would only complain, or say very little
    if tokens[:1] == ["service"] and len(tokens) == 2 and not tokens[1].startswith("-"):
        return False                        # "service cron": Linux wants a third word
    if first == "read" and len(tokens) == 2 and tokens[1][0] in "/~" or not strong and first not in _QUOTERS and any(
            t in ("a", "an", "the", "my") and not os.path.exists(t) and n > 0 and len(tokens[n + 1]) > 2 for n, t in enumerate(tokens[:-1])) and (match(line)[0] or [(0,)])[0][0] >= 0.6:
        return False                        # "read /etc/fstab", "tail -f a log file"
    if len(tokens) == 1 and only_a_search(first) or " ".join(line.lower().split()) in PLACES and first not in ALONE:
        return False                        # "nginx", "docker", "ip address"
    plain = len(tokens) >= 2 and not strong and not any(t.startswith("-") or "=" in t for t in tokens[1:])
    if plain and first not in ONLY_LINUX | _QUOTERS and like_english(tokens):
        return False                        # "sum of amount in orders", "which queries run most often"
    if plain and first == "find" and all(os.path.isdir(os.path.expanduser(t)) for t in tokens[1:]):
        return True
    if plain and first in PLAIN_PROGRAMS and all(_like_an_argument(t) for t in tokens[1:]):
        return True
    if plain and _NEGATED.search(line) and (first not in _QUOTERS or re.match(r"\S+ (is|does|can|will|isn't|doesn't|can't|won't)\b", line)) or \
            plain and first == "export" and len(tokens) > 2:
        return False
    if plain and first not in ONLY_LINUX and understand(line):
        return False
    if first in ENGLISH | MOSTLY_LINUX and plain:
        if any(t.lower() in _ARTICLES for t in tokens[1:]) or re.search(r"\w's\b", line):
            return False
        if first == "kill" and all(re.fullmatch(r"%?\d+", t) for t in tokens[1:]):
            return True
        if first in ENGLISH and (understand(line) or (match(line)[0] or [(0,)])[0][0] >= 0.6):
            return False
    return True


def route(line):
    """What a typed line is: "trouble" (something doesn't work), "linux" (a command), "not" (it says don't) or "job"."""
    exact = understand(line)
    if " " in line.strip() and named(line) or re.fullmatch(r"sudo [a-z ]+", line) and exact and not shutil.which(line.split()[1]):
        return "job"                    # "Mail that is waiting", "sudo rules"
    if is_trouble(line) and not exact:
        return "trouble"
    if is_linux(line):
        return "linux"
    return "not" if has_negation(line) and not exact else "job"
