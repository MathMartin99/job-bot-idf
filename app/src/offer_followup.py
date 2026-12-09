"""Carnet privé indexé par identifiant d'offre, indépendant du classement."""
import hashlib
import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.src.backlog import BacklogProtectionError, read_jobs, read_tracking
from app.src.io_utils import atomic_write_json, data_lock

NOTE_LIMIT = 5000
APPLIED = {"applied", "already_applied"}
LABELS = {"late": "En retard", "today": "Aujourd’hui", "future": "À venir",
          "done": "Effectuée", "cancelled": "Annulée", "closed": "Clôturée",
          "archived": "Suspendue · offre archivée"}


def paris_today(instant=None):
    paris = ZoneInfo("Europe/Paris")
    return (instant.astimezone(paris) if instant is not None else datetime.now(paris)).date()


def valid_date(value):
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def read_entries(raw_path):
    path = Path(raw_path).with_name("offer_followup.json")
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(entries, dict):
            raise ValueError
        for key, entry in entries.items():
            if not key or not isinstance(entry, dict) or entry.keys() - {"note", "reminder"}:
                raise ValueError
            note = entry.get("note", "")
            if not isinstance(note, str) or len(note) > NOTE_LIMIT:
                raise ValueError
            if "reminder" in entry:
                r = entry["reminder"]
                if (not isinstance(r, dict) or r.keys() - {"date", "state", "confirmed_on"}
                        or not {"date", "state"} <= r.keys()
                        or not valid_date(r["date"]) or r["state"] not in ("planned", "done", "cancelled", "closed")):
                    raise ValueError
                if "confirmed_on" in r and (r["state"] != "done" or not valid_date(r["confirmed_on"])):
                    raise ValueError
        return entries
    except FileNotFoundError:
        return {}
    except (ValueError, OSError) as exc:
        raise BacklogProtectionError("Carnet privé illisible (offer_followup.json). "
                                     "Vérifiez le fichier et sa copie .bak avant de reprendre.") from exc


def offer_index(raw_path, tracking_path):
    """Les anciennes actions restent consultables après la rotation du stock.
    Refuser les identifiants historiques partagés par plusieurs annonces."""
    index, ambiguous = {}, set()
    for row in read_tracking(tracking_path):
        key = row.get("job_id", "").strip()
        if key:
            if key in index and row.get("url") != index[key].get("url"):
                ambiguous.add(key)
            index[key] = dict(row, id=key)
    seen = set()
    for job in read_jobs(raw_path):
        key = job.get("id")
        if not key:
            continue
        row = index.get(key, {})
        if key in seen or (row and job.get("platform") != "manual" and row.get("url") != job.get("url")):
            ambiguous.add(key)
        index[key] = dict(job, status=row.get("status", ""), applied_at=row.get("applied_at", ""))
        seen.add(key)
    for key in ambiguous:
        index.pop(key, None)
    return index


def reminder_state(reminder, job, today):
    if not reminder:
        return None
    if reminder["state"] != "planned":
        return reminder["state"]
    if job.get("status") not in APPLIED:
        return "closed"
    if job.get("archived"):
        return "archived"
    due = date.fromisoformat(reminder["date"])
    if due == today:
        return "today"
    return "late" if due < today else "future"


def reminder_caption(reminder, state):
    due = date.fromisoformat(reminder["date"]).strftime("%d/%m/%Y")
    if state == "done":
        confirmed = reminder.get("confirmed_on")
        label = ("Marquée comme effectuée le " + date.fromisoformat(confirmed).strftime("%d/%m/%Y")
                 if confirmed else "Effectuée (date de confirmation inconnue)")
        return f"{label} · Échéance prévue le {due}"
    return f"{LABELS[state]} · Échéance du {due}"


def agenda(raw_path, tracking_path, today=None):
    entries = read_entries(raw_path)
    if not any("reminder" in entry for entry in entries.values()):
        return []
    jobs = offer_index(raw_path, tracking_path)
    today = today or paris_today()
    rows = []
    for key, entry in entries.items():
        job = jobs.get(key)
        reminder = entry.get("reminder")
        if job and (state := reminder_state(reminder, job, today)) in {"late", "today", "future"}:
            rows.append(dict(job, due=reminder["date"], label=LABELS[state]))
    return sorted(rows, key=lambda row: (row["due"], row.get("company", ""), row["id"]))


def revision(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class StaleEdit(ValueError):
    pass


def _store_entry(raw_path, entries, key, entry):
    """Appelé sous le verrou commun, une fois la modification validée."""
    path = Path(raw_path).with_name("offer_followup.json")
    if entry == entries.get(key, {}):
        return
    if path.exists():
        atomic_write_json(path.with_suffix(".json.bak"), entries)
    if entry:
        entries[key] = entry
    else:
        entries.pop(key, None)
    atomic_write_json(path, entries)


def before_status_change(raw_path, row, status):
    """En revenant à Postulé, ne pas réactiver une échéance déjà clôturée.
    Une panne avant l'écriture du CSV laisse l'ancien statut et l'échéance inactive."""
    if status not in APPLIED or row.get("status") in APPLIED:
        return
    with data_lock(raw_path):
        entries = read_entries(raw_path)
        key = row.get("job_id")
        entry = entries.get(key, {})
        reminder = entry.get("reminder")
        if reminder and reminder["state"] == "planned":
            _store_entry(raw_path, entries, key, dict(entry, reminder=dict(reminder, state="closed")))


def edit(raw_path, job, form):
    action = form.get("action")
    field = "note" if action in ("note", "erase") else "reminder"
    with data_lock(raw_path):
        entries = read_entries(raw_path)
        entry = dict(entries.get(job["id"], {}))
        current = entry.get(field)
        if form.get("revision") != revision(current):
            raise StaleEdit("Cette information a changé depuis l’ouverture de la fiche. "
                            "Relisez la valeur enregistrée avant de réessayer.")
        if action == "note":
            note = form.get("note", "").replace("\r\n", "\n").replace("\r", "\n")
            if not note.strip():
                raise ValueError("Saisissez une note ou utilisez « Effacer la note ».")
            if len(note) > NOTE_LIMIT or "\x00" in note:
                raise ValueError("La note doit contenir au maximum 5 000 caractères de texte.")
            entry["note"] = note
        elif action == "erase":
            entry.pop("note", None)
        elif action in ("plan", "done", "cancel"):
            if job.get("status") not in APPLIED or job.get("archived"):
                raise ValueError("La relance nécessite une candidature active.")
            if action == "plan":
                due = form.get("date")
                if not valid_date(due):
                    raise ValueError("Choisissez une date de relance valide.")
                entry["reminder"] = {"date": due, "state": "planned"}
            else:
                if not current or current["state"] != "planned":
                    raise ValueError("Aucune relance prévue pour cette candidature.")
                if action == "done":
                    entry["reminder"] = dict(current, state="done", confirmed_on=paris_today().isoformat())
                else:
                    entry["reminder"] = dict(current, state="cancelled")
        else:
            raise ValueError("Action de suivi inconnue.")
        _store_entry(raw_path, entries, job["id"], entry)
