"""Validation locale du profil de l'édition Île-de-France."""
from pathlib import Path

import yaml

PROFILE = Path(__file__).resolve().parents[1] / "app/config/candidate_profile.yaml"
LISTS = ("target_titles", "locations", "work_modes", "experience_level", "must_have_keywords", "nice_to_have_keywords")
DEPARTMENTS = {"75", "77", "78", "91", "92", "93", "94", "95"}


def texts(values):
    return isinstance(values, list) and all(isinstance(item, str) and item.strip() for item in values)


def structure_errors(profile):
    if not isinstance(profile, dict):
        return ["Le profil doit être un dictionnaire YAML."]
    errors = []
    if profile.keys() - {*LISTS, "matching", "search_locations"}:
        errors.append("Le profil contient une section inconnue de cette édition.")
    for key in LISTS:
        if not texts(profile.get(key)) or (key in {"target_titles", "must_have_keywords"} and not profile[key]):
            errors.append(f"Vérifiez la liste {key}.")
    zones = profile.get("search_locations")
    if not isinstance(zones, list) or len(zones) != 1 or not isinstance(zones[0], dict):
        errors.append("Une seule destination Île-de-France est requise.")
    else:
        z = zones[0]
        if (z.get("id") != "ile_de_france" or z.get("strict_area") is not True
                or z.keys() - {"id", "label", "strict_area", "core_locations", "accepted_locations", "zone_labels"}
                or not texts(z.get("accepted_locations")) or not texts(z.get("core_locations"))
                or {s for s in z["accepted_locations"] if s.isdecimal()} != DEPARTMENTS
                or not isinstance(z.get("label"), str) or not isinstance(z.get("zone_labels"), dict)
                or not all(isinstance(x, str) for x in z["zone_labels"].values())):
            errors.append("Rétablissez la zone et les huit départements depuis le profil exemple.")
    m = profile.get("matching", {})
    if not isinstance(m, dict):
        return errors + ["matching doit être une section YAML."]
    for key in ("title_exclude_keywords", "senior_title_keywords", "unwanted_skills"):
        if key in m and not texts(m[key]):
            errors.append(f"matching.{key} doit être une liste de textes.")
    for key, limit in (("max_experience_years", 15), ("experience_tolerance_years", 10), ("unwanted_skill_penalty", 100)):
        if key in m and (type(m[key]) is not int or not 0 <= m[key] <= limit):
            errors.append(f"matching.{key} attend un entier de 0 à {limit}.")
    if m.get("skill_match", "substring") not in ("substring", "word"):
        errors.append("Le mode de recherche des compétences est invalide.")
    return errors


def check_profile(profile):
    errors = structure_errors(profile)
    if not errors:
        wanted = {s.casefold() for s in profile["must_have_keywords"] + profile["nice_to_have_keywords"]}
        if any(s.casefold() in wanted for s in profile.get("matching", {}).get("unwanted_skills", [])):
            errors.append("Une compétence figure à la fois parmi les critères recherchés et exclus.")
    return errors, [], []


if __name__ == "__main__":
    try:
        errors = check_profile(yaml.safe_load(PROFILE.read_text("utf-8")))[0]
    except (ValueError, OSError, yaml.YAMLError) as exc:
        errors = [str(exc)]
    print("\n".join(errors) if errors else "Profil valide.")
    raise SystemExit(bool(errors))
