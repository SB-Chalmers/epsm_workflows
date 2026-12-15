"""Bounded formatting of already loaded, scalar inspection fields."""


def inspection(class_name, hint=None, **fields):
    """Keep final object text on one line and within the handbook's 160 characters.

    ``hint`` is a short suggested next step, added after the fields.
    """
    parts = []
    for key, value in fields.items():
        rendered = repr(value)
        if len(rendered) > 32:
            text = str(value)[:24] + "…"
            while len(repr(text)) > 32:
                text = text[:-2] + "…"
            rendered = repr(text)
        parts.append(f"{key}={rendered}")
    name = class_name[:40]
    tail = f"; {hint[:60]})" if hint else ")"
    while len(f"{name}({', '.join(parts)}{tail}") > 160:
        parts.pop()
    return f"{name}({', '.join(parts)}{tail}"
