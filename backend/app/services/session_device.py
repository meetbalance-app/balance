"""A device name for a session, from the user agent it signed in with (#1087).

WHAT THIS IS FOR. The sessions list says which devices are signed in, and a device is named by
the only thing a session stores about it: the `User-Agent` string. The list needs "Safari on
iPhone", not 120 characters of tokens. This is deliberately a SMALL reading -- the browser family
and the platform, nothing finer -- because a wrong guess ("Chrome" for an Edge that says Chrome in
its string) names the wrong device on a screen whose purpose is to sign the right one out.

NOT MEASURED HERE: brands and models. A user agent has not carried a phone model for years, and
inventing one from client hints would be a fact the string does not hold.
"""

from __future__ import annotations

# Order matters: a Chromium browser's string names Chrome and Safari too, so the more specific
# names are read first. `("token to find", "name to say")`.
_BROWSERS: tuple[tuple[str, str], ...] = (
    ("Edg/", "Edge"),
    ("EdgA/", "Edge"),
    ("EdgiOS/", "Edge"),
    ("OPR/", "Opera"),
    ("SamsungBrowser/", "Samsung Internet"),
    ("Firefox/", "Firefox"),
    ("FxiOS/", "Firefox"),
    ("CriOS/", "Chrome"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)

_PLATFORMS: tuple[tuple[str, str], ...] = (
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Android", "Android"),
    ("Windows", "Windows"),
    ("CrOS", "ChromeOS"),
    ("Macintosh", "Mac"),
    ("Linux", "Linux"),
)


def describe_user_agent(user_agent: str | None) -> str | None:
    """``"Safari on iPhone"``, ``"Chrome on Windows"``, ``"Firefox"`` -- or ``None`` when the string
    says nothing this reads. Never the raw string: the screen shows what this returns and the
    detail is on the row's own title."""
    if not user_agent:
        return None
    text = user_agent.strip()
    browser = next((name for token, name in _BROWSERS if token in text), None)
    platform = next((name for token, name in _PLATFORMS if token in text), None)
    # An iPad on iPadOS 13+ says "Macintosh" and is told apart by touch; Safari on a Mac never
    # mentions Mobile. Leave the Mac reading -- "Safari on Mac" is true of the string it has.
    if browser and platform:
        return f"{browser} on {platform}"
    return browser or platform
