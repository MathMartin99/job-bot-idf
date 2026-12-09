import csv


import json


SELECTED_JOBS_PATH = "app/data/jobs/selected_jobs.json"


JOBS_RAW_PATH      = "app/data/jobs/jobs_raw.json"


TRACKING_HEADERS = [
    "job_id", "platform", "company", "title", "location",
    "url", "score", "status", "applied_at", "notes",
]


MANUAL_STATUSES = {
    "ignored", "applied", "already_applied",
    "rejected_by_company", "manually_rejected",
}


class BacklogProtectionError(RuntimeError):
    """Une opération destructive a refusé d'effacer un backlog non traité.

    Définie ici plutôt que dans chaque outil : reset et cleanup protègent la
    même chose et doivent échouer de la même façon, pour qu'un appelant (UI,
    script) n'ait qu'un seul cas à gérer.

    Exception plutôt qu'un `return False` : le chemin destructif doit échouer
    bruyamment. Un appelant qui oublie de tester un booléen croirait que
    l'opération a eu lieu."""


def tracking_identity(row):
    job_id = (row.get("job_id") or row.get("id") or "").strip()
    if job_id and (row.get("platform") == "manual" or job_id.startswith("manual-")):
        return ("manual", job_id)
    return (row.get("url") or "").strip()


def read_jobs(path):
    try:
        with open(path, encoding="utf-8") as stream:
            jobs = json.load(stream)
    except FileNotFoundError:
        return []
    except (OSError, ValueError, UnicodeError) as exc:
        raise BacklogProtectionError(f"Lecture impossible de {path}. Opération interrompue.") from exc
    if not isinstance(jobs, list) or not all(isinstance(j, dict) for j in jobs):
        raise BacklogProtectionError(f"Liste d’offres invalide dans {path}.")
    return jobs


def read_tracking(path):
    try:
        with open(path, newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream, strict=True)
            if not {"url", "status"}.issubset(reader.fieldnames or []):
                raise BacklogProtectionError(f"Colonnes de suivi manquantes dans {path}.")
            rows = list(reader)
            if any(None in row or None in row.values() for row in rows):
                raise BacklogProtectionError(f"Ligne de suivi incomplète dans {path}.")
            return rows
    except FileNotFoundError:
        return []
    except (OSError, UnicodeError, csv.Error) as exc:
        raise BacklogProtectionError(f"Suivi illisible dans {path}.") from exc


def find_job(url=None, job_id=None, selected_path=None, raw_path=None):
    """Retrouve une offre par URL (prioritaire) ou par id.

    Cherche d'abord dans selected_jobs.json (offres scorées, métadonnées les
    plus riches), puis dans jobs_raw.json. Retourne le dict de l'offre ou None.

    Nécessaire depuis que le matcher n'écrit plus dans tracking.csv : marquer
    une offre suppose désormais de CRÉER sa ligne, donc de retrouver ses
    métadonnées ailleurs. L'URL prime sur l'id — un id WTTJ a déjà été partagé
    par deux entreprises (collision de slug), l'URL est le seul identifiant
    réellement unique."""
    url = (url or "").strip()
    job_id = (job_id or "").strip()
    if not url and not job_id:
        return None

    for path in (selected_path or SELECTED_JOBS_PATH, raw_path or JOBS_RAW_PATH):
        try:
            with open(path, encoding="utf-8") as f:
                jobs = json.load(f)
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(jobs, list):
            continue
        if url:
            for j in jobs:
                if isinstance(j, dict) and (j.get("url") or "").strip() == url:
                    return j
        if job_id:
            for j in jobs:
                if isinstance(j, dict) and (j.get("id") or "").strip() == job_id:
                    return j
    return None


def new_tracking_row(job, status, when=None):
    """Crée la ligne de suivi humain avec les métadonnées nécessaires à l’historique."""
    from datetime import datetime as _dt
    return {
        "job_id":     (job.get("id") or "").strip(),
        "platform":   job.get("platform", ""),
        "company":    job.get("company", ""),
        "title":      job.get("title", ""),
        "location":   job.get("location", ""),
        "url":        (job.get("url") or "").strip(),
        "score":      job.get("score", ""),
        "status":     status,
        "applied_at": when or _dt.now().strftime("%Y-%m-%d %H:%M"),
        "notes":      job.get("reason", ""),
    }
