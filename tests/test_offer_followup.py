"""Exerce le carnet partagé dans un espace fictif, avec les formulaires Flask."""
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.src import manual_offer, offer_followup as book
from app.src.backlog import BacklogProtectionError, new_tracking_row, TRACKING_HEADERS
from app.src.io_utils import atomic_write_csv, atomic_write_json
from app.src.web import app as web


class ParisCalendar(unittest.TestCase):
    def test_midnight_in_winter_and_summer(self):
        for month, hour in ((12, 23), (7, 22)):
            before = datetime(2026, month, 7, hour-1, 59, tzinfo=timezone.utc)
            after = datetime(2026, month, 7, hour, 0, tzinfo=timezone.utc)
            self.assertEqual(book.paris_today(before), date(2026, month, 7))
            self.assertEqual(book.paris_today(after), date(2026, month, 8))


class OfferFollowup(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.raw = self.root / "jobs_raw.json"
        self.tracking = self.root / "tracking.csv"
        self.file = self.raw.with_name("offer_followup.json")
        self.job = dict(id="manual-a", platform="manual", title="Analyste BI", company="Atelier fictif",
                        location="Paris", description="Exemple " * 16, url="")
        atomic_write_json(self.raw, [self.job])
        for name, path in {"JOBS_RAW_PATH":self.raw, "SELECTED_JOBS_PATH":self.root/"selected.json",
                           "TRACKING_PATH":self.tracking, "PROFILE_PATH":self.root/"profil.yaml"}.items():
            stack.enter_context(patch.object(web, name, str(path)))
        self.client = web.app.test_client()
        self.url = "/offres/fiche/manual-a"
        self.today = date(2026, 12, 7)
        stack.enter_context(patch.object(book, "paris_today", return_value=self.today))

    def post(self, url, data):
        with self.client.session_transaction() as state:
            state["csrf"] = "test-local"
        return self.client.post(url, data=data, headers={"X-CSRF-Token":"test-local"})

    def edit(self, action, **data):
        field = "note" if action in ("note", "erase") else "reminder"
        current = book.read_entries(self.raw).get(self.job["id"], {}).get(field)
        return self.post(self.url, dict(action=action, revision=book.revision(current), **data))

    def mark(self, status):
        self.assertIn("marked=1", self.post("/mark", {"decision_manual-a":status}).location)

    def test_note_empty_size_erase(self):
        self.assertEqual(self.edit("note", note="  ").status_code, 422)
        self.assertEqual(self.edit("note", note="x"*5001).status_code, 422)
        self.assertFalse(self.file.exists())
        self.assertEqual(self.edit("note", note="x"*5000).status_code, 302)
        self.assertEqual(self.edit("erase").status_code, 302)
        self.assertEqual(book.read_entries(self.raw), {})

    def test_note_all_rankings_escaped_and_private(self):
        for decision in ("selected", "review", "rejected"):
            with self.subTest(decision=decision):
                atomic_write_json(self.raw, [dict(self.job, decision=decision)])
                original = self.raw.read_bytes()
                value = "<script>exemple</script> " + decision
                self.assertEqual(self.edit("note", note=value).status_code, 302)
                html = self.client.get(self.url).get_data(as_text=True)
                self.assertIn("&lt;script&gt;exemple&lt;/script&gt;", html)
                self.assertNotIn(value, html)
                self.assertEqual(self.raw.read_bytes(), original)
                self.assertFalse(self.tracking.exists())

    def test_note_after_mark_and_history_only(self):
        self.mark("applied")
        self.raw.unlink()
        self.assertEqual(self.edit("note", note="Prochain entretien").status_code, 302)
        self.assertIn("Notes et relance", self.client.get("/history").get_data(as_text=True))
        self.assertIn("Prochain entretien", self.client.get(self.url).get_data(as_text=True))

    def test_collision_and_unknown_id(self):
        atomic_write_json(self.raw, [self.job, dict(self.job, company="Autre exemple")])
        self.assertEqual(self.edit("note", note="Privé").status_code,404)
        self.assertEqual(self.client.get("/offres/fiche/inconnue").status_code,404)
        self.assertFalse(self.file.exists())

    def test_reminder_requires_application_and_is_optional(self):
        self.assertEqual(self.edit("plan", date="2026-12-07").status_code,422)
        self.mark("applied")
        self.assertFalse(self.file.exists())
        self.assertEqual(book.agenda(self.raw, self.tracking), [])
        for bad in ("", "2026-02-29", "20261208"):
            self.assertEqual(self.edit("plan", date=bad).status_code,422)
        self.assertFalse(self.file.exists())

    def test_calendar_order_and_states(self):
        jobs = [dict(self.job, id=str(i)) for i in range(3)]
        atomic_write_json(self.raw, jobs)
        atomic_write_csv(self.tracking,[new_tracking_row(j,"applied") for j in jobs],TRACKING_HEADERS)
        for job, due in zip(jobs, ("2026-12-15","2026-12-07","2026-12-06")):
            book.edit(self.raw, dict(job,status="applied"), dict(action="plan", date=due, revision=book.revision(None)))
        rows = book.agenda(self.raw,self.tracking,self.today)
        self.assertEqual([r["label"] for r in rows], ["En retard","Aujourd’hui","À venir"])
        self.assertEqual([r["id"] for r in rows], ["2","1","0"])

    def test_retrospective_schedule_and_confirmation_are_distinct(self):
        row = new_tracking_row(self.job, "applied", when="2026-12-07 10:00")
        atomic_write_csv(self.tracking, [row], TRACKING_HEADERS)
        for day in ("2026-12-07", "2026-12-08", "2026-12-06"):
            self.assertEqual(self.edit("plan", date=day).status_code, 302)
            detail = self.client.get(self.url).get_data(as_text=True)
            warning = detail.split('id="date-warning"', 1)[1].split(">", 1)[0]
            self.assertEqual("hidden" not in warning, day < "2026-12-07")
        self.assertEqual(self.edit("done").status_code, 302)
        expected = "Marquée comme effectuée le 07/12/2026 · Échéance prévue le 06/12/2026"
        for page in (self.url, "/history"):
            self.assertIn(expected, self.client.get(page).get_data(as_text=True))
        self.edit("plan", date="2026-12-10")
        self.assertNotIn("confirmed_on", book.read_entries(self.raw)["manual-a"]["reminder"])

    def test_legacy_confirmation_without_date(self):
        self.mark("applied")
        atomic_write_json(self.file, {"manual-a": {"reminder": {"date":"2026-12-06", "state":"done"}}})
        initial = self.file.read_bytes()
        for page in (self.url, "/history"):
            html = self.client.get(page).get_data(as_text=True)
            self.assertIn("date de confirmation inconnue", html)
            self.assertIn("Échéance prévue le 06/12/2026", html)
        self.assertEqual(initial, self.file.read_bytes())

    def test_done_new_date_cancel_and_close(self):
        self.mark("already_applied")
        for action, fields in [("plan",{"date":"2026-12-07"}),("done",{}),("plan",{"date":"2026-12-15"}),("cancel",{})]:
            self.assertEqual(self.edit(action, **fields).status_code,302)
            self.assertEqual(bool(book.agenda(self.raw,self.tracking)), action=="plan")
        self.assertIn("Annulée", self.client.get(self.url).get_data(as_text=True))
        self.edit("plan", date="2026-12-20")
        self.mark("manually_rejected")
        self.assertFalse(book.agenda(self.raw,self.tracking))
        self.assertIn("Clôturée", self.client.get(self.url).get_data(as_text=True))
        self.mark("applied")
        self.assertFalse(book.agenda(self.raw,self.tracking))
        self.assertEqual(self.edit("plan", date="2027-01-03").status_code,302)

    def test_archive_edit_restore_restart_without_url(self):
        self.edit("note", note="Un entretien")
        self.mark("applied")
        self.edit("plan", date="2026-12-07")
        manual_offer.set_archived(self.job["id"], True, self.raw)
        self.assertFalse(book.agenda(self.raw,self.tracking))
        detail = self.client.get(self.url).get_data(as_text=True)
        self.assertIn("Suspendue", detail)
        self.assertIn("Un entretien", detail)
        self.assertEqual(self.edit("done").status_code,422)
        edited = dict(self.job, title="Autre titre", location="Nanterre (92)", url="https://example.invalid/offre", source="Test")
        manual_offer.update_job(self.job["id"], edited, self.raw)
        manual_offer.set_archived(self.job["id"], False, self.raw)
        self.assertEqual(book.agenda(self.raw,self.tracking)[0]["title"], "Autre titre")
        self.assertIn("Un entretien", web.app.test_client().get(self.url).get_data(as_text=True))

    def test_csrf_and_stale_tabs(self):
        self.assertEqual(self.client.post(self.url, data={"action":"erase"}).status_code,403)
        self.assertEqual(self.client.get(self.url,headers={"Host":"example.invalid"}).status_code,400)
        self.edit("note", note="Version récente")
        old = self.post(self.url,dict(action="note",note="Ancien onglet",revision=book.revision(None)))
        self.assertEqual(old.status_code,409)
        self.assertEqual(book.read_entries(self.raw)["manual-a"]["note"],"Version récente")

    def test_atomic_failure_and_backup(self):
        self.edit("note",note="Première version")
        self.edit("note",note="Deuxième version")
        self.assertEqual(json.loads(Path(str(self.file)+".bak").read_text("utf-8"))["manual-a"]["note"],"Première version")
        with patch.object(book,"atomic_write_json",side_effect=OSError("interruption fictive")):
            self.assertEqual(self.edit("erase").status_code,503)
        self.assertEqual(book.read_entries(self.raw)["manual-a"]["note"],"Deuxième version")

    def test_corruption_blocks_read_and_write(self):
        for raw in ('', '{', '[]', '{"a":{"note":3}}', '{"a":{"reminder":{"state":"planned","date":"invalide"}}}'):
            self.file.write_text(raw,"utf-8")
            self.assertEqual(self.client.get(self.url).status_code,409)
            with self.assertRaises(BacklogProtectionError):
                book.edit(self.raw,self.job,dict(action="erase"))
            self.assertEqual(self.file.read_text("utf-8"),raw)

    def test_concurrent_processes_merge_note_and_reminder(self):
        script = ("import sys; sys.path.insert(0,sys.argv[1]); from app.src import offer_followup as b; "
                  "b.edit(sys.argv[2], dict(id='manual-a',status='applied'), "
                  "dict(action=sys.argv[3],note='Note fictive',date='2026-12-08',revision=b.revision(None)))")
        def child(action):
            subprocess.run([sys.executable,"-IB","-c",script,str(ROOT),str(self.raw),action],
                           cwd=self.root,check=True,timeout=30)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(child,("plan","note")))
        entry = book.read_entries(self.raw)["manual-a"]
        self.assertEqual((entry["note"],entry["reminder"]["date"]),("Note fictive","2026-12-08"))
        self.assertFalse(list(self.root.glob("*.tmp")))
