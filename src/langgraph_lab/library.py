"""The concepts as a small searchable library, with an embedding that needs no model."""

from __future__ import annotations

import hashlib
import math
import re
import tomllib
from collections import Counter
from functools import cache
from pathlib import Path
from typing import Any

DIMENSIONS = 512
STOP = set(
    """a an and are as at be by can do does for from how i if in is it its me my not of on or
    should so than that the their then there this to use used what when where which who why
    will with you your about explain tell difference between""".split()  # noqa: SIM905
)


def _stem(word: str) -> str:
    for ending in ("ing", "ies", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def embed(texts: list[str]) -> list[list[float]]:
    """A toy embedding: hashed words and word parts.

    Texts with the same words get similar vectors. A real embedding model also puts texts with
    the same *meaning* close together, which this one cannot do.
    """
    vectors = []
    for text in texts:
        vector = [0.0] * DIMENSIONS
        for word, count in Counter(_words(text)).items():
            pieces = [(word, 1.0)] + [(word[i : i + 4], 0.25) for i in range(len(word) - 3)]
            for piece, weight in pieces:
                slot = int.from_bytes(hashlib.md5(piece.encode()).digest()[:4]) % DIMENSIONS
                vector[slot] += weight * (1 + math.log(count))
        length = math.sqrt(sum(x * x for x in vector)) or 1.0
        vectors.append([x / length for x in vector])
    return vectors


@cache
def concepts() -> dict[str, dict[str, Any]]:
    data = tomllib.loads((Path(__file__).parent / "concepts.toml").read_text())
    for key, concept in data.items():
        concept["id"] = key
        concept["url"] = f"https://docs.langchain.com/oss/python/{concept['docs']}"
    return data


def _words(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"\w+", text.lower()) if w not in STOP]


@cache
def _index() -> tuple[list[tuple[dict[str, Any], Counter[str]]], dict[str, float]]:
    entries = []
    for concept in concepts().values():
        # The name counts more than the text, and the first sentence more than the rest.
        weighted = (
            [concept["name"]] * 4 + [concept["short"]] * 2 + [concept["how"], concept["trap"]]
        )
        entries.append((concept, Counter(_words(" ".join(weighted)))))
    seen = Counter(word for _, words in entries for word in words)
    rarity = {word: math.log(1 + len(entries) / count) for word, count in seen.items()}
    return entries, rarity


def search(query: str, limit: int = 3) -> list[dict[str, Any]]:
    """Keyword search over the concepts. The score says how much of the query was found, 0 to 1.

    Words that occur in few concepts count more. It knows no synonyms: "pause" does not find
    "interrupt". The RAG lab uses exactly this weakness to show why a query gets rewritten.
    """
    entries, rarity = _index()
    asked = set(_words(query))
    best = sum(rarity.get(word, max(rarity.values())) for word in asked) or 1.0
    scored = []
    for concept, words in entries:
        found = sum(rarity[w] * words[w] / (words[w] + 1.5) for w in asked if w in words)
        name = set(_words(concept["name"]))
        named = len(asked & name) / len(name)  # Asking for a thing by its name should find it.
        scored.append((0.7 * found / best + 0.3 * named, concept))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [
        {
            "id": c["id"],
            "title": c["name"],
            "url": c["url"],
            "text": f"{c['short']} {c['how']} Common mistake: {c['trap']}",
            "score": round(score, 2),
        }
        for score, c in scored[:limit]
        if score > 0
    ]
