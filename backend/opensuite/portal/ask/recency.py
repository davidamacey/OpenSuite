"""Whether a question asks for the newest, and what it asks that of.

Search ranks by how well words and meaning match, which says nothing about time: "the latest
picture of the cabin" would get the best matching pictures of any year. Ask therefore also reads
the newest matching assets for such a question. English, as the word index is.
"""

from __future__ import annotations

import re

from ..producers.models import ProducerKey

_NEWEST = re.compile(
    r"\b(?:latest|newest|(?:the\s+)?most\s+recent(?:ly)?|recent(?:ly)?|last|right\s+now|now|"
    r"currently|today(?:'s)?|tonight|yesterday(?:'s)?|"
    r"this\s+(?:morning|afternoon|evening|week|weekend|month|year))\b",
    re.IGNORECASE,
)
_PICTURES = re.compile(
    r"\b(?:pictures?|photos?|images?|snapshots?|videos?|clips?)\b", re.IGNORECASE
)
_CAMERAS = re.compile(r"\bcam(?:era)?s?\b", re.IGNORECASE)
# Words of the asking, which name no thing and would match a text by chance.
_ASKING = re.compile(r"\b(?:happen(?:ed|ing|s)?|anything|show\s+me)\b", re.IGNORECASE)


def asks_for_newest(q: str) -> bool:
    """True when the question is about the latest, or about a day or week just past."""
    return _NEWEST.search(q) is not None


def asks_for_pictures(q: str) -> bool:
    """True when the question names something to look at."""
    return _PICTURES.search(q) is not None


def shows_cameras(q: str, app: ProducerKey | None) -> bool:
    """True when the cameras' latest pictures belong beside the question.

    It names a camera or something to look at, or asks for the latest; a filter on another app
    rules it out.
    """
    if app not in (None, "ring-detector"):
        return False
    return asks_for_newest(q) or asks_for_pictures(q) or _CAMERAS.search(q) is not None


def subject(q: str) -> str:
    """The question without its words about time and pictures: what the newest must match."""
    for pattern in (_NEWEST, _PICTURES, _ASKING):
        q = pattern.sub(" ", q)
    return " ".join(q.split())
