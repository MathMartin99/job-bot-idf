import re


FORM_PREFIXES = (
    "formation", "contrat", "statut", "localisation",
    "diplôme", "branche", "niveau d", "mission qui"
)


def normalize(text):
    return re.sub(r"\s+", " ", str(text).lower()).strip()


def make_summary(description, max_chars=300):
    text = re.sub(r"\s+", " ", description).strip()
    sentences = re.split(r"(?<=[.!?])\s+", text)
    for s in sentences:
        s = s.strip()
        if len(s) < 80:
            continue
        if any(normalize(s).startswith(p) for p in FORM_PREFIXES):
            continue
        return s[:max_chars] + ("..." if len(s) > max_chars else "")
    return text[:max_chars] + ("..." if len(text) > max_chars else "")


from app.src.manual_offer import safe_url


def _markdown_text(value):
    """Un champ importé occupe une seule cellule ou ligne de texte."""
    import html
    text = html.escape(" ".join(str(value).split()), quote=False)
    punctuation = '\\`*_{}[]()|#!~'
    return "".join('\\' + char if char in punctuation else char for char in text)


def manual_report(jobs, now, profile=None):
    from app.src.manual_offer import outside_idf
    if profile:
        jobs = [job for job in jobs if not outside_idf(job, profile)]
    lines = [f"# Classement du {now}", "", "Offres à traiter au moment de la création du rapport.", ""]
    for j in jobs:
        decision = "Bonne piste" if j.get("decision") == "selected" else "À vérifier"
        lines += [f"## {_markdown_text(j.get('title', ''))}", "",
                  f"{decision} · {int(j.get('score', 0))} pts", "",
                  f"Entreprise : {_markdown_text(j.get('company', ''))}", "",
                  f"Lieu : {_markdown_text(j.get('location') or 'Localisation à vérifier')}", "",
                  f"Source : {_markdown_text(j.get('manual_source') or 'Ajout manuel')}", "",
                  _markdown_text(make_summary(j.get('description', ''))), ""]
        if safe_url(j.get("url")):
            lines += ["Lien : " + _markdown_text(j["url"]), ""]
    if not jobs:
        lines.append("Aucune offre à traiter.")
    return "\n".join(lines)
