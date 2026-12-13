"""Secret and credential detection: such content is never stored as memory.

Reuses the kernel's redaction patterns (API keys, tokens, private keys) and adds password
and PIN statements, secret assignments, payment card numbers (Luhn-checked), CVV/IBAN-like
banking strings and one-time codes. Detection is deliberately broad: a false positive only
means something is not remembered, which is the conservative outcome.
"""

from __future__ import annotations

import re

from vector.kernel.redaction import _PATTERNS

_ASSIGN = re.compile(
    r"(?i)\b(?:password|passwd|pwd|passcode|pin|api[_ -]?key|secret|token|access[_ -]?key|"
    r"private[_ -]?key|credentials?|cvv|cvc|otp|2fa code|security code)\b\s*(?:is|=|:|was)?\s*\S+"
)
_AR_ASSIGN = re.compile(
    r"(?:كلمه|كلمة) (?:ال)?(?:سر|مرور)|الرقم السري|رمز (?:ال)?(?:تحقق|دخول|سري)|مفتاح (?:ال)?api|"
    r"الباسورد|باسورد"
)
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
# Record ids are UUIDs; their dash-separated digit runs can pass the Luhn check by chance (about one
# in ten), and a UUID is never a card number, so they are removed before looking for cards.
_UUID = re.compile(r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def secret_reasons(text: str) -> list[str]:
    """Why ``text`` must not be stored; empty if nothing secret-like was found."""
    t = text.translate(_AR_DIGITS)
    reasons: list[str] = []
    if any(p.search(t) for p in _PATTERNS):
        reasons.append("contains an API key, token or private key")
    if _ASSIGN.search(t) or _AR_ASSIGN.search(t):
        reasons.append("mentions a password, PIN, key or other credential")
    for m in _CARD.finditer(_UUID.sub(" ", t)):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn(digits):
            reasons.append("contains a payment card number")
            break
    if _IBAN.search(t):
        reasons.append("contains a bank account number (IBAN-like)")
    return reasons


def is_secret(text: str) -> bool:
    return bool(secret_reasons(text))
