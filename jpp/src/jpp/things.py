"""What a line on the screen is about: a site, a person, a service... The right mouse button asks for this."""


class Again(Exception):
    """A job from the menu of a list changed something: make the list again."""


class Thing:
    """kind: "site", "person"... name: what the jobs call it. More can be known, like Thing("disk", "/", free="3 GB")."""

    def __init__(self, kind, name, **more):
        self.kind, self.name, self.more = kind, name, more

    def __getattr__(self, key):
        if key.startswith("__") or key == "more":
            raise AttributeError(key)
        return self.more.get(key)

    def __eq__(self, other):
        return isinstance(other, Thing) and (self.kind, self.name, self.more) == (other.kind, other.name, other.more)

    __hash__ = None

    def __repr__(self):
        return f"Thing({self.kind!r}, {self.name!r}{''.join(f', {k}={v!r}' for k, v in self.more.items())})"


def about(things, n, text=""):
    """What line n is about, or None. things: a list or dict of them by line, a function that says it for the
    text of a line, or one Thing when all lines are about the same."""
    if isinstance(things, Thing):
        return things
    if n is None or not things:
        return None
    if callable(things):
        return things(text)
    return things.get(n) if isinstance(things, dict) else things[n] if n < len(things) else None


class Text(str):
    """Text for a page that knows what its lines are about: things is {line number: Thing}.
    It keeps that when other text comes before or after it."""

    things = {}

    def __add__(self, other):
        return joined(self, other)

    def __radd__(self, other):
        return joined(other, self)


def joined(a, b):
    both = Text(str(a) + str(b))
    down = str(a).count("\n")
    both.things = {**getattr(a, "things", {}), **{n + down: t for n, t in getattr(b, "things", {}).items()}}
    return both
