"""Get one JSON object out of model text.

Models are asked for "JSON only" and usually comply, but real runs have produced
a code fence around the object, a sentence before it, and (2026-11-18) one
extra closing brace after it. `extract_json` tolerates all three, and refuses
anything that is not a single JSON object.
"""
from __future__ import annotations

import json
import re


class JSONExtractError(ValueError):
    pass


_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


def extract_json(text: str) -> dict:
    """Return the first complete JSON object in `text`."""
    if not isinstance(text, str) or not text.strip():
        raise JSONExtractError("empty response")
    cleaned = _FENCE.sub("", text.strip())
    decoder = json.JSONDecoder()
    start = cleaned.find("{")
    while start != -1:
        try:
            obj, _end = decoder.raw_decode(cleaned, start)   # stops at the end of the object: trailing junk is ignored
        except json.JSONDecodeError:
            start = cleaned.find("{", start + 1)
            continue
        if isinstance(obj, dict):
            return obj
        start = cleaned.find("{", start + 1)
    raise JSONExtractError("no JSON object found in the response")
