"""Contrôles de l'édition autonome sur des données de démonstration."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import yaml

from app.src.matching.matcher import classify_job
from app.src.manual_offer import outside_idf
from app.src.web import app as web
from tools.check_profile import check_profile


class Edition(unittest.TestCase):
    def setUp(self):
        self.profile=yaml.safe_load((Path(__file__).resolve().parents[1]/"app/config/candidate_profile.example.yaml").read_text("utf-8"))

    def test_single_region_and_departments(self):
        self.assertFalse(check_profile(self.profile)[0])
        zones = self.profile["search_locations"]
        self.assertTrue(check_profile(dict(self.profile,search_locations=zones*2))[0])
        for area in ("75","77","78","91","92","93","94","95","69"):
            job = dict(title="Data Analyst",location=f"({area})",description="Analyse de données SQL et Excel Power BI junior", platform="manual")
            decision = classify_job(job,self.profile)[0]
            self.assertEqual(decision,"review" if area=="69" else "selected",area)
            self.assertEqual(outside_idf(job,self.profile),area=="69")

    def test_geography_before_scoring_and_after_archiving(self):
        for place, expected in (("Nantes (44)", True), ("44000 Nantes", True), ("Paris, Texas", True),
                                ("Nanterre (92)", False), ("Paris 75012", False), ("Télétravail", False),
                                ("", False), ("Montreuil", False)):
            self.assertEqual(outside_idf(dict(location=place,archived=True),self.profile),expected,place)
        self.assertFalse(outside_idf({"location":"Nantes (44)"},{"search_locations":[]}))

    def test_routes_inventory_and_csrf(self):
        allowed = {"static","index","offres","settings","profil","history","reports","aide","maintenance","download_backup",
                   "create_report","mark","offer_detail","offres_ajouter","offres_modifier","offres_archiver","offres_restaurer","retry_matching"}
        self.assertEqual({rule.endpoint for rule in web.app.url_map.iter_rules()},allowed)
        client=web.app.test_client()
        for rule in web.app.url_map.iter_rules():
            if "POST" in rule.methods:
                self.assertEqual(client.post(rule.rule.replace("<job_id>","fictive")).status_code,403)
        self.assertEqual(client.get("/", headers={"Host":"example.invalid"}).status_code,400)

    def test_snapshot_contains_consistent_private_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            data=root/"app/data/jobs"
            data.mkdir(parents=True)
            note=data/"offer_followup.json"
            note.write_text(json.dumps({"fictive":{"note":"Brouillon"}}),"utf-8")
            with patch.object(web,"BASE_DIR",root),patch.object(web,"JOBS_RAW_PATH",data/"jobs_raw.json"):
                client=web.app.test_client()
                with client.session_transaction() as state:
                    state["csrf"]="locale"
                result=client.post("/maintenance/sauvegarde",data={"csrf_token":"locale"})
                self.assertEqual(result.status_code,200)
                with ZipFile(io.BytesIO(result.data)) as archive:
                    self.assertEqual(archive.namelist(),["app/data/jobs/offer_followup.json"])
                    self.assertEqual(archive.read(archive.namelist()[0]),note.read_bytes())
