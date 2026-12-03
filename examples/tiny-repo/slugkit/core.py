import re


def slugify(text: str) -> str:
    """Lowercase, strip punctuation, and join words with dashes."""
    text = re.sub(r"[^\w\s-]", "", text.lower()).strip()
    return text.replace(" ", "-")
