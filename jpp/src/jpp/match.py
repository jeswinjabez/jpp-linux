"""Plain-English matching for j++.

Turns what the person types into a ranked list of actions. Handles
synonyms, small typos, partial words and "not" (which runs nothing).
"""
import difflib
import re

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


def canon(word):
    return _CANON.get(word, word)


def key_words(text):
    """Meaningful words, typo-fixed and reduced to their head synonym."""
    out, fixes = [], []
    for w in words(text):
        if w in STOP_WORDS:
            continue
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
    scored.sort(key=lambda r: -r[0])
    return scored[:limit], fixes


def extract_target(text, action_id):
    """Pull a name out of the sentence, like the service in 'restart nginx'."""
    ws = words(text)
    skip = set(STOP_WORDS)
    for phrases in spec.PHRASES.get(action_id, []):
        skip.update(words(phrases))
    for head, syn in spec.SYNONYMS.items():
        skip.update(syn)
    rest = [w for w in ws if w not in skip and fix_typo(w)[0] not in skip]
    return rest[0] if rest else None
