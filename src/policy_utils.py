from __future__ import annotations

from .settings import TAG_BLACKLIST, TAG_GREYLIST


def split_lists_by_policy(tags):
    """
    Повертає (bad, grey) як списки пар (pattern, matched_tag).
    - bad => стоп (чорний список)
    - grey => мод-черга (сірий список)
    """
    tags = [t.lower() for t in tags]
    bad = [(b, t) for b in TAG_BLACKLIST for t in tags if b in t]
    grey = [(g, t) for g in TAG_GREYLIST for t in tags if g in t]
    return bad, grey


def filter_by_similarity(sn_results, threshold: float):
    """Відсікає результати SauceNAO нижче threshold (якщо similarity присутня)."""
    filtered = []
    for r in sn_results:
        sim = r.get("similarity")
        if sim is None:
            filtered.append(r)
            continue
        try:
            if float(sim) >= threshold:
                filtered.append(r)
        except Exception:
            filtered.append(r)
    return filtered
