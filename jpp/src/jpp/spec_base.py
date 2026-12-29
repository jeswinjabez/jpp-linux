"""How a job and a screen are written down in the j++ map (spec.py and the areas next to it)."""


def job(action, label, desc="", level=0, *say):
    return {"action": action, "label": label, "desc": desc, "level": level, "say": say}


def sub(name, line, options, more=()):
    """line: the jobs used most, on the card."""
    return {"name": name, "items": line, "options": list(options), "more": list(more)}
