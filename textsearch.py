"""Qidiruv uchun matnni normallashtirish va FTS5 so'rovini yasash.

Maqsad: foydalanuvchi "uber", "Über", "ueber" yoki "strasse"/"straße" deb yozsa ham topilsin;
o'zbekcha tutuq belgisi (o', oʻ, o‘) farq qilmasin.
"""
import re
import unicodedata
from difflib import get_close_matches

_APOSTROPHES = re.compile(r"[‘’ʻʼ`´']")
_NON_WORD = re.compile(r"[\W_]+", re.UNICODE)

MAX_TOKENS = 8


def normalize(text: str | None) -> str:
    """Kichik harf, diakritiksiz (ä->a, ö->o, ü->u, ß->ss), tutuq belgisiz, faqat so'zlar."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", text).lower().replace("ß", "ss")
    t = _APOSTROPHES.sub("", t)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = _NON_WORD.sub(" ", t)
    return t.strip()


def tokens_of(norm: str) -> list[str]:
    return norm.split()[:MAX_TOKENS]


def with_folded(norm: str) -> str:
    """Indeks uchun: 'ueberraschung' so'ziga 'uberraschung' ni ham qo'shadi, shunda 'Überraschung' ham topadi."""
    extra = [v for token in norm.split() for v in token_variants(token)[1:]]
    return " ".join([norm, *dict.fromkeys(extra)]) if extra else norm


def token_variants(token: str) -> list[str]:
    """'maenner' deb yozilsa 'manner' ham sinab ko'riladi (ae/oe/ue -> a/o/u)."""
    variants = [token]
    alt = token.replace("ae", "a").replace("oe", "o").replace("ue", "u")
    if alt != token:
        variants.append(alt)
    return variants


def build_match(norm: str, mode: str = "and") -> str:
    """FTS5 MATCH ifodasi. Har bir so'z prefiks sifatida qidiriladi: 'kuhl' -> 'kuhlschrank'."""
    groups: list[str] = []
    for token in tokens_of(norm):
        variants = token_variants(token)
        parts = " OR ".join(f'"{v}"*' for v in variants)
        groups.append(f"({parts})" if len(variants) > 1 else parts)
    if not groups:
        return ""
    joiner = " AND " if mode == "and" else " OR "
    return joiner.join(groups)


def like_patterns(norm: str) -> list[str]:
    """Qismiy moslik (so'z o'rtasida): 'bahn' -> 'strassenbahn'."""
    return [f"%{t}%" for t in tokens_of(norm)]


def build_blob(*parts: str | None) -> str:
    return with_folded(normalize(" ".join(p for p in parts if p)))


def did_you_mean(norm: str, vocabulary: set[str]) -> str | None:
    """Xato yozilgan so'zni lug'atdan eng yaqin so'z bilan almashtirib, tuzatilgan so'rovni qaytaradi."""
    if not vocabulary:
        return None
    vocab_list = sorted(vocabulary)
    corrected: list[str] = []
    changed = False
    for token in tokens_of(norm):
        if token in vocabulary or len(token) < 3:
            corrected.append(token)
            continue
        match = get_close_matches(token, vocab_list, n=1, cutoff=0.72)
        if match:
            corrected.append(match[0])
            changed = True
        else:
            corrected.append(token)
    return " ".join(corrected) if changed else None
