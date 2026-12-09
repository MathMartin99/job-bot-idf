"""Parcours navigateur sur des installations vierges et fictives de cette édition."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = "Analyse de données SQL et Excel pour les équipes commerciales. Tableaux de bord Power BI, reporting Python et restitution des résultats. Profil junior."


def fixture(root):
    for folder in ("app/src", "tools"):
        for src in (ROOT / folder).rglob("*"):
            if src.is_file() and src.suffix in {".py", ".css", ".html"}:
                dest = root / src.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest)
    config = root / "app/config"
    config.mkdir(parents=True)
    shutil.copyfile(ROOT / "app/config/candidate_profile.example.yaml", config / "candidate_profile.example.yaml")
    shutil.copyfile(ROOT / "web_ui.py", root / "web_ui.py")


@contextmanager
def server(root, port):
    # Le lanceur de production initialise et valide le profil. Seul le port est substitué.
    code = ("import sys,runpy,flask; sys.path.insert(0,'.'); start=flask.Flask.run; "
            f"flask.Flask.run=lambda self,**k:start(self,**dict(k,port={port})); "
            "runpy.run_path('web_ui.py',run_name='__main__')")
    with (root/"server.log").open("a", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable,"-IB","-c",code],cwd=root,stdout=log,stderr=log)
        try:
            url=f"http://127.0.0.1:{port}"
            for _ in range(150):
                if proc.poll() is not None:
                    raise RuntimeError((root/"server.log").read_text("utf-8",errors="replace")[-2000:])
                try:
                    with urlopen(url,timeout=.4):
                        break
                except OSError:
                    time.sleep(.1)
            else:
                raise TimeoutError("Démarrage du serveur local.")
            yield url
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def scenario(browser, root, size, captures):
    width, height = size
    fixture(root)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port = sock.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    page=browser.new_page(viewport={"width":width,"height":height})
    errors=[]
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("dialog", lambda dialog: dialog.accept())
    page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(url+"/") else route.abort())
    today=datetime.now(ZoneInfo("Europe/Paris")).date()
    def go(path):
        assert page.goto(url+path).status==200,path
        assert page.evaluate("document.documentElement.scrollWidth")<=width,(path,width)
    def shoot(label):
        if captures:
            page.screenshot(path=captures/f"{label}-{width}.png",full_page=True)
    def card():
        return page.locator("article").filter(has_text="Atelier fictif Paris")
    def click(name):
        page.get_by_role("button",name=name,exact=True).click()
    def status(text):
        assert text in page.locator("[role=status]").first.inner_text(),text
    with server(root,port):
        go("/")
        assert "Aucune relance prévue" in page.locator("main").inner_text()
        page.keyboard.press("Tab")
        assert "Aller au contenu" in page.locator(":focus").inner_text()
        go("/profil")
        page.locator("#metier_principal").fill("")
        page.locator("form").evaluate("(f)=>f.noValidate=true")
        click("Enregistrer et vérifier")
        assert "obligatoire" in page.locator(".alert-danger").inner_text()
        page.locator("#metier_principal").fill("Data Analyst")
        click("Enregistrer et vérifier")
        status("Profil enregistré")
        for place, company, decision in (("Paris 75012","Paris","Bonne piste"),("Nanterre (92)","Banlieue","Bonne piste"),
                                         ("Nantes (44)","Ouest","Hors Île-de-France")):
            go("/offres?ajouter=1")
            form=page.locator("#addOfferForm")
            if company=="Paris":
                form.evaluate("(f)=>f.noValidate=true")
                click("Ajouter et analyser")
                assert "obligatoire" in page.locator(".alert-danger").inner_text()
            for field,value in dict(title="Data Analyst",company="Atelier fictif "+company,location=place,
                                    description=DESCRIPTION,source="Entreprise").items():
                form.locator(f"[name={field}]").fill(value)
            click("Ajouter et analyser")
            status(decision)
        go("/")
        assert "Atelier fictif Ouest" not in page.locator("main").inner_text()
        assert "1 offre hors Île-de-France" in page.locator("main").inner_text()
        for view in ("/offres", "/offres?filtre=selected", "/offres?filtre=review"):
            go(view)
            assert page.locator("article").filter(has_text="Atelier fictif Ouest").count()==0
        go("/offres?filtre=toutes")
        assert page.locator("article").count()==3
        outside_card=page.locator("article").filter(has_text="Atelier fictif Ouest")
        assert "Hors Île-de-France" in outside_card.inner_text()
        assert int(outside_card.locator(".score strong").inner_text()) > 100
        outside_card.get_by_role("link",name="Notes et relance").click()
        assert "Hors Île-de-France" in page.locator("main").inner_text()
        go("/offres?filtre=toutes")
        card().get_by_role("link",name="Notes et relance").click()
        detail_path=page.url.removeprefix(url)
        assert page.get_by_label("Date de relance").count()==0
        for note in ("Premier contact","Revoir le reporting SQL."):
            page.get_by_label("Note personnelle").fill(note)
            click("Enregistrer la note")
            status("Note enregistrée")
            assert page.get_by_label("Note personnelle").input_value()==note
        go("/offres")
        card().get_by_role("button",name="Postulé",exact=True).click()
        status("1 décision")
        go("/history")
        assert "Postulé" in page.locator("tbody").inner_text()
        assert page.locator("#histMeta").inner_text().strip()=="1 action enregistrée."
        assert page.locator("#histCount").inner_text()=="1 résultat"
        page.locator("#histSearch").fill("sans correspondance")
        assert page.locator("#histCount").inner_text()=="Aucun résultat"
        page.locator("#histSearch").fill("")
        page.get_by_role("link",name="Notes et relance").click()
        for delta,label in ((8,"À venir"),(0,"Aujourd’hui"),(-1,"En retard")):
            page.get_by_label("Date de relance").fill(str(today+timedelta(days=delta)))
            assert page.locator("#date-warning").is_visible()==(delta<0)
            click("Enregistrer la date")
            status("Date de relance enregistrée")
            go("/")
            agenda=page.get_by_role("region",name="Mes relances")
            assert label in agenda.inner_text() and "Atelier fictif Paris" in agenda.inner_text()
            if delta<0:
                shoot("relance")
            agenda.get_by_role("link",name="Data Analyst").click()
        click("Relance effectuée")
        status("Relance marquée comme effectuée")
        confirmation = "Marquée comme effectuée le " + today.strftime("%d/%m/%Y")
        due = "Échéance prévue le " + (today-timedelta(days=1)).strftime("%d/%m/%Y")
        assert confirmation in page.locator("main").inner_text() and due in page.locator("main").inner_text()
        go("/offres?filtre=toutes")
        card().get_by_role("link",name="Modifier",exact=True).click()
        page.locator("#add_title").fill("Analyste BI modifié")
        page.locator("#add_location").fill("Créteil (94)")
        page.locator("#add_url").fill("https://example.invalid/emploi/fictif")
        page.get_by_role("button",name="Enregistrer et ré-analyser").click()
        status("Offre modifiée")
        go("/offres?filtre=toutes")
        card().get_by_role("button",name="Archiver").click()
        status("Offre archivée")
        go("/offres?filtre=archives")
        card().get_by_role("link",name="Notes et relance").click()
        assert "Archivée" in page.locator("main").inner_text()
        assert page.get_by_label("Note personnelle").input_value()==note
        go("/offres?filtre=archives")
        card().get_by_role("button",name="Restaurer").click()
        status("Offre restaurée")
        go("/reports")
        click("Créer un rapport")
        assert "Atelier fictif Banlieue" in page.locator(".report-body").inner_text()
        assert "Atelier fictif Ouest" not in page.locator(".report-body").inner_text()
        assert note not in page.locator(".report-body").inner_text()
    with server(root,port):
        go(detail_path)
        assert "Analyste BI modifié" in page.locator("h1").inner_text()
        assert page.get_by_label("Note personnelle").input_value()==note
        assert confirmation in page.locator("main").inner_text()
        assert page.get_by_role("link",name="Ouvrir l’annonce").get_attribute("href").endswith("/fictif")
        shoot("fiche")
        for path in ("/","/profil","/offres?filtre=toutes","/history","/reports","/settings","/maintenance","/aide"):
            go(path)
        go("/history")
        assert confirmation in page.locator("tbody").inner_text()
        assert "Postulé" in page.locator("tbody").inner_text()
        shoot("historique")
        go("/offres?filtre=toutes")
        assert page.locator("article").count()==3 and card().get_by_role("button",name="Archiver").is_visible()
        go("/maintenance")
        with page.expect_download() as downloaded:
            click("Télécharger la sauvegarde")
        assert downloaded.value.suggested_filename.endswith(".zip")
        downloaded.value.save_as(root/"sauvegarde.zip")
    restored=root/"restauration"
    fixture(restored)
    with ZipFile(root/"sauvegarde.zip") as archive:
        for item in archive.namelist():
            path=Path(item)
            assert not path.is_absolute() and ".." not in path.parts
            assert path.parts[:2] in {("app","data"),("app","config")}
            if item!="app/config/candidate_profile.example.yaml":
                archive.extract(item,restored)
    with server(restored,port):
        go(detail_path)
        assert page.get_by_label("Note personnelle").input_value()==note
        assert confirmation in page.locator("main").inner_text()
        go("/history")
        assert "Postulé" in page.locator("tbody").inner_text()
        go("/reports")
        assert "Atelier fictif Banlieue" in page.locator(".report-body").inner_text()
    page.close()
    assert not errors,errors
    print(f"Parcours complet validé en {width} x {height}.",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--captures",type=Path)
    parser.add_argument("--chrome",action="store_true",help="Utiliser Chrome installé pour cet essai")
    args=parser.parse_args()
    if args.captures:
        args.captures.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome" if args.chrome else None,headless=True,
                                   args=["--disable-background-networking"])
        try:
            for size in ((1440,900),(1280,720),(390,844)):
                with tempfile.TemporaryDirectory() as tmp:
                    scenario(browser,Path(tmp),size,args.captures)
        finally:
            browser.close()


if __name__=="__main__":
    main()
