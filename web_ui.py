"""Démarre Job Bot dans le navigateur de votre choix."""
import os
from pathlib import Path

import yaml

from app.src.io_utils import atomic_write_text, data_lock
from tools.check_profile import PROFILE, check_profile

ROOT = Path(__file__).resolve().parent


def main():
    os.chdir(ROOT)
    with data_lock(ROOT / "app/data/jobs/jobs_raw.json"):
        if not PROFILE.exists():
            atomic_write_text(PROFILE, PROFILE.with_name("candidate_profile.example.yaml").read_text("utf-8"))
    try:
        errors = check_profile(yaml.safe_load(PROFILE.read_text("utf-8")))[0]
    except (OSError, ValueError, yaml.YAMLError) as exc:
        errors = [str(exc)]
    if errors:
        raise SystemExit("Vérifiez app/config/candidate_profile.yaml.\n" + "\n".join(errors))
    from app.src.web.app import app
    print("Ouvrez http://127.0.0.1:5000 dans votre navigateur. Ctrl+C pour quitter.")
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
