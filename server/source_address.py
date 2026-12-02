"""One address for UNETI AI's own code and files: GitHub (0.685.0).

GitHub answers from GitHub, then GitLab, then a Cloudflare R2 copy, so UNETI AI keeps working when one provider
is down or locks the account. Connections saved before the move, and Store packs built before it, still carry the old
GitHub addresses of UNETI AI's own repositories; `rewrite` turns those into GitHub ones when a connector starts,
so nothing has to be reinstalled. Other people's GitHub addresses are left alone.
"""
import re

BASE = "https://github.com"
_PREFIXES = (
    ("https://raw.githubusercontent.com/uneti-ai/uneti-ai/main/", "https://raw.githubusercontent.com/uneti-ai/uneti-ai/main/"),
    ("https://raw.githubusercontent.com/blogminhquy/javis-store/main/", "https://raw.githubusercontent.com/blogminhquy/javis-store/main/"),
)
_TAG_ARCHIVE = re.compile(r"https://codeload\.github\.com/blogminhquy/(javis-zalo|javis-store)/tar\.gz/refs/tags/"
                          r"(v?[0-9A-Za-z._-]+)")


def rewrite(value):
    """`value` with every old GitHub address of a UNETI AI repository replaced; anything else comes back unchanged."""
    if not isinstance(value, str) or "github" not in value:
        return value
    for old, new in _PREFIXES:
        value = value.replace(old, new)
    return _TAG_ARCHIVE.sub(lambda m: f"https://github.com/blogminhquy/{m.group(1)}/archive/{m.group(2)}.tar.gz", value)
