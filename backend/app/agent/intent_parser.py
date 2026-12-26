"""Deterministic checkout confirmation and decline intent checks.

Used by the server-side checkout state machine so natural-language LLM
interpretation alone can NEVER authorize ``place_order``.
"""

from __future__ import annotations

import re

_NEGATION_RE = re.compile(
    r"\b(no|nope|nah|nahi|nahin|mat|ruko|ruk ja|don't|do not|dont|cancel|stop|never|wait|hold on|not yet|"
    r"change|modify|remove|add|instead|actually|skip|decline|badal|hata)\b|"
    r"(नहीं|नही|मत|रुको|रुक जा|कैंसल|रद्द|बदल|हटा)",
    re.IGNORECASE,
)

_CONFIRM_RE = re.compile(
    r"\b(yes|confirm|confirmed|go ahead|place (?:the |my )?order|proceed|"
    r"approve|approved|looks good|sure|ok(?:ay)?(?:,| )+(?:place|confirm|go ahead|proceed)|"
    r"haan|haanji|order kar do|kar do|pack kar do|bhej do)\b|"
    r"(हाँ|हां|हाँ\s*जी|ऑर्डर कर दो|कर दो|पैक कर दो|भेज दो)",
    re.IGNORECASE,
)

_HIGH_VALUE_RE = re.compile(
    r"(?:high[\s-]?value|above\s*(?:rs\.?|inr|₹)?\s*2,?000|over\s*(?:rs\.?|inr|₹)?\s*2,?000|"
    r"i\s+(?:explicitly\s+)?confirm\s+(?:the\s+)?(?:high[\s-]?value\s+)?order|"
    r"yes,?\s+(?:i\s+)?confirm\s+(?:the\s+)?(?:order|total|amount|purchase))",
    re.IGNORECASE,
)

_SHORT_AFFIRMATIVE_RE = re.compile(
    r"^\s*(?:yes|yep|yeah|haan|haanji|हाँ|हां|हाँ\s*जी|confirm|confirmed|go ahead|proceed|place it|place order|order kar do|ऑर्डर कर दो|kar do|कर दो|pack kar do|पैक कर दो|bhej do|भेज दो|approve|approved|do it)[\s.!।]*$",
    re.IGNORECASE,
)


def is_explicit_decline(message: str) -> bool:
    """Return True if the user explicitly declines, cancels, or pauses checkout."""
    text = message.strip()
    if not text:
        return False
    return bool(_NEGATION_RE.search(text))


def is_explicit_confirmation(message: str) -> bool:
    """Return True only when the user clearly approves placing a previewed order."""
    text = message.strip()
    if not text or is_explicit_decline(text):
        return False
    return bool(_SHORT_AFFIRMATIVE_RE.match(text) or _CONFIRM_RE.search(text))


def is_explicit_high_value_confirmation(message: str) -> bool:
    """Return True when the user explicitly confirms a > INR 2,000 order."""
    text = message.strip()
    if not text or is_explicit_decline(text):
        return False
    return bool(_HIGH_VALUE_RE.search(text) or _SHORT_AFFIRMATIVE_RE.match(text))
