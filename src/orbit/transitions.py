KINDS = ["cut", "fade", "fade_black", "slide"]


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def state(kind, t, width):
    t = max(0.0, min(1.0, t))
    if kind == "cut" or t >= 1.0:
        return 0.0, 0, 1.0, 0
    if kind == "fade_black":
        if t < 0.5:
            return 1.0 - ease(t * 2), 0, 0.0, 0
        return 0.0, 0, ease(t * 2 - 1), 0
    if kind == "slide":
        e = ease(t)
        return 1.0, -round(width * e), 1.0, round(width * (1 - e))
    e = ease(t)
    return min(1.0, 2.0 * (1.0 - e)), 0, e, 0
