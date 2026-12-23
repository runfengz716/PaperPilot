"""Literal safeguards shared by reports and evidence-based answers."""

import json
import re
import unicodedata


def read_page_cache(path):
    """Validate page labels and structure, including older, longer excerpts."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(value, list) or len(value) != 2:
        return None
    depth, pages = value
    if depth not in ("full", "excerpt") or not isinstance(pages, dict) or not pages:
        return None
    for key, text in pages.items():
        if not re.fullmatch(r"第(?:[1-9]|[1-4][0-9]|5[0-5])页", key):
            return None
        if not isinstance(text, str) or not text.strip():
            return None
    if depth == "full":
        if set(pages) != {f"第{i + 1}页" for i in range(len(pages))} or sum(map(len, pages.values())) > 17000:
            return None
    elif len(pages) > 8 or any(len(text) > 20000 for text in pages.values()):
        return None
    return depth, pages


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
