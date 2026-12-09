import re


import unicodedata


from functools import lru_cache


from babel import Locale


GENERIC_REMOTE_MARKERS = {
    "remote",
    "full remote",
    "100 remote",
    "teletravail",
    "teletravail hybride",
    "wfh",
    "work from home",
    "remote france",
    "remote spain",
    "remote espagne",
    # Variantes espagnoles — mêmes garanties : jamais suffisantes seules
    # pour résoudre une destination, même listées dans accepted_locations.
    # _norm() supprime les accents ("híbrido" -> "hibrido", "españa" ->
    # "espana"), donc les entrées ci-dessous couvrent aussi bien les formes
    # accentuées que non accentuées telles qu'elles apparaissent dans un
    # texte scrapé réel.
    "remoto",
    "remoto espana",
    "teletrabajo",
    "hibrido",
}


def _norm(text):
    """Accent-insensitive normalization: lowercase + strip accents + punct→space."""
    text = unicodedata.normalize("NFD", str(text).lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _contains(haystack_norm, needle_norm):
    if not needle_norm:
        return False
    pattern = r"(?<![a-z0-9])" + re.escape(needle_norm) + r"(?![a-z0-9])"
    return re.search(pattern, haystack_norm) is not None


@lru_cache(maxsize=1)
def _outside_names():
    names = {"texas", "usa", "uk", "etats unis", "reunion", "la reunion",
             "auvergne rhone alpes", "nouvelle aquitaine", "pays de la loire", "normandie",
             "bretagne", "occitanie", "centre val de loire", "grand est", "hauts de france",
             "provence alpes cote d azur", "bourgogne franche comte", "corse"}
    for language in ("fr", "en"):
        for code, name in Locale.parse(language).territories.items():
            if len(code) == 2 and code != "FR":
                names.add(_norm(name))
    return names


def strict_idf(destinations):
    return (len(destinations) == 1 and destinations[0].get('strict_area') is True
            and destinations[0].get('id') in {'idf', 'ile_de_france'})


def _strict_match(text, dest):
    """Les indications explicites priment sur un nom de commune homonyme."""
    normal = _norm(text)
    allowed = {_norm(x) for x in dest.get("accepted_locations", [])}
    departments = {x for x in allowed if re.fullmatch(r"[0-9]{2}", x)}
    codes = re.findall(r"(?<![\w])([0-9]{5}|[0-9]{2}|2[ab])(?![\w]|\s*%)", text.lower())
    prefixes = {code[:2] for code in codes}
    outside = any(_contains(normal, name) for name in _outside_names())
    if outside or (departments and prefixes - departments):
        return None, "outside_area"
    if departments & prefixes:
        return sorted(departments & prefixes)[0], "geographic_match"
    hits = [term for term in dest.get("accepted_locations", [])
            if _norm(term) not in GENERIC_REMOTE_MARKERS and _contains(normal, _norm(term))]
    if hits and all(_norm(term) in {"montreuil", "saint denis", "chatillon"} for term in hits):
        return None, "ambiguous_city"
    return (hits[0], "geographic_match") if hits else (None, "no_keyword_match")


def match_location(location_text, destinations):
    """Match a real (scraped) location string against configured destinations.

    destinations: list of dicts with at least 'id' and 'accepted_locations'
                  (shape of candidate_profile.yaml's search_locations entries).

    Returns a dict:
        normalized_location_id : destination id, or None
        status                  : "matched" | "ambiguous" | "unknown"
        reason                  : short code explaining the outcome
        matched_term            : the accepted_locations entry that matched
                                   (only set when status == "matched")

    A destination is only matched via a *geographic* accepted_locations
    entry (a real city/region name). Entries that are purely generic remote
    markers (see GENERIC_REMOTE_MARKERS) never resolve a destination on
    their own — validated decision: no automatic remote→city assignment
    without an accompanying geographic hint in the text.
    """
    if not location_text or not str(location_text).strip():
        return {
            "normalized_location_id": None,
            "status": "unknown",
            "reason": "empty_location",
            "matched_term": None,
        }

    text_norm = _norm(location_text)

    if strict_idf(destinations):
        dest = destinations[0]
        term, reason = _strict_match(str(location_text), dest)
        return {"normalized_location_id": dest["id"] if term else None,
                "status": "matched" if term else "unknown", "reason": reason, "matched_term": term}

    geo_hits = []
    remote_hits = []

    for dest in destinations:
        dest_id = dest.get("id")
        for term in dest.get("accepted_locations", []):
            term_norm = _norm(term)
            if not _contains(text_norm, term_norm):
                continue
            if term_norm in GENERIC_REMOTE_MARKERS:
                remote_hits.append((dest_id, term))
            else:
                geo_hits.append((dest_id, term))

    geo_dest_ids = {dest_id for dest_id, _ in geo_hits}

    if len(geo_dest_ids) == 1:
        dest_id, term = geo_hits[0]
        return {
            "normalized_location_id": dest_id,
            "status": "matched",
            "reason": "geographic_match",
            "matched_term": term,
        }

    if len(geo_dest_ids) > 1:
        return {
            "normalized_location_id": None,
            "status": "ambiguous",
            "reason": "multiple_destinations_matched",
            "matched_term": None,
        }

    if remote_hits:
        return {
            "normalized_location_id": None,
            "status": "unknown",
            "reason": "ambiguous_remote_no_city",
            "matched_term": None,
        }

    return {
        "normalized_location_id": None,
        "status": "unknown",
        "reason": "no_keyword_match",
        "matched_term": None,
    }
