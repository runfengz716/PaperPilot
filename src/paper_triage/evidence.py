"""Literal safeguards shared by reports and evidence-based answers."""

import re
import unicodedata


def numbers(text):
    # A minus sign, scientific exponent or percent sign changes the claim.
    normalized = unicodedata.normalize("NFKC", text).replace("−", "-")
    tokens = re.findall(
        r"(?:[+-]\s*)?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?(?:\s*[%‰×])?",
        normalized,
    )
    return {re.sub(r"\s+", "", token) for token in tokens}


def unsafe_text(text):
    if any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in text):
        return True
    return bool(re.search(r"https?://|www\.|\]\(", unicodedata.normalize("NFKC", text), re.IGNORECASE))
