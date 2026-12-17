KINDS = ["cut", "fade", "fade_black", "slide"]


def ease(t):
    """Smoothstep: eases in and out, so the transition doesn't start or stop abruptly."""
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def state(kind, t, width):
    """How the old and the new scene are drawn at point t of the transition.

    Args:
        kind: cut, fade, fade_black or slide.
        t: The progress, from 0 to 1.
        width: The canvas width, for slide.

    Returns:
        The opacity and x offset of the old scene, then of the new one.
    """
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
