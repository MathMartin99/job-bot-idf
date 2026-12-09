"""Interface locale de l’édition Île-de-France. Les vues communes suivent cet adaptateur."""
import copy
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

import markdown
import yaml
from flask import Flask, g, redirect, render_template, request, url_for, send_file

from app.src import manual_offer, offer_followup
from app.src.backlog import (BacklogProtectionError, find_job, new_tracking_row, read_tracking,
                             tracking_identity, TRACKING_HEADERS, MANUAL_STATUSES)
from app.src.io_utils import atomic_write_csv, atomic_write_text, data_lock, matching_marker, invalidate_matching
from app.src.matching.matcher import get_title_exclude_keywords
from app.src.web.security import clean_report, protect_forms

BASE_DIR = Path(__file__).resolve().parents[3]
MANUAL_MATCHING_ROOT = BASE_DIR
JOBS_RAW_PATH = BASE_DIR / "app/data/jobs/jobs_raw.json"
SELECTED_JOBS_PATH = JOBS_RAW_PATH.with_name("selected_jobs.json")
AUTO_DECISIONS_PATH = JOBS_RAW_PATH.with_name("auto_decisions.json")
TRACKING_PATH = BASE_DIR / "app/data/tracking.csv"
PROFILE_PATH = BASE_DIR / "app/config/candidate_profile.yaml"
BACKUP_DIR = PROFILE_PATH.parent / "backups"
EXPORT_DIR = BASE_DIR / "app/data/exports"
PLATFORM_LABELS = {"manual": "Ajout manuel"}
_run_state = {}
app = Flask(__name__)
protect_forms(app)
app.jinja_env.filters["safe_url"] = manual_offer.safe_url


def _manual_busy():
    return False


def _render_md(value):
    return clean_report(markdown.markdown(value, extensions=["tables", "fenced_code"]))


@app.before_request
def lock_mutation():
    if request.method == "POST":
        lock = data_lock(JOBS_RAW_PATH)
        lock.acquire()
        g.mutation_lock = lock


@app.context_processor
def edition_context():
    return dict(manual_mode=True, status_names=STATUS_LABELS,
                decision_names={"selected": "Bonne piste", "review": "À vérifier", "rejected": "Écartée",
                                "archived": "Archivée", "skipped": "Traitée"},
                matching_pending=matching_marker(JOBS_RAW_PATH).exists())


@app.get("/")
def index():
    try:
        profile = _load_profile()
    except (OSError, ValueError, yaml.YAMLError):
        return render_template("profile_error.html"), 422
    return _manual_dashboard(profile, offer_followup.agenda(JOBS_RAW_PATH, TRACKING_PATH))


@app.get("/offres")
def offres(add_form=None, add_errors=None, add_warnings=None):
    try:
        profile = _load_profile()
    except (OSError, ValueError, yaml.YAMLError):
        profile = {}
    return _render_manual_offers(_current_jobs(), _manual_offers_overview(), add_form, add_errors, profile)


@app.get("/settings")
def settings():
    return render_template("settings_idf.html", profile=_load_profile())


@app.get("/maintenance")
def maintenance():
    return render_template("maintenance.html", count=len(manual_offer.list_manual(JOBS_RAW_PATH)))


@app.post("/maintenance/sauvegarde")
def download_backup():
    from io import BytesIO
    from zipfile import ZipFile, ZIP_DEFLATED
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        for folder in (BASE_DIR / "app/config", BASE_DIR / "app/data"):
            if folder.exists():
                for path in sorted(folder.rglob("*")):
                    if path.is_file() and path.suffix not in {".lock", ".tmp"}:
                        archive.write(path, path.relative_to(BASE_DIR))
    stream.seek(0)
    return send_file(stream, as_attachment=True, download_name=f"job-bot-{datetime.now():%Y-%m-%d-%H%M%S}.zip",
                     mimetype="application/zip", max_age=0)


@app.get("/aide")
def aide():
    return render_template("aide.html")


@app.post("/reports/creer")
def create_report():
    from app.src.manual_report import manual_report
    if matching_marker(JOBS_RAW_PATH).exists():
        return redirect(url_for("offres"))
    now = datetime.now()
    path = Path(EXPORT_DIR) / f"report_{now:%Y%m%d_%H%M%S_%f}.md"
    try:
        atomic_write_text(path, manual_report(_current_jobs(), now.strftime("%d/%m/%Y %H:%M"), _load_profile()))
    except (OSError, ValueError, BacklogProtectionError):
        return redirect(url_for("reports", failed=1))
    return redirect(url_for("reports"))


STATUS_LABELS = {
    "applied":             "Postulé",
    "ignored":             "Ignoré",
    "manually_rejected":   "Pas pertinent",
    "already_applied":     "Déjà postulé",
    "rejected_by_company": "Candidature refusée par l’entreprise",
}


REASON_LABELS = {
    "selected":              "",
    "unverified_location":   "Localisation à vérifier",
    "missing_target_title":  "Titre cible absent",
    "mid_score":             "Score partiel",
    "low_must_have":         "1 seul must-have",
    "linkedin_manual_review": "LinkedIn — vérif. manuelle",
    "location_mismatch":     "Localisation différente de la recherche",
    "borderline_experience": "Expérience à la limite du profil",
    "experience_above_profile": "Expérience demandée au-dessus du profil",
    "unwanted_skill_mentioned": "Technologie non souhaitée citée",
    "location_outside_area": "Hors zone de recherche",
    "location_unrecognized": "Lieu non reconnu",
    # Raisons de rejet (affichées dans le résultat d'un ajout manuel)
    "too_senior":             "Poste trop senior (mot de séniorité dans le titre)",
    "excluded_title_keyword": "Titre exclu (stage, alternance, freelance…)",
    "experience_too_high":    "Expérience demandée trop élevée",
    "no_must_have":           "Aucune compétence principale citée",
    "score_too_low":          "Score trop bas",
    "unwanted_skill_in_title": "Technologie non souhaitée dans le titre",
    "invalid_page":           "Contenu invalide",
}


def _clean_display_title(raw_title, company=None):
    """Strip WTTJ title pollution (repeated title+company blocks).

    WTTJ raw titles look like "Job Title Company Job Title Company desc..."
    Returns a short, readable display title. Raw title is never modified in data.
    """
    if not raw_title:
        return raw_title
    title = raw_title.strip()

    def _finalize(s):
        """Strip trailing separators left by WTTJ patterns (dash, pipe, space)."""
        return re.sub(r'[\s\-–|_/]+$', '', s).strip()

    # Pattern A: company name appears mid-title — cut before it
    if company:
        co  = company.strip()
        idx = title.find(co)
        if 3 < idx < 120:
            candidate = _finalize(title[:idx])
            if candidate:
                return candidate

    n    = len(title)
    half = n // 2

    # Pattern B: exact half-string repeat ("Foo Bar Foo Bar")
    if half >= 5:
        first = title[:half].rstrip()
        rest  = title[half:].lstrip()
        if rest.startswith(first):
            return _finalize(first)

    # Pattern C: first word repeats mid-string ("Title Co Title Co …")
    words = title.split()
    if len(words) > 4:
        w0  = words[0]
        idx = title.find(w0, len(w0) + 1)
        if 5 < idx <= half + 20:
            candidate = _finalize(title[:idx])
            if len(candidate) >= 5:
                return candidate

    return title


def _load_tracking():
    return read_tracking(TRACKING_PATH)


def _save_tracking(rows):
    atomic_write_csv(TRACKING_PATH, rows, TRACKING_HEADERS, backup=True)


def _apply_decisions(decisions):
    """Apply {job_id: status} dict to tracking.csv. Returns count updated.

    Depuis que le matcher n'écrit plus dans tracking.csv (audit 2026-09-11),
    une offre jamais marquée n'y a AUCUNE ligne : on la crée au moment de
    l'action, à partir de selected_jobs.json/jobs_raw.json. Sans cela, marquer
    une offre depuis l'UI n'aurait plus aucun effet — silencieusement."""
    rows    = _load_tracking()
    idx_map = {row.get("job_id", "").strip(): i for i, row in enumerate(rows)}
    now     = datetime.now().strftime("%Y-%m-%d %H:%M")
    updated = 0
    for job_id, status in decisions.items():
        if not status or status not in MANUAL_STATUSES:
            continue
        i = idx_map.get(job_id.strip())
        if i is None:
            job = find_job(job_id=job_id, selected_path=SELECTED_JOBS_PATH, raw_path=JOBS_RAW_PATH)
            if job is None:
                continue
            rows.append(new_tracking_row(job, status, when=now))
            idx_map[job_id.strip()] = len(rows) - 1
            updated += 1
            continue
        offer_followup.before_status_change(JOBS_RAW_PATH, rows[i], status)
        rows[i]["status"]     = status
        rows[i]["applied_at"] = now
        updated += 1
    if updated:
        _save_tracking(rows)
    return updated


def _manual_job_urls():
    return {tracking_identity(row) for row in _load_tracking()
            if row.get("status", "").strip().lower() in MANUAL_STATUSES and tracking_identity(row)}


def _current_jobs():
    """Selected/review jobs from selected_jobs.json, excluding manually-processed ones."""
    if matching_marker(JOBS_RAW_PATH).exists():
        return []
    from app.src.backlog import read_jobs
    jobs = read_jobs(SELECTED_JOBS_PATH)
    manual = _manual_job_urls()
    result = []
    for j in jobs:
        if j.get("decision") not in ("selected", "review"):
            continue
        if tracking_identity(j) in manual:
            continue
        j = dict(j)
        j["display_title"] = _clean_display_title(j.get("title", ""), j.get("company", ""))
        result.append(j)
    return result


def _history_rows():
    """Dernière action humaine de chaque offre, par date décroissante."""
    rows = [
        r for r in _load_tracking()
        if (r.get("status") or "").strip().lower() in MANUAL_STATUSES
    ]
    rows.sort(key=lambda r: r.get("applied_at", "") or "", reverse=True)
    for row in rows:
        row["display_title"] = _clean_display_title(row.get("title", ""), row.get("company", ""))
    return rows


def _legacy_auto_rows():
    """Compte les anciennes décisions automatiques masquées dans l’historique."""
    by_status = {}
    for r in _load_tracking():
        status = (r.get("status") or "").strip().lower()
        if status and status not in MANUAL_STATUSES:
            by_status[status] = by_status.get(status, 0) + 1
    return {"count": sum(by_status.values()), "by_status": by_status}


def _list_reports():
    """Return list of report filenames (report_*.md) sorted newest first."""
    if not os.path.isdir(EXPORT_DIR):
        return []
    files = [
        fn for fn in os.listdir(EXPORT_DIR)
        if fn.startswith("report_") and fn.endswith(".md")
    ]
    files.sort(reverse=True)
    return files


def _load_report(filename):
    """Load and render a report file. Returns (raw_text, html_or_None)."""
    path = os.path.join(EXPORT_DIR, filename)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (FileNotFoundError, OSError):
        return None, None
    return text, _render_md(text)


def _load_profile():
    with open(PROFILE_PATH, encoding="utf-8") as f:
        profile = yaml.safe_load(f)
    from tools.check_profile import structure_errors
    errors = structure_errors(profile)
    if errors:
        raise ValueError(" ".join(errors))
    return profile


def _save_profile(profile):
    """Backup current profile, write updated one. Returns backup path."""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts          = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_path = os.path.join(BACKUP_DIR, f"candidate_profile_{ts}.yaml")
    shutil.copy2(PROFILE_PATH, backup_path)

    yaml_text = yaml.dump(profile, allow_unicode=True, default_flow_style=False, sort_keys=False)
    # Validate round-trip
    yaml.safe_load(yaml_text)

    invalidate_matching(JOBS_RAW_PATH)
    atomic_write_text(PROFILE_PATH, yaml_text)
    return backup_path


@app.teardown_request
def unlock_mutation(error):
    lock = g.pop("mutation_lock", None)
    if lock is not None:
        lock.release()


@app.errorhandler(BacklogProtectionError)
def unreadable_state(error):
    return render_template("storage_error.html", message=str(error)), 409


def _manual_result(job_id):
    """Résultat du matching d'une offre ajoutée à la main, pour la bannière."""
    if not job_id:
        return None
    res = (None if matching_marker(JOBS_RAW_PATH).exists() else
           manual_offer.matching_result(job_id, AUTO_DECISIONS_PATH, SELECTED_JOBS_PATH))
    job = find_job(job_id=job_id, selected_path=SELECTED_JOBS_PATH, raw_path=JOBS_RAW_PATH)
    if res is None and job is None:
        return None
    res = res or {}
    res["job"] = job or {}
    res["id"] = job_id
    tracked = {r.get("job_id", "").strip(): r.get("status", "") for r in _load_tracking()}
    res["manual_status"] = tracked.get(job_id, "")
    return res


@app.route("/offres/ajouter", methods=["POST"])
def offres_ajouter():
    """Ajout MANUEL d'une offre (aucune requête vers le site de l'annonce) :
    validation, stockage dans jobs_raw.json, puis matching existant."""
    data, errors, warnings = manual_offer.validate_form(request.form)
    if _manual_busy():
        errors.append("Un run est en cours : attendez sa fin avant d'ajouter une offre "
                      "(le tri des offres est en train d'être recalculé).")
    if errors:
        return offres(add_form=data, add_errors=errors, add_warnings=warnings)
    try:
        profile = _load_profile()
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return offres(add_form=data, add_errors=[f"Profil illisible : {exc}"])
    job = manual_offer.build_job(data, profile)
    try:
        added, dup = manual_offer.add_job(job, JOBS_RAW_PATH)
    except Exception as exc:
        return offres(add_form=data, add_errors=[f"Impossible d'enregistrer l'offre : {exc}"],
                      add_warnings=warnings)
    if not added:
        return redirect(url_for("offres", duplicate=dup.get("id", "")))
    ok, _out = manual_offer.run_matching(MANUAL_MATCHING_ROOT)
    return redirect(url_for("offres", added=job["id"], matching_failed="" if ok else "1",
                            warn=" | ".join(warnings)))


def _manual_offers_overview():
    """Toutes les offres manuelles (archivées comprises) avec leur résultat
    de tri et votre éventuelle action — pour « Mes offres ajoutées »."""
    from app.src.io_utils import safe_read_json as _read
    decisions = {} if matching_marker(JOBS_RAW_PATH).exists() else {
        d.get("job_id"): d for d in (_read(AUTO_DECISIONS_PATH, default=[]) or []) if isinstance(d, dict)}
    tracked = {r.get("job_id", "").strip(): r.get("status", "") for r in _load_tracking()}
    rows = []
    for j in manual_offer.list_manual(JOBS_RAW_PATH):
        d = decisions.get(j.get("id"), {})
        rows.append({
            "id": j.get("id"), "title": j.get("title", ""), "company": j.get("company", ""),
            "location": j.get("location", ""), "url": j.get("url", ""),
            "source": j.get("manual_source") or "Ajout manuel", "description": j.get("description", ""),
            "collected_at": j.get("collected_at", ""),
            "archived": bool(j.get("archived")), "decision": d.get("auto_decision"),
            "score": d.get("score"), "reason": d.get("reason"),
            "manual_status": tracked.get(j.get("id", ""), ""),
        })
    return list(reversed(rows))


def _sync_tracking_after_edit(job):
    """Une offre modifiée garde ses actions : si elle a une ligne dans
    tracking.csv, l'URL/le titre/l'entreprise y sont mis à jour (statut et
    date d'action inchangés), pour que l'action reste rattachée à l'offre."""
    rows = _load_tracking()
    changed = False
    for r in rows:
        if r.get("job_id", "").strip() == job["id"]:
            for k in ("url", "title", "company", "location"):
                if r.get(k, "") != job.get(k, ""):
                    r[k] = job.get(k, "")
                    changed = True
    if changed:
        _save_tracking(rows)


@app.route("/offres/modifier/<job_id>", methods=["GET", "POST"])
def offres_modifier(job_id):
    job = manual_offer.get_manual(job_id, JOBS_RAW_PATH)
    if job is None:
        return redirect(url_for("offres", manual_error="Offre introuvable, ou offre d'un collecteur "
                                                       "(seules les offres ajoutées à la main sont modifiables)."))
    if request.method == "GET":
        form = {k: job.get(k, "") for k in ("title", "company", "location", "url", "description")}
        form["source"] = job.get("manual_source", "")
        return render_template("offre_modifier.html", job_id=job_id, form=form, errors=[],
                               min_description_chars=manual_offer.MIN_DESCRIPTION_CHARS,
                               run_state=dict(_run_state))
    data, errors, _warnings = manual_offer.validate_form(request.form)
    if _manual_busy():
        errors.append("Un run est en cours : attendez sa fin avant de modifier une offre.")
    updated = None
    if not errors:
        updated, err, dup = manual_offer.update_job(job_id, data, JOBS_RAW_PATH)
        if err:
            errors.append(err)
        elif dup is not None:
            errors.append(f"Une offre identique existe déjà (URL ou contenu) : « {dup.get('title', '')} — "
                          f"{dup.get('company', '')} ». Rien n'a été modifié.")
    if errors:
        return render_template("offre_modifier.html", job_id=job_id, form=data, errors=errors,
                               min_description_chars=manual_offer.MIN_DESCRIPTION_CHARS,
                               run_state=dict(_run_state))
    try:
        _sync_tracking_after_edit(updated)
    except (OSError, BacklogProtectionError):
        return redirect(url_for("offres", manual_error="Offre enregistrée. Synchronisation du suivi interrompue. Recalculez les offres."))
    ok, _out = manual_offer.run_matching(MANUAL_MATCHING_ROOT)
    return redirect(url_for("offres", added=job_id, edited="1", matching_failed="" if ok else "1"))


@app.route("/offres/archiver/<job_id>", methods=["POST"])
def offres_archiver(job_id):
    if request.form.get("confirm") != "1":
        return redirect(url_for("offres", manual_error="Archivage non confirmé : rien n'a été fait."))
    if _manual_busy():
        return redirect(url_for("offres", manual_error="Un run est en cours : réessayez à sa fin."))
    if not manual_offer.set_archived(job_id, True, JOBS_RAW_PATH):
        return redirect(url_for("offres", manual_error="Seules les offres ajoutées à la main peuvent être archivées."))
    ok, _ = manual_offer.run_matching(MANUAL_MATCHING_ROOT)
    return redirect(url_for("offres", archived=job_id, matching_failed="" if ok else "1"))


@app.route("/offres/restaurer/<job_id>", methods=["POST"])
def offres_restaurer(job_id):
    if _manual_busy():
        return redirect(url_for("offres", manual_error="Un run est en cours : réessayez à sa fin."))
    if not manual_offer.set_archived(job_id, False, JOBS_RAW_PATH):
        return redirect(url_for("offres", manual_error="Offre introuvable."))
    ok, _ = manual_offer.run_matching(MANUAL_MATCHING_ROOT)
    return redirect(url_for("offres", restored=job_id, matching_failed="" if ok else "1"))


@app.post("/offres/recalculer")
def retry_matching():
    if _manual_busy():
        return redirect(url_for("offres", manual_error="Un calcul est en cours."))
    for job in manual_offer.list_manual(JOBS_RAW_PATH):
        _sync_tracking_after_edit(job)
    ok, _ = manual_offer.run_matching(MANUAL_MATCHING_ROOT)
    return redirect(url_for("offres", matching_failed="" if ok else "1", recalculated="1" if ok else ""))


def _manual_dashboard(profile, reminders, dashboard_warning=""):
    jobs = _current_jobs()
    priority = [job for job in jobs if not manual_offer.outside_idf(job, profile)]
    return render_template("dashboard.html", reminders=reminders, jobs=priority, outside_count=len(jobs)-len(priority),
                           offers=_manual_offers_overview(), profile=profile, dashboard_warning=dashboard_warning)


def _render_manual_offers(jobs, manual_rows, add_form, add_errors, profile):
    active = {j["id"]: j for j in jobs}
    outside_ids = set()
    for row in manual_rows:
        j = active.get(row["id"], {})
        row["zone"] = j.get("location_zone_label", "")
        row["location_status"] = j.get("location_match_status", "")
        if manual_offer.outside_idf(j or row, profile):
            outside_ids.add(row["id"])
    filter_name = request.args.get("filtre", "a-traiter")
    def visible(row):
        if filter_name == "archives":
            return row["archived"]
        if filter_name == "toutes":
            return True
        if row["archived"] or row["manual_status"] or (row["id"] in outside_ids and filter_name != "rejected"):
            return False
        if filter_name in ("selected", "review", "rejected"):
            return row["decision"] == filter_name
        return row["id"] in active
    rows = [r for r in manual_rows if visible(r)]
    sort = request.args.get("tri", "score")
    if sort == "score":
        rows.sort(key=lambda r: r["score"] if isinstance(r["score"], int) else -10000, reverse=True)
    return render_template("offres_idf.html", offers=rows, total=len(manual_rows), filter_name=filter_name,
                           sort=sort, add_form=add_form or {}, add_errors=add_errors or [],
                           min_description_chars=manual_offer.MIN_DESCRIPTION_CHARS,
                           added_result=_manual_result(request.args.get("added")),
                           duplicate_result=_manual_result(request.args.get("duplicate")),
                           reason_labels=REASON_LABELS, status_labels=STATUS_LABELS, outside_ids=outside_ids)


@app.route("/mark", methods=["POST"])
def mark():
    decisions = {
        key[len("decision_"):]: val
        for key, val in request.form.items()
        if key.startswith("decision_") and val
    }
    requested = len(decisions)
    updated = _apply_decisions(decisions)
    # Un marquage qui n'aboutit pas doit se VOIR. Depuis que le matcher n'écrit
    # plus dans tracking.csv, une offre n'y a aucune ligne tant qu'on ne l'a pas
    # marquée : si la création de ligne échoue (offre introuvable dans
    # selected_jobs/jobs_raw), l'ancien code renvoyait "0 décision enregistrée"
    # sous une bannière verte de succès.
    return redirect(url_for("offres", marked=updated, requested=requested))


@app.route("/offres/fiche/<job_id>", methods=["GET", "POST"])
def offer_detail(job_id):
    job = offer_followup.offer_index(JOBS_RAW_PATH, TRACKING_PATH).get(job_id)
    if job is None:
        return render_template("storage_error.html", message="Fiche introuvable ou identifiant partagé entre plusieurs annonces."), 404
    error, status = "", 200
    if request.method == "POST":
        try:
            offer_followup.edit(JOBS_RAW_PATH, job, request.form)
        except offer_followup.StaleEdit as exc:
            error, status = str(exc), 409
        except ValueError as exc:
            error, status = str(exc), 422
        except OSError:
            error, status = "Écriture impossible. Vérifiez l’espace disque et les droits du dossier de données.", 503
        else:
            return redirect(url_for("offer_detail", job_id=job_id, saved=request.form["action"]))
    entry = offer_followup.read_entries(JOBS_RAW_PATH).get(job_id, {})
    reminder = entry.get("reminder")
    state = offer_followup.reminder_state(reminder, job, offer_followup.paris_today())
    marked_on = job.get("applied_at", "")[:10]
    try:
        outside = manual_offer.outside_idf(job, _load_profile())
    except (OSError, ValueError, yaml.YAMLError):
        outside = False
    return render_template("offer_detail.html", job=job, entry=entry, reminder=reminder,
                           caption=offer_followup.reminder_caption(reminder, state) if reminder else "",
                           outside_idf=outside, marked_on=marked_on if offer_followup.valid_date(marked_on) else "",
                           revision=offer_followup.revision,
                           can_plan=job.get("status") in offer_followup.APPLIED and not job.get("archived"),
                           note_limit=offer_followup.NOTE_LIMIT, error=error, response_status=status), status


@app.route("/history")
def history():
    rows = _history_rows()
    entries = offer_followup.read_entries(JOBS_RAW_PATH)
    jobs = offer_followup.offer_index(JOBS_RAW_PATH, TRACKING_PATH)
    today = offer_followup.paris_today()
    for row in rows:
        key = row.get("job_id")
        row["has_detail"] = key in jobs
        reminder = entries.get(key, {}).get("reminder")
        if reminder and key in jobs:
            state = offer_followup.reminder_state(reminder, jobs[key], today)
            row["followup_label"] = offer_followup.reminder_caption(reminder, state)
    return render_template(
        "history.html",
        rows=rows,
        legacy_auto=_legacy_auto_rows(),
        platform_labels=PLATFORM_LABELS,
        status_labels=STATUS_LABELS,
        run_state=dict(_run_state),
    )


@app.route("/reports")
def reports():
    files    = _list_reports()
    selected = request.args.get("file")
    if not selected or selected not in files:
        selected = files[0] if files else None

    raw, html = (None, None)
    if selected:
        raw, html = _load_report(selected)

    return render_template(
        "reports.html",
        files=files,
        selected=selected,
        raw=raw,
        html=html,
        export_dir=EXPORT_DIR,
        run_state=dict(_run_state),
    )


def _lines(text):
    seen, out = set(), []
    for ln in (text or "").splitlines():
        v = ln.strip().strip(",;").strip()
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    return out


def _profil_form_values(profile):
    m = profile.get("matching") or {}
    titles = list(profile.get("target_titles") or [])
    return {
        "metier_principal": titles[0] if titles else "",
        "metiers_alternatifs": "\n".join(titles[1:]),
        "max_experience_years": m.get("max_experience_years", 2),
        "experience_tolerance_years": m.get("experience_tolerance_years", 0),
        "competences_principales": "\n".join(profile.get("must_have_keywords") or []),
        "competences_complementaires": "\n".join(profile.get("nice_to_have_keywords") or []),
        "metiers_exclus": "\n".join(get_title_exclude_keywords(profile)),
        "technos_exclues": "\n".join(m.get("unwanted_skills") or []),
    }


def _apply_profil_form(profile, form):
    """Retourne (profil mis à jour — copie, erreurs de saisie)."""
    p = copy.deepcopy(profile)
    errors = []
    principal = (form.get("metier_principal") or "").strip()
    if not principal:
        errors.append("Le métier principal est obligatoire (ex. « Data Analyst »).")
    titles = [principal] + [t for t in _lines(form.get("metiers_alternatifs"))
                            if t.lower() != principal.lower()]
    p["target_titles"] = [t for t in titles if t]
    p["must_have_keywords"] = _lines(form.get("competences_principales"))
    p["nice_to_have_keywords"] = _lines(form.get("competences_complementaires"))
    m = p.setdefault("matching", {})
    for key, label, hi in (("max_experience_years", "L'expérience acceptée", 15),
                           ("experience_tolerance_years", "La tolérance d'expérience", 10)):
        raw = (form.get(key) or "").strip()
        try:
            val = int(raw)
            if not 0 <= val <= hi:
                raise ValueError
            m[key] = val
        except ValueError:
            errors.append(f"{label} doit être un nombre entier entre 0 et {hi} (reçu : « {raw} »).")
    m["title_exclude_keywords"] = _lines(form.get("metiers_exclus"))
    m["unwanted_skills"] = _lines(form.get("technos_exclues"))
    original = profile.get("matching", {})
    defaults = {"title_exclude_keywords": get_title_exclude_keywords(profile), "unwanted_skills": [],
                "max_experience_years": 2, "experience_tolerance_years": 0}
    for key, default in defaults.items():
        if key not in original and m.get(key) == default:
            m.pop(key, None)
    if not m and "matching" not in profile:
        p.pop("matching")
    if not p["must_have_keywords"]:
        errors.append("Indiquez au moins une compétence principale (ex. sql).")
    return p, errors


@app.route("/profil", methods=["GET", "POST"])
def profil():
    from tools.check_profile import check_profile as _check_profile
    try:
        profile = _load_profile()
    except Exception as exc:
        return render_template("profil.html", f=_profil_form_values({}), zone_label="—",
                               errors=[f"Impossible de lire votre profil : {exc}. "
                                       "Lancez « python tools\\check_profile.py » pour le détail."],
                               saved=False, warnings=[], run_state=dict(_run_state))
    zones = profile.get("search_locations") or []
    zone_label = zones[0].get("label", zones[0].get("id")) if zones else "non configurée"
    ctx = {"zone_label": zone_label, "errors": [], "warnings": [], "saved": False,
           "run_state": dict(_run_state)}
    if request.method == "GET":
        return render_template("profil.html", f=_profil_form_values(profile), **ctx)

    updated, errors = _apply_profil_form(profile, request.form)
    if not errors:
        errors, warnings, _infos = _check_profile(updated)
        ctx["warnings"] = [w for w in warnings if "browser" not in w and "undetected" not in w]
    if _manual_busy():
        errors.append("Un run est en cours : réessayez à sa fin.")
    if errors:
        ctx["errors"] = errors
        return render_template("profil.html", f=dict(_profil_form_values(updated), **{
            "metier_principal": request.form.get("metier_principal", ""),
            "max_experience_years": request.form.get("max_experience_years", ""),
            "experience_tolerance_years": request.form.get("experience_tolerance_years", "")}), **ctx)
    backup = _save_profile(updated)
    ok, _out = manual_offer.run_matching(MANUAL_MATCHING_ROOT)
    ctx.update(saved=True, backup_name=os.path.basename(backup), matching_failed=not ok)
    return render_template("profil.html", f=_profil_form_values(updated), **ctx)
