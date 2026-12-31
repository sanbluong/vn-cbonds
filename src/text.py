"""Text helpers shared by every layer (pure: no file, network or command-line access)."""
import re
import unicodedata


def fold(text):
    """Lower-case and strip Vietnamese diacritics (đ -> d), one character in -> one character out,
    so positions found in the folded text are valid in the original."""
    out = []
    for ch in str(text):
        if ch in "đĐ":
            out.append("d")
            continue
        d = unicodedata.normalize("NFD", ch)
        out.append(d[0].lower() if d else ch.lower())
    return "".join(out)


def norm_code(code):
    """Bond code key: no spaces, upper case."""
    return re.sub(r"\s+", "", str(code)).upper()


def is_checked(v):
    """True when a person marked the row of a hand-kept table as checked."""
    return str(v).strip().lower() in ("y", "yes", "x")


def name_key(s):
    """Issuer-name key for sector lookups: spaces collapsed, lower case (ledger and bond master)."""
    return re.sub(r"\s+", " ", str(s)).strip().lower()
