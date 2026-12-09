import re


import unicodedata


from datetime import datetime


import yaml


from collections import Counter


from pathlib import Path


from app.src.io_utils import serialized, invalidate_matching, matching_marker


from app.src.matching import location_matcher


from app.src.io_utils import atomic_write_json, atomic_write_csv, safe_read_json


PROFILE_PATH = "app/config/candidate_profile.yaml"


JOBS_PATH = "app/data/jobs/jobs_raw.json"


TRACKING_PATH = "app/data/tracking.csv"


SELECTED_JOBS_PATH = "app/data/jobs/selected_jobs.json"


AUTO_DECISIONS_PATH = "app/data/jobs/auto_decisions.json"


MIN_SCORE = 40


MANUAL_STATUSES = {"ignored", "applied", "already_applied", "rejected_by_company", "manually_rejected"}


TITLE_EXCLUDE_KEYWORDS = [
    "freelance",
    "architecte",
    "architect",
    "stage",
    "internship",
    "alternance",
    "alternant",
    "apprenti",
    "formation",
    # Espagne — équivalents stage/alternance/apprenti (étape Espagne). "arquitecto"/
    # "arquitecta" rejoignent architecte/architect ici plutôt que SENIOR_TITLE_KEYWORDS,
    # pour rester cohérent avec le placement existant de ce concept.
    "practicas",
    "becario",
    "becaria",
    "beca",
    "aprendiz",
    "arquitecto",
    "arquitecta",
]


SENIOR_TITLE_KEYWORDS = [
    "senior",
    "expert",
    "lead",
    "tech lead",
    "techlead",
    "principal",
    "staff",
    "manager",
    "confirme",
    "confirmee",
    "experimente",
    "experienced",
    "head of",
    "responsable",
    "directeur",
    "director",
    # Espagne (étape Espagne) — "senior"/"lead"/"staff"/"manager"/"responsable"/
    # "director"/"expert" couvrent déjà l'espagnol tel quel (anglicismes ou mots
    # identiques FR/ES) ou via _norm() (sénior -> senior). Composés du type
    # "consultor senior"/"ingeniero senior"/etc. sont déjà couverts par "senior" seul
    # (sous-chaîne) — pas ajoutés séparément pour ne pas dupliquer inutilement.
    # "sr" : abbréviation de seniorité très répandue dans les offres tech ES/LatAm ;
    # risque de faux positif reconnu (peut aussi être l'honorifique "Sr." = "Monsieur")
    # mais peu probable dans un TITRE d'offre (vs. une formule de politesse) — accepté.
    "sr",
    "lider",
    "jefe",
    "jefa",
    "gerente",
    "directora",
    "experto",
    "experta",
    "experimentado",
    "experimentada",
]


_RANGE_PATTERNS = [
    # French
    r'(\d+)\s+a\s+(\d+)\s+an',                            # "2 à 3 ans" → "2 a 3 ans"
    r'entre\s+(\d+)\s+et\s+(\d+)\s+an',                   # "entre 2 et 3 ans"
    r'(\d+)\s+(\d+)\s+an\w*\b',                            # "2-3 ans" → "2 3 ans"
    # English
    r'(\d+)\s+to\s+(\d+)\s+year',                         # "2 to 3 years"
    r'(\d+)\s+and\s+(\d+)\s+year',                        # "2 and 3 years"
    r'(\d+)\s+(\d+)\s+year\w*\b',                          # "2-3 years" → "2 3 years"
    # Spanish — "X a Y años" et "X-Y años" sont DÉJÀ couverts par les deux patterns
    # génériques ci-dessus ("(\d+)\s+a\s+(\d+)\s+an" et "(\d+)\s+(\d+)\s+an\w*\b" :
    # "a" espagnol = "a" français après strip d'accent, "años" commence par "an" comme
    # "ans" ; le tiret de "3-5 años" devient un espace via _norm()). Chevauchement
    # intentionnel, testé explicitement (voir _test_experience_analysis) plutôt que
    # dupliqué en un pattern ES séparé.
    r'entre\s+(\d+)\s+y\s+(\d+)\s+ano',                   # "entre 2 y 3 años"
]


_MIN_PATTERNS = [
    # French — keyword-anchored (no ambiguity, no lookbehind needed)
    r'au moins\s+(\d+)\s+an',                              # "au moins 4 ans"
    r'minimum\s+(\d+)\s+an',                               # "minimum 4 ans"
    r'plus\s+de\s+(\d+)\s+an',                             # "plus de 3 ans"
    r'justifi\w*\s+d\s+au\s+moins\s+(\d+)',                # "justifiez d'au moins 4"
    r'd\s+experience\s+(?:de\s+)?(\d+)\s+an',              # "d'expérience de 4 ans"
    r'experience\s+(?:de\s+)?(\d+)\s+an',                  # "expérience de 4 ans"
    # French — leading digit (lookbehind guards against range upper-bound capture)
    r'(?<!\d )(\d+)\s+an\w*\s+minimum',                    # "4 ans minimum"
    r'(?<!\d )(\d+)\s+an\w*\s+d\s+experience',             # "4 ans d'expérience"
    r'(?<!\d )(\d+)\s+ans?\s+(?:en|dans|sur)\b',           # "4 ans en DevOps"
    # English — keyword-anchored
    r'at\s+least\s+(\d+)\s+year',                          # "at least 4 years"
    r'minimum\s+(\d+)\s+year',                             # "minimum 4 years"
    # English — leading digit (lookbehind)
    r'(?<!\d )(\d+)\s+year\w*\s+minimum',                  # "4 years minimum"
    r'(?<!\d )(\d+)\s+year\w*\s+of\s+exp',                 # "4 years of experience"
    r'(?<!\d )(\d+)\s+year\w*\s+experience',               # "4 years experience"
    r'(?<!\d )(\d+)\s+year\w*\s+(?:in|on|with)\b',         # "4 years in DevOps"
    # Spanish — keyword-anchored
    r'al\s+menos\s+(\d+)\s+ano',                           # "al menos 3 años"
    r'minimo\s+(?:de\s+)?(\d+)\s+ano',                     # "mínimo 3 años" / "mínimo de 3 años"
    r'mas\s+de\s+(\d+)\s+ano',                             # "más de 3 años"
    r'experiencia\s+(?:\w+\s+)?de\s+(\d+)\s+ano',          # "experiencia (mínima/demostrable) de 3 años"
    r'se\s+requiere\w*\s+(?:experiencia\s+de\s+)?(\d+)\s+anos?',  # "se requieren 3 años" / "se requiere experiencia de 3 años"
    # Spanish — leading digit (lookbehind, same rationale as French above)
    r'(?<!\d )(\d+)\s+anos?\s+de\s+experiencia',           # "3/5 años de experiencia" (+ "+3 años"/"3+ años" une fois le "+" réduit en espace par _norm)
    r'(?<!\d )(\d+)\s+anos?\s+(?:en|como)\b',              # "3 años en un puesto similar" / "3 años como DevOps"
]


DEFAULT_MAX_EXPERIENCE_YEARS = 2


SKILL_MATCH_MODES = ("substring", "word")


def _matching_cfg(profile):
    cfg = (profile or {}).get("matching")
    return cfg if isinstance(cfg, dict) else {}


def get_max_experience_years(profile):
    """Expérience maximale exigée acceptée (en années). Valeur invalide -> défaut."""
    value = _matching_cfg(profile).get("max_experience_years", DEFAULT_MAX_EXPERIENCE_YEARS)
    if isinstance(value, bool) or not isinstance(value, int) or not (0 <= value <= 15):
        return DEFAULT_MAX_EXPERIENCE_YEARS
    return value


def _profile_list(profile, key, default):
    """Liste de mots-clés du profil si elle est fournie (même vide), sinon `default`."""
    value = _matching_cfg(profile).get(key)
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    return default


def get_title_exclude_keywords(profile):
    return _profile_list(profile, "title_exclude_keywords", TITLE_EXCLUDE_KEYWORDS)


def get_senior_title_keywords(profile):
    return _profile_list(profile, "senior_title_keywords", SENIOR_TITLE_KEYWORDS)


def get_skill_match_mode(profile):
    mode = str(_matching_cfg(profile).get("skill_match", "substring")).strip().lower()
    return mode if mode in SKILL_MATCH_MODES else "substring"


DEFAULT_UNWANTED_SKILL_PENALTY = 15


def get_experience_tolerance_years(profile):
    """Années AU-DELÀ de max_experience_years encore acceptées, plafonnées à
    "review" (jamais "selected"). Défaut 0 = règle historique (rejet direct)."""
    value = _matching_cfg(profile).get("experience_tolerance_years", 0)
    if isinstance(value, bool) or not isinstance(value, int) or not (0 <= value <= 10):
        return 0
    return value


def get_unwanted_skills(profile):
    return _profile_list(profile, "unwanted_skills", [])


def get_unwanted_skill_penalty(profile):
    value = _matching_cfg(profile).get("unwanted_skill_penalty", DEFAULT_UNWANTED_SKILL_PENALTY)
    if isinstance(value, bool) or not isinstance(value, int) or not (0 <= value <= 100):
        return DEFAULT_UNWANTED_SKILL_PENALTY
    return value


_NEGATION_BEFORE = {
    "aucune", "aucun", "pas", "sans", "ni", "non", "no", "not", "without", "nor",
    "neither", "ningun", "ninguna", "sin",
}


_NEGATION_AFTER = (
    "non requis", "non requise", "non obligatoire", "non necessaire",
    "pas requis", "pas requise", "pas obligatoire", "pas necessaire", "pas indispensable",
    "not required", "not needed", "not necessary", "not mandatory",
    "no requerido", "no necesario", "no imprescindible",
)


_NEGATION_WINDOW_BEFORE = 5   # mots


_NEGATION_WINDOW_AFTER = 5


def find_unwanted_skills(text, keywords):
    """Technologies non souhaitées citées dans `text`, hors négation.

    Retourne (trouvées, ignorées_car_niées) — deux listes de mots-clés du profil.
    Comparaison par MOT ENTIER (« java » ne matche pas « javascript »), sans
    accents. Une occurrence est ignorée si, dans la même phrase, un mot de
    négation la précède de peu (« aucune expérience en Java requise », « pas de
    SAP », « sans Java ») ou une formule négative la suit (« Java non requis »,
    « Java not required »). Une technologie est « trouvée » dès qu'UNE de ses
    occurrences n'est pas niée."""
    found, negated = [], []
    if not keywords or not text:
        return found, negated
    sentences = [_norm(s) for s in re.split(r"[.!?;\n•]+", str(text))]
    for kw in keywords:
        k = _norm(kw)
        if not k:
            continue
        pattern = re.compile(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])")
        hit = neg = False
        for sent in sentences:
            for m in pattern.finditer(sent):
                before = sent[:m.start()].split()[-_NEGATION_WINDOW_BEFORE:]
                after = " ".join(sent[m.end():].split()[:_NEGATION_WINDOW_AFTER])
                if any(w in _NEGATION_BEFORE for w in before) or any(
                        p in after for p in _NEGATION_AFTER):
                    neg = True
                else:
                    hit = True
        if hit:
            found.append(kw)
        elif neg:
            negated.append(kw)
    return found, negated


def _word_in(text_normalized, keyword):
    k = normalize(keyword)
    if not k:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", text_normalized) is not None


def count_skill_hits(text, keywords, profile):
    """Comptage des compétences (must_have / nice_to_have).

    Mode "substring" (défaut, historique) : "sql" est trouvé dans "postgresql",
    mais aussi "excel" dans "excellent". Mode "word" : mot entier uniquement —
    recommandé pour les compétences courtes (excel, sql, bi, kpi…)."""
    if get_skill_match_mode(profile) == "word":
        t = normalize(text)
        return sum(1 for k in keywords if _word_in(t, k))
    return count_hits(text, keywords)


def _norm(text):
    """Accent-insensitive normalization: normalize() + punct→space (word-boundary regex use)."""
    text = re.sub(r"[^\w\s]", " ", normalize(text))
    return re.sub(r"\s+", " ", text).strip()


_FRENCH_MONTHS = {
    "janvier": 1, "fevrier": 2, "mars": 3, "avril": 4,
    "mai": 5, "juin": 6, "juillet": 7, "aout": 8,
    "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12,
}


def _parse_published_days_ago(text):
    """Parse a publication date/age string → integer days ago, or None.

    Handles French/English relative strings and absolute French dates (WTTJ).
    Returns None if text is empty or unparseable — callers treat that as neutral.
    """
    if not text:
        return None
    t = _norm(text)

    # "au cours des 24 dernières heures" / similar
    if "24" in t and ("heure" in t or "hour" in t):
        return 0

    # Hours → same day
    if re.search(r'\d+\s*(?:heure|hour)', t):
        return 0

    # Days: "il y a X jours", "X days ago", "publié il y a X jours"
    m = re.search(r'(\d+)\s*(?:jour|day)', t)
    if m:
        return int(m.group(1))

    # Weeks
    m = re.search(r'(\d+)\s*(?:semaine|week)', t)
    if m:
        return int(m.group(1)) * 7

    # Months
    m = re.search(r'(\d+)\s*(?:mois|month)', t)
    if m:
        return min(int(m.group(1)) * 30, 365)

    # Absolute French date "7 mai 2026" (accent-stripped by _norm)
    m = re.search(r'(\d{1,2})\s+([a-z]+)\s+(\d{4})', t)
    if m:
        month = _FRENCH_MONTHS.get(m.group(2))
        if month:
            from datetime import date as _date
            try:
                pub = _date(int(m.group(3)), month, int(m.group(1)))
                return max(0, (_date.today() - pub).days)
            except ValueError:
                pass

    return None


def _recency_bucket(days_ago):
    if days_ago is None:
        return "unknown"
    if days_ago <= 2:
        return "fresh"
    if days_ago <= 7:
        return "recent"
    if days_ago <= 14:
        return "normal"
    if days_ago <= 30:
        return "old"
    return "very_old"


def _freshness_bonus(days_ago):
    """Score adjustment based on publication age."""
    if days_ago is None:
        return 0
    if days_ago <= 2:
        return 10
    if days_ago <= 7:
        return 5
    if days_ago <= 14:
        return 2
    if days_ago <= 30:
        return 0
    return -5


def load_profile(path):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_jobs(path):
    """Lecture sûre : un jobs_raw.json corrompu lève CorruptJSONError (voir
    io_utils) plutôt que d'être traité silencieusement comme une liste vide.
    Fichier absent -> [] (rien à analyser, pas une erreur)."""
    from app.src.backlog import read_jobs
    return read_jobs(path)


def save_selected_jobs(path, jobs):
    atomic_write_json(path, jobs)


def normalize(text):
    """Lowercase + accent-insensitive (NFD strip) + whitespace-collapse.
    Accent-insensitive since l'étape Espagne : un mot-clé accentué ('mínimo', 'años',
    'prácticas'...) doit matcher indifféremment un texte scrapé accentué ou non
    (dépend de l'encodage de la source). Pas de strip de ponctuation ici (contrairement
    à _norm()) — inutile pour les listes de mots-clés profil, et ça éviterait de changer
    la façon dont "ci/cd" matche pour rien."""
    text = unicodedata.normalize("NFD", str(text).lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", text).strip()


def contains_any(text, keywords):
    text = normalize(text)
    return any(normalize(k) in text for k in keywords)


def count_hits(text, keywords):
    text = normalize(text)
    return sum(1 for k in keywords if normalize(k) in text)


def is_invalid_job_page(job):
    title = normalize(job.get("title", ""))
    description = normalize(job.get("description", ""))
    invalid_markers = [
        "vérification supplémentaire requise",
        "verification supplementaire requise",
        "additional verification required",
        "security check",
        "captcha",
        "robot",
        "page introuvable",
        "ce site est inaccessible"
    ]
    return any(marker in title or marker in description for marker in invalid_markers)


def has_senior_title(title, keywords=None):
    """True if the job title contains a seniority keyword (word-boundary, accent-insensitive).

    `keywords` : liste du profil (matching.senior_title_keywords) ; None = liste
    historique SENIOR_TITLE_KEYWORDS. Chaque mot-clé passe par _norm(), donc
    "confirmé" et "confirme" sont équivalents."""
    t = _norm(title)
    for kw in (SENIOR_TITLE_KEYWORDS if keywords is None else keywords):
        kw = _norm(kw)
        if not kw:
            continue
        pattern = r'(?<![a-z])' + re.escape(kw) + r'(?![a-z])'
        if re.search(pattern, t):
            return True
    return False


def analyze_experience(description, max_years=DEFAULT_MAX_EXPERIENCE_YEARS, tolerance=0):
    """
    Detects explicit experience requirement in the description.

    Rules (N = max_years, profil matching.max_experience_years, défaut 2 ;
           T = tolerance, matching.experience_tolerance_years, défaut 0) :
      Range patterns (two numbers): lower <= N-1 → ok | lower == N → borderline
                                    | N < lower <= N+T → stretch | lower > N+T → too_high
      Min patterns (one number):    year <= N → ok | N < year <= N+T → stretch | year > N+T → too_high
    Avec N = 2 et T = 0 (défauts) : exactement la règle historique
      (range : <=1 ok, 2 borderline, >=3 too_high ; min : <=2 ok, >=3 too_high).
    "stretch" = au-dessus du profil mais dans la tolérance : jamais rejeté,
    plafonné à "review" par classify_job().

    Min-pattern matches whose start position falls within a range match's span are skipped:
    this prevents e.g. the "3" in "2 à 3 ans d'expérience" (normalized "2 a 3 ans d experience")
    from being captured by a min pattern as a standalone "3 ans" minimum.

    Returns a dict:
      decision : "ok" | "borderline" | "too_high" | "unknown"
      years    : int or None (the deciding year value)
      matched  : matched text snippet (normalized form)
      reason   : short reason code
    """
    text = _norm(description)
    decisions = []   # list of (priority, decision, years, matched)
    range_spans = [] # list of (start, end) for each range match found

    # 1. Range patterns — two capture groups: (lower, upper)
    for pattern in _RANGE_PATTERNS:
        for match in re.finditer(pattern, text):
            try:
                lower = int(match.group(1))
                upper = int(match.group(2))
                if not (1 <= lower <= 15 and lower < upper):
                    continue
                range_spans.append((match.start(), match.end()))
                if lower <= max_years - 1:
                    decisions.append((1, "ok",         lower, match.group(0)))
                elif lower == max_years:
                    decisions.append((2, "borderline", lower, match.group(0)))
                elif lower <= max_years + tolerance:
                    decisions.append((2.5, "stretch",  lower, match.group(0)))
                else:
                    decisions.append((3, "too_high",   lower, match.group(0)))
            except (ValueError, IndexError):
                pass

    # 2. Min patterns — single capture group: the minimum required years.
    # Skip any match whose start position falls inside an already-found range span.
    for pattern in _MIN_PATTERNS:
        for match in re.finditer(pattern, text):
            try:
                years = int(match.group(1))
                if not (1 <= years <= 15):
                    continue
                if any(rs <= match.start() < re for rs, re in range_spans):
                    continue
                if years <= max_years:
                    decisions.append((1, "ok",       years, match.group(0)))
                elif years <= max_years + tolerance:
                    decisions.append((2.5, "stretch", years, match.group(0)))
                else:
                    decisions.append((3, "too_high", years, match.group(0)))
            except (ValueError, IndexError):
                pass

    if not decisions:
        return {"decision": "unknown", "years": None, "matched": "", "reason": "no_pattern_matched"}

    # Take the worst (highest priority) decision found
    _, decision, years, matched_text = max(decisions, key=lambda x: x[0])

    reason_map = {"ok": "junior_ok", "borderline": "borderline_range",
                  "stretch": "within_tolerance", "too_high": "minimum_years"}
    return {"decision": decision, "years": years, "matched": matched_text, "reason": reason_map[decision]}


def has_title_excluded_keywords(title, keywords=None):
    """`keywords` : liste du profil (matching.title_exclude_keywords) ; None =
    liste historique TITLE_EXCLUDE_KEYWORDS. Sous-chaîne, accent-insensible."""
    return contains_any(title, TITLE_EXCLUDE_KEYWORDS if keywords is None else keywords)


UNKNOWN_DESTINATION_ID = "unknown"


UNKNOWN_DESTINATION_LABEL = "Localisation inconnue / à vérifier"


VIE_PLATFORM = "vie"


VIE_DESTINATION_ID = "vie_europe"


VIE_DESTINATION_LABEL = "VIE Europe"


_INCONCLUSIVE_MATCH_STATUSES = {"unknown", "ambiguous"}


def _destination_label(dest_id, destinations_by_id):
    if not dest_id or dest_id == UNKNOWN_DESTINATION_ID:
        return UNKNOWN_DESTINATION_LABEL
    return destinations_by_id.get(dest_id, dest_id)


_DEPT_OR_POSTCODE = re.compile(r"(?<![0-9a-z])(\d{5}|\d{2}|2a|2b|97\d)(?![0-9a-z])")


def _department_codes_outside(location_text, dest_cfg):
    """True si le lieu contient un numéro de département (« Lyon (69) ») ou un
    code postal (« 69003 Lyon ») qui n'appartient PAS aux départements acceptés
    par la destination — c.-à-d. les entrées purement numériques à 2 chiffres de
    accepted_locations. False si aucun code n'est présent (lieu simplement non
    reconnu) ou si la destination ne déclare aucun département."""
    accepted = {str(t).strip().lower() for t in dest_cfg.get("accepted_locations", [])
                if re.fullmatch(r"\d{2}|2[ab]", str(t).strip().lower())}
    if not accepted:
        return False
    codes = {c[:2] if len(c) == 5 else c for c in _DEPT_OR_POSTCODE.findall(_norm(location_text))}
    return bool(codes) and not (codes & accepted)


def _is_remote_only(location_text):
    """Lieu qui ne dit que « télétravail / remote » (sans ville) : reste
    « Localisation non vérifiée », jamais classé hors zone."""
    t = _norm(location_text)
    return any(re.search(r"(?<![a-z0-9])" + re.escape(m) + r"(?![a-z0-9])", t)
               for m in location_matcher.GENERIC_REMOTE_MARKERS)


def _set_location_zone(job, dest_cfg, matched_term):
    """Précise la zone d'une offre confirmée, si la destination déclare
    `core_locations` (ex. Paris intra-muros) : "core" ou "area" (reste de la
    zone, ex. autres départements d'Île-de-France). Affichage uniquement."""
    core = dest_cfg.get("core_locations") or []
    if not core:
        return
    loc = _norm(job.get("location", ""))
    is_core = str(matched_term) in {str(c) for c in core} or any(re.search(r"(?<![a-z0-9])" + re.escape(_norm(c)) + r"(?![a-z0-9])", loc) for c in core if _norm(c))
    job["location_zone"] = "core" if is_core else "area"
    labels = dest_cfg.get("zone_labels") or {}
    job["location_zone_label"] = labels.get(job["location_zone"]) or (
        "zone principale" if is_core else "reste de la zone")
    job["location_matched_term"] = matched_term


def compute_location_fields(job, profile):
    """Détermine destination_id/label et le statut de rattachement géographique d'une offre.

    Mute et retourne `job`, en posant :
        search_location_id, search_location_label : conservés tels quels
            (défaut None — offres WTTJ/legacy sans destination de recherche)
        normalized_location_id  : destination déduite de job["location"]
            (voir location_matcher.match_location)
        location_match_status   : "confirmed" | "location_mismatch" |
            "unverified_location" | "matched_by_location" | "unresolved"
        location_match_reason   : code court expliquant le statut
        destination_id           : destination effective utilisée pour le
            regroupement (source de vérité pour l'export/l'UI à venir)
        destination_label        : libellé lisible de destination_id

    Règles :
      - search_location_id présent (source destination_scoped) :
          * localisation réelle confirme la même destination -> "confirmed",
            destination_id = search_location_id.
          * localisation réelle indique une AUTRE destination connue ->
            "location_mismatch", destination_id = destination RÉELLE
            (l'offre ne doit pas compter pour la destination recherchée).
          * localisation réelle vide/ambiguë/non exploitable ->
            "unverified_location", destination_id reste search_location_id
            (pas de rejet automatique).
      - search_location_id absent (WTTJ, offres legacy) : rattachement
        uniquement a posteriori via la localisation réelle, jamais arbitraire.
          * localisation réelle exploitable -> "matched_by_location".
          * sinon -> "unresolved", destination_id = "unknown".
    """
    job.setdefault("search_location_id", None)
    job.setdefault("search_location_label", None)

    if job.get("platform") == VIE_PLATFORM:
        # Source indépendante : country/city déjà structurés par l'API VIE,
        # aucun besoin (et aucun sens) de deviner via location_matcher.
        job["normalized_location_id"] = None
        job["location_match_status"] = "independent_source"
        job["location_match_reason"] = "vie_independent_source"
        job["destination_id"] = VIE_DESTINATION_ID
        job["destination_label"] = VIE_DESTINATION_LABEL
        return job

    destinations = profile.get("search_locations") or []
    destinations_by_id = {d.get("id"): d.get("label", d.get("id")) for d in destinations}

    match = location_matcher.match_location(job.get("location", ""), destinations)
    job["normalized_location_id"] = match["normalized_location_id"]

    search_id = job["search_location_id"]
    dest_cfg = next((d for d in destinations if d.get("id") == search_id), {}) if search_id else {}

    strict = location_matcher.strict_idf(destinations)
    if strict and not search_id:
        search_id = destinations[0]["id"]
        dest_cfg = destinations[0]
    if search_id:
        if match["status"] == "matched" and match["normalized_location_id"] == search_id:
            job["location_match_status"] = "confirmed"
            job["location_match_reason"] = match["reason"]
            job["destination_id"] = search_id
            _set_location_zone(job, dest_cfg, match.get("matched_term"))
        elif dest_cfg.get("strict_area") and match["reason"] == "outside_area":
            job["location_match_status"] = "location_outside_area"
            job["location_match_reason"] = "outside_area"
            job["destination_id"] = UNKNOWN_DESTINATION_ID
        elif (match["status"] in _INCONCLUSIVE_MATCH_STATUSES and dest_cfg.get("strict_area")
              and match["reason"] == "no_keyword_match"
              and not _is_remote_only(job.get("location", ""))):
            # Destination « zone stricte » (ex. Île-de-France) : un lieu réel,
            # non vide, non « remote », qui ne correspond à AUCUN lieu accepté
            # n'est plus rattaché d'office à la destination recherchée. Une
            # offre lyonnaise remontée par une recherche Paris ne doit pas
            # apparaître comme parisienne.
            outside = _department_codes_outside(job.get("location", ""), dest_cfg)
            job["location_match_status"] = "location_outside_area" if outside else "location_unrecognized"
            job["location_match_reason"] = "department_outside_area" if outside else "not_in_accepted_locations"
            job["destination_id"] = UNKNOWN_DESTINATION_ID
        elif match["status"] == "matched" and match["normalized_location_id"] != search_id:
            job["location_match_status"] = "location_mismatch"
            job["location_match_reason"] = "location_mismatch"
            job["destination_id"] = match["normalized_location_id"]
        elif match["status"] in _INCONCLUSIVE_MATCH_STATUSES:
            job["location_match_status"] = "unverified_location"
            job["location_match_reason"] = match["reason"]
            job["destination_id"] = search_id
    else:
        if match["status"] == "matched":
            job["location_match_status"] = "matched_by_location"
            job["location_match_reason"] = match["reason"]
            job["destination_id"] = match["normalized_location_id"]
        else:
            job["location_match_status"] = "unresolved"
            job["location_match_reason"] = match["reason"]
            job["destination_id"] = UNKNOWN_DESTINATION_ID

    job["destination_label"] = _destination_label(job["destination_id"], destinations_by_id)
    return job


def score_job(job, profile):
    title = normalize(job.get("title", ""))
    location = normalize(job.get("location", ""))
    description = normalize(job.get("description", ""))
    full_text = f"{title} {location} {description}"

    if is_invalid_job_page(job):
        return -999

    score = 0

    if contains_any(title, profile["target_titles"]):
        score += 40
    elif contains_any(description, profile["target_titles"]):
        score += 20

    if contains_any(location, profile["locations"]):
        score += 20
    elif contains_any(description, profile["locations"]):
        score += 10

    if contains_any(full_text, profile["work_modes"]):
        score += 6

    if contains_any(full_text, profile["experience_level"]):
        score += 18

    must_have_hits = count_skill_hits(full_text, profile["must_have_keywords"], profile)
    score += must_have_hits * 10

    nice_hits = count_skill_hits(full_text, profile["nice_to_have_keywords"], profile)
    score += nice_hits * 4

    if has_title_excluded_keywords(title, get_title_exclude_keywords(profile)):
        score -= 35

    if has_senior_title(job.get("title", ""), get_senior_title_keywords(profile)):
        score -= 45

    # Technologies non souhaitées (matching.unwanted_skills) : malus par
    # technologie citée hors négation. Profil sans cette liste : aucun effet.
    unwanted = get_unwanted_skills(profile)
    if unwanted:
        found, _ = find_unwanted_skills(
            f"{job.get('title', '')}\n{job.get('description', '')}", unwanted)
        score -= get_unwanted_skill_penalty(profile) * len(found)

    score += _freshness_bonus(job.get("published_days_ago"))

    return score


def classify_job(job, profile):
    compute_location_fields(job, profile)

    title = normalize(job.get("title", ""))
    description = normalize(job.get("description", ""))
    full_text = f"{title} {normalize(job.get('location', ''))} {description}"

    # 1. Page invalide (captcha, 404, bot detection)
    if is_invalid_job_page(job):
        return "rejected", "invalid_page"

    # 2. Titre exclu : alternance, stage, freelance, architecte
    #    (ou matching.title_exclude_keywords du profil)
    if has_title_excluded_keywords(title, get_title_exclude_keywords(profile)):
        return "rejected", "excluded_title_keyword"

    # 3. Marqueurs senior dans le titre (ou matching.senior_title_keywords)
    if has_senior_title(job.get("title", ""), get_senior_title_keywords(profile)):
        return "rejected", "too_senior"

    # 3 bis. Technologie non souhaitée DANS LE TITRE (hors négation) → rejet.
    #        Dans la description seulement : malus (score_job) + plafond review.
    unwanted = get_unwanted_skills(profile)
    if unwanted:
        in_title, _ = find_unwanted_skills(job.get("title", ""), unwanted)
        in_desc, negated = find_unwanted_skills(job.get("description", ""), unwanted)
        job["unwanted_skills_found"] = sorted(set(in_title) | set(in_desc))
        job["unwanted_skills_negated"] = negated
        if in_title:
            return "rejected", "unwanted_skill_in_title"

    # 4. Expérience explicite > max_experience_years (+ tolérance) → rejet immédiat
    exp = analyze_experience(job.get("description", ""), get_max_experience_years(profile),
                             get_experience_tolerance_years(profile))
    job["_exp"] = exp
    if exp["decision"] == "too_high":
        return "rejected", "experience_too_high"

    # 5. Aucun mot-clé must-have détecté
    must_have_hits = count_skill_hits(full_text, profile["must_have_keywords"], profile)
    if must_have_hits == 0:
        return "rejected", "no_must_have"

    # 6. Score global
    score = score_job(job, profile)
    if score < MIN_SCORE:
        return "rejected", "score_too_low"

    # 7. Arbre de décision selected / review
    has_title_match = (
        contains_any(title, profile["target_titles"])
        or contains_any(description, profile["target_titles"])
    )

    if must_have_hits >= 2 and score >= 70:
        if has_title_match:
            # Localisation réelle confirmée différente de la destination
            # recherchée -> ne compte pas comme "selected" pour cette
            # destination ; downgrade en review, jamais un rejet dur.
            destinations = profile.get("search_locations") or []
            if (location_matcher.strict_idf(destinations)
                    and job.get("location_match_status") in ("unverified_location", "unresolved", "independent_source")):
                return "review", "unverified_location"
            if job.get("location_match_status") == "location_mismatch":
                return "review", "location_mismatch"
            # Zone stricte : lieu hors zone ou non reconnu -> à vérifier
            if job.get("location_match_status") in ("location_outside_area", "location_unrecognized"):
                return "review", job["location_match_status"]
            if job.get("platform") == "linkedin":
                return "review", "linkedin_manual_review"
            # Expérience borderline (2 ans) → downgrade selected → review
            if exp["decision"] == "borderline":
                return "review", "borderline_experience"
            # Expérience au-dessus du profil mais dans la tolérance
            if exp["decision"] == "stretch":
                return "review", "experience_above_profile"
            # Technologie non souhaitée citée dans la description
            if job.get("unwanted_skills_found"):
                return "review", "unwanted_skill_mentioned"
            return "selected", "selected"
        return "review", "missing_target_title"

    if must_have_hits >= 2 and score >= 40:
        return "review", "mid_score"

    if must_have_hits == 1 and score >= 50:
        return "review", "low_must_have"

    return "rejected", "score_too_low"


def _tracking_key(job_id, url, platform):
    return (job_id, "") if platform == "manual" or job_id.startswith("manual-") else (job_id, url)


def load_manual_status_keys(path):
    """Return {(job_id, url): status} for rows with a manual status in tracking.csv."""
    result = {}
    from app.src.backlog import read_tracking
    for row in read_tracking(path):
        status = row.get("status", "").strip().lower()
        if status in MANUAL_STATUSES:
            key = _tracking_key(row.get("job_id", "").strip(), row.get("url", "").strip(), row.get("platform"))
            result[key] = status
    return result


def save_auto_decisions(path, jobs, run_id=None):
    """Écrit les décisions AUTOMATIQUES du matcher dans son propre fichier.

    Remplace append_new_jobs_to_tracking() dans le pipeline (audit 2026-09-11).
    Deux différences de fond avec l'ancien comportement :

    - Ces décisions ne touchent plus tracking.csv, qui redevient le journal des
      seules actions humaines. Une offre `rejected` par le matcher n'apparaît
      donc plus dans l'historique utilisateur.
    - Le fichier est RÉÉCRIT à chaque matching, jamais complété. L'ancien
      tracking.csv était append-only avec une clé (job_id, url) : une offre
      classée `rejected` au premier run gardait ce statut pour toujours, même
      si un enrichissement ultérieur la faisait passer `selected`. Ici l'état
      reflète toujours le dernier matching.

    Écriture atomique (tmp + os.replace) : un lecteur ne voit jamais un fichier
    partiel. Retourne (nombre d'entrées écrites, chemin)."""
    entries = [
        {
            "job_id":        job.get("id", ""),
            "url":           job.get("url", ""),
            "platform":      job.get("platform", ""),
            "company":       job.get("company", ""),
            "title":         job.get("title", ""),
            "auto_decision": job.get("decision", "rejected"),
            "score":         job.get("score", 0),
            "reason":        job.get("reason", ""),
            "collected_at":  job.get("collected_at"),
            "matched_at":    _now_iso(),
            "run_id":        run_id,
        }
        for job in jobs
    ]
    atomic_write_json(path, entries)
    return len(entries), path


def _now_iso():
    return datetime.now().isoformat(timespec="seconds")


@serialized(lambda root=".", verbose=False, report=False: Path(root) / JOBS_PATH)
def match_and_save(root=".", verbose=False, report=False):
    root = Path(root)
    raw_path = root / JOBS_PATH
    invalidate_matching(raw_path)
    profile = load_profile(root / PROFILE_PATH)
    from tools.check_profile import structure_errors
    errors = structure_errors(profile)
    if errors:
        raise ValueError(" ".join(errors))
    jobs = load_jobs(raw_path)

    manual_keys = load_manual_status_keys(root / TRACKING_PATH)

    selected_jobs = []
    count_selected = 0
    count_review = 0
    count_rejected = 0
    count_skipped_manual = 0
    reject_reasons = Counter()
    review_reasons = Counter()

    for job in jobs:
        # Offre ajoutée à la main puis archivée par l'utilisateur : ni triée
        # ni affichée, mais conservée (restaurable). N'existe que pour les
        # offres manuelles — sans effet sur les offres des collecteurs.
        if job.get("archived"):
            job["score"] = 0
            job["decision"] = "archived"
            job["reason"] = "archived_by_user"
            continue

        key = _tracking_key(job.get("id", ""), job.get("url", ""), job.get("platform"))
        if key in manual_keys:
            manual_status = manual_keys[key]
            job["score"] = 0
            job["decision"] = "skipped"
            job["reason"] = f"manual_status={manual_status}"
            count_skipped_manual += 1
            if verbose:
                print(f"Job: {job['id']} | skipped   | manual_status={manual_status:<20s} | {job['title'][:60]}")
            continue

        # Parse and store publication date fields
        pub_text = (job.get("published") or "").strip()
        days_ago = _parse_published_days_ago(pub_text)
        job["published_at_text"]        = pub_text
        job["published_days_ago"]       = days_ago
        job["published_recency_bucket"] = _recency_bucket(days_ago)

        score = score_job(job, profile)
        decision, reason = classify_job(job, profile)
        exp_info = job.pop("_exp", {})

        job["score"] = score
        job["decision"] = decision
        job["reason"] = reason

        if verbose:
            freshness = _freshness_bonus(days_ago)
            freshness_str = f"freshness={freshness:+d} days_ago={days_ago}" if days_ago is not None else "freshness=0"
            dest_str = f"dest={job.get('destination_id', '?'):<8}"
            if reason == "experience_too_high":
                print(f"Job: {job.get('id','')} | rejected  | experience_too_high | matched={exp_info.get('matched','')!r} | {job['title'][:60]}")
            else:
                print(f"Job: {job.get('id','')} | score={score:4d} | {freshness_str} | {dest_str} | {decision:8s} | {reason:25s} | {job['title'][:60]}")

        if decision == "selected":
            count_selected += 1
            selected_jobs.append(job)
        elif decision == "review":
            count_review += 1
            selected_jobs.append(job)
            review_reasons[reason] += 1
        else:
            count_rejected += 1
            reject_reasons[reason] += 1

    selected_jobs.sort(key=lambda x: x["score"], reverse=True)

    # tracking.csv n'est plus écrit ici : il ne contient QUE des actions
    # humaines (mark_job.py / UI). Les décisions du matcher vont dans leur
    # propre fichier — voir save_auto_decisions().
    auto_count, _ = save_auto_decisions(root / AUTO_DECISIONS_PATH, jobs)
    save_selected_jobs(root / SELECTED_JOBS_PATH, selected_jobs)

    matching_marker(raw_path).unlink(missing_ok=True)
    if not report:
        return

    def _top_reasons(counter, n=5):
        return ", ".join(f"{reason}={count}" for reason, count in counter.most_common(n))

    print()
    print("Matching terminé :")
    print(f"- {len(jobs)} offres analysées")
    print(f"- {count_selected} selected")
    print(f"- {count_review} review")
    print(f"- {count_rejected} rejected")
    print(f"- {count_skipped_manual} statut manuel (ignorées, non re-classées)")
    if reject_reasons:
        print(f"- principales raisons de rejet : {_top_reasons(reject_reasons)}")
    if review_reasons:
        print(f"- principales raisons de review : {_top_reasons(review_reasons)}")
    print(f"- décisions automatiques enregistrées : {auto_count} ({AUTO_DECISIONS_PATH})")
    print("- tracking.csv non modifié (réservé à vos actions manuelles)")
    print(f"- fichier selected_jobs : {SELECTED_JOBS_PATH}")
    if not verbose:
        print("- détail par offre masqué (relancer avec --verbose pour l'afficher)")
    if not jobs:
        print("- aucune offre en base : lancez d'abord une collecte (page « Lancer un run »).")
    elif count_selected + count_review == 0 and count_rejected:
        print("- aucune offre retenue : regardez les « principales raisons de rejet » ci-dessus,")
        print("  puis docs/configuration.md §13 (recherche trop restrictive). Pour tester une")
        print("  offre précise : python tools/check_profile.py --try \"<titre>\" \"<description>\"")
    print()

    for job in selected_jobs:
        tag = "[SELECTED]" if job["decision"] == "selected" else "[REVIEW]  "
        print(f"{tag} [{job['score']:3d}] {job['title']} - {job['company']} - {job['location']}")
        print(f"           {job['url']}")
        print()
