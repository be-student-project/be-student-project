from __future__ import annotations
import re

_RE_THINK = re.compile(r"<\s*think\s*>.*?<\s*/\s*think\s*>", re.DOTALL | re.IGNORECASE)
_PATTERNS = [
    r"(?is)^\s*(thought|reasoning|chain\s*of\s*thought)\s*:\s*.*?(?=\n\n|\Z)",
    r"(?is)\b(let'?s\s+think\s+step\s+by\s+step)\b.*?(?=\n\n|\Z)",
    r"(?is)\b(internal\s*(notes?|monologue|scratchpad))\b.*?(?=\n\n|\Z)",
]

def sanitize_text(text: str) -> str:
    if not text:
        return text
    out = _RE_THINK.sub("", text)
    for p in _PATTERNS:
        out = re.sub(p, "", out)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out
