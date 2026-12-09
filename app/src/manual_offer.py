import uuid


import os


import re


from datetime import datetime


from urllib.parse import urlsplit, urlunsplit


_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


from app.src.backlog import read_jobs


from app.src.io_utils import atomic_write_json, safe_read_json, serialized, invalidate_matching  # noqa: E402


PLATFORM = "manual"


def is_manual(job):
    """Offre saisie par l'utilisateur (« Ajouter une offre »). Ces offres ne
    sont PAS des données de collecte jetables : cleanup, reset et les purges
    de run.py les conservent toujours."""
    return isinstance(job, dict) and (job.get("platform") == PLATFORM or job.get("added_manually") is True)


MIN_DESCRIPTION_CHARS = 80


MAX_FIELD_CHARS = {"title": 200, "company": 200, "location": 200, "url": 2000,
                   "source": 60, "description": 50000}


def safe_url(value):
    """Lien externe absolu utilisable dans une page HTML."""
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c == chr(92) for c in value):
        return ""
    try:
        parts = urlsplit(value)
        if parts.scheme.lower() in {"http", "https"} and parts.hostname and not parts.username and not parts.password:
            _ = parts.port
            return value
    except ValueError:
        pass
    return ""


def normalize_url(url):
    """Forme canonique pour détecter les doublons : sans espaces, sans
    fragment (#…), sans « / » final, domaine en minuscules. Les paramètres
    (?…) sont gardés : sur certains sites ils identifient l'offre."""
    url = (url or "").strip()
    if not url:
        return ""
    if not safe_url(url):
        return ""
    parts = urlsplit(url)
    path = parts.path.rstrip("/") or ""
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))


def validate_form(form):
    """Retourne (données nettoyées, erreurs, avertissements).

    Obligatoires : titre, entreprise, description (au moins 80 caractères :
    sans le texte de l'annonce, les compétences et l'expérience ne peuvent
    pas être évaluées). Facultatifs : lieu, URL, source."""
    data = {k: (form.get(k) or "").strip() for k in
            ("title", "company", "location", "url", "description", "source")}
    data["description"] = re.sub(r"\r\n?", "\n", data["description"])
    errors, warnings = [], []

    if not data["title"]:
        errors.append("Le titre du poste est obligatoire (ex. « Data Analyst H/F »).")
    if not data["company"]:
        errors.append("L'entreprise est obligatoire (écrivez « Non précisée » si l'annonce ne la donne pas).")
    if not data["description"]:
        errors.append("La description du poste est obligatoire : copiez le texte de l'annonce "
                      "(missions, compétences, expérience demandée). Sans elle, Job Bot ne peut "
                      "pas évaluer l'offre — une URL seule ne suffit pas.")
    elif len(data["description"]) < MIN_DESCRIPTION_CHARS:
        errors.append(f"La description est trop courte ({len(data['description'])} caractères, "
                      f"minimum {MIN_DESCRIPTION_CHARS}). Copiez les missions et les compétences "
                      "demandées, pas seulement le titre.")
    if data["url"] and not safe_url(data["url"]):
        errors.append("L'URL doit commencer par http:// ou https:// (copiez-la depuis la barre "
                      "d'adresse du navigateur), ou laissez le champ vide.")
    for key, limit in MAX_FIELD_CHARS.items():
        if len(data[key]) > limit:
            errors.append(f"Le champ « {key} » est trop long ({len(data[key])} caractères, maximum {limit}).")

    if not data["location"]:
        warnings.append("Pas de lieu : l'offre sera marquée « Localisation non vérifiée » "
                        "(Job Bot ne peut pas confirmer qu'elle est en Île-de-France).")
    if not data["url"]:
        warnings.append("Pas d'URL : vous ne pourrez pas rouvrir l'annonce depuis Job Bot.")
    return data, errors, warnings


def _fingerprint(data):
    url = normalize_url(data.get("url"))
    if url:
        return ("url", url)
    return ("content", *(re.sub(r"\s+", " ", (data.get(key) or "").strip().casefold())
                         for key in ("title", "company", "location", "description")))


def build_job(data, profile, now=None):
    """Offre au format jobs_raw.json. Rattachée à la PREMIÈRE zone du profil
    (comme une offre trouvée par une recherche de cette zone) : la
    vérification de lieu (strict_area Île-de-France) s'applique donc."""
    dests = (profile or {}).get("search_locations") or []
    dest = dests[0] if dests and isinstance(dests[0], dict) and dests[0].get("id") else {}
    now = now or datetime.now()
    return {
        "id": f"manual-{uuid.uuid4().hex}",
        "platform": PLATFORM,
        "title": data["title"],
        "company": data["company"],
        "location": data["location"],
        "url": data["url"],
        "description": data["description"],
        "published": "",
        "collected_at": now.isoformat(timespec="seconds"),
        "added_manually": True,
        "manual_source": data["source"] or "",
        "search_location_id": dest.get("id"),
        "search_location_label": dest.get("label"),
    }


def find_duplicate(job, existing_jobs):
    key = _fingerprint(job)
    return next((other for other in existing_jobs if isinstance(other, dict)
                 and (_fingerprint(other) == key or other.get("id") == job["id"])), None)


@serialized(lambda job, jobs_raw_path: jobs_raw_path)
def add_job(job, jobs_raw_path):
    """Ajoute `job` à la fin de jobs_raw.json. Retourne (ajoutée: bool, doublon|None).
    Les offres existantes ne sont jamais modifiées ; une sauvegarde .bak de la
    version précédente est conservée."""
    existing = read_jobs(jobs_raw_path)
    if not isinstance(existing, list):
        raise ValueError(f"{jobs_raw_path} n'est pas une liste d'offres")
    dup = find_duplicate(job, existing)
    if dup is not None:
        return False, dup
    os.makedirs(os.path.dirname(jobs_raw_path) or ".", exist_ok=True)
    invalidate_matching(jobs_raw_path)
    atomic_write_json(jobs_raw_path, existing + [job], backup=os.path.exists(jobs_raw_path))
    return True, None


def list_manual(jobs_raw_path):
    """Toutes les offres ajoutées à la main (archivées comprises), dans l'ordre d'ajout."""
    jobs = read_jobs(jobs_raw_path) or []
    return [j for j in jobs if is_manual(j)]


def get_manual(job_id, jobs_raw_path):
    return next((j for j in list_manual(jobs_raw_path) if j.get("id") == job_id), None)


@serialized(lambda job_id, data, jobs_raw_path, now=None: jobs_raw_path)
def update_job(job_id, data, jobs_raw_path, now=None):
    """Modifie une offre MANUELLE en place. Identifiant, date d'ajout et
    archivage conservés. Retourne (offre mise à jour | None, erreur | None,
    doublon | None). Les offres des collecteurs ne sont jamais modifiables."""
    jobs = read_jobs(jobs_raw_path)
    idx = next((i for i, j in enumerate(jobs) if isinstance(j, dict) and j.get("id") == job_id), None)
    if idx is None:
        return None, "Offre introuvable.", None
    if not is_manual(jobs[idx]):
        return None, "Seules les offres ajoutées à la main peuvent être modifiées.", None
    job = dict(jobs[idx])
    job.update({"title": data["title"], "company": data["company"], "location": data["location"],
                "url": data["url"], "description": data["description"],
                "manual_source": data["source"] or "",
                "updated_at": (now or datetime.now()).isoformat(timespec="seconds")})
    dup = find_duplicate(job, (other for i, other in enumerate(jobs) if i != idx))
    if dup is not None:
        return None, None, dup
    jobs[idx] = job
    invalidate_matching(jobs_raw_path)
    atomic_write_json(jobs_raw_path, jobs, backup=True)
    return job, None, None


@serialized(lambda job_id, archived, jobs_raw_path, now=None: jobs_raw_path)
def set_archived(job_id, archived, jobs_raw_path, now=None):
    """Archive (ou restaure) une offre MANUELLE : elle sort de la liste et du
    tri, mais reste dans jobs_raw.json, son historique dans tracking.csv est
    intact, et elle peut être restaurée. Retourne True si modifiée."""
    jobs = read_jobs(jobs_raw_path)
    for i, j in enumerate(jobs):
        if isinstance(j, dict) and j.get("id") == job_id and is_manual(j):
            j = dict(j)
            if archived:
                j["archived"] = True
                j["archived_at"] = (now or datetime.now()).isoformat(timespec="seconds")
            else:
                j.pop("archived", None)
                j.pop("archived_at", None)
            jobs[i] = j
            invalidate_matching(jobs_raw_path)
            atomic_write_json(jobs_raw_path, jobs, backup=True)
            return True
    return False


def run_matching(root=_REPO_ROOT):
    """Recalcule la sélection dans root avec le même moteur que la CLI."""
    from app.src.matching.matcher import match_and_save
    try:
        match_and_save(root)
    except Exception as exc:
        return False, str(exc)
    return True, ""


def outside_idf(job, profile):
    """Portée des vues franciliennes, y compris pour un ancien classement incomplet."""
    from app.src.matching.location_matcher import match_location, strict_idf
    zones = profile.get("search_locations", [])
    if not strict_idf(zones):
        return False
    status = job.get("location_match_status")
    if status:
        return status == "location_outside_area"
    return match_location(job.get("location"), zones)["reason"] == "outside_area"


def matching_result(job_id, auto_decisions_path, selected_jobs_path):
    """Résultat du matching pour une offre : dict (decision, score, reason,
    location_match_status, location_zone_label) ou None."""
    decisions = safe_read_json(auto_decisions_path, default=[]) or []
    entry = next((d for d in decisions if isinstance(d, dict) and d.get("job_id") == job_id), None)
    if entry is None:
        return None
    result = {"decision": entry.get("auto_decision"), "score": entry.get("score"),
              "reason": entry.get("reason")}
    selected = safe_read_json(selected_jobs_path, default=[]) or []
    full = next((j for j in selected if isinstance(j, dict) and j.get("id") == job_id), None)
    if full:
        result["location_match_status"] = full.get("location_match_status")
        result["location_zone_label"] = full.get("location_zone_label")
    return result
