from contextlib import contextmanager


from functools import lru_cache, wraps


from pathlib import Path


from tempfile import NamedTemporaryFile


from filelock import FileLock


import csv


import json


import logging


import os


from datetime import datetime


logger = logging.getLogger(__name__)


class CorruptJSONError(Exception):
    """Le fichier existe, contient des données, mais n'est pas du JSON valide.

    Ne doit jamais être catché silencieusement pour retomber sur une valeur
    par défaut — c'est exactement le scénario que ce module existe pour
    éviter. Une copie du contenu illisible est sauvegardée à côté du
    fichier original (voir .corrupt-<timestamp>) avant que l'exception ne
    soit levée, pour que rien ne soit perdu même si l'appelant ne gère pas
    proprement l'erreur.
    """


def _backup_corrupt_file(path, raw_content):
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = f"{path}.corrupt-{ts}"
    try:
        with open(backup_path, "w", encoding="utf-8") as f:
            f.write(raw_content)
    except OSError:
        return None
    return backup_path


def _backup_existing(path):
    """Copie `path` vers `path + '.bak'` s'il existe déjà. Best-effort —
    ne bloque jamais une écriture si la copie échoue."""
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as src:
            content = src.read()
        atomic_write_text(f"{path}.bak", content)
    except OSError as e:
        logger.warning(f"[io_utils] Backup de {path} échoué (non bloquant) : {e}")


@lru_cache(maxsize=64)
def _lock_for(path):
    return FileLock(path)


def data_lock(raw_path="app/data/jobs/jobs_raw.json"):
    directory = Path(raw_path).resolve().parent
    directory.mkdir(parents=True, exist_ok=True)
    return _lock_for(str(directory / ".mutation.lock"))


def serialized(path_for):
    """Use the same interprocess lock for a complete read/modify/write operation."""
    def decorate(function):
        @wraps(function)
        def wrapper(*args, **kwargs):
            with data_lock(path_for(*args, **kwargs)):
                return function(*args, **kwargs)
        return wrapper
    return decorate


def matching_marker(raw_path):
    return Path(raw_path).with_name(".matching-pending")


def invalidate_matching(raw_path):
    atomic_write_text(matching_marker(raw_path), "Recalcul nécessaire")


@contextmanager
def _atomic_file(path, backup=False, newline=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile(mode="w", encoding="utf-8", newline=newline,
                              prefix=path.name + ".", suffix=".tmp", dir=path.parent, delete=False)
    try:
        with temp as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        if backup:
            _backup_existing(str(path))
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def atomic_write_json(path, data, ensure_ascii=False, indent=2, backup=False):
    with _atomic_file(path, backup) as stream:
        json.dump(data, stream, ensure_ascii=ensure_ascii, indent=indent)


def atomic_write_text(path, text, backup=False):
    with _atomic_file(path, backup) as stream:
        stream.write(text)


def atomic_write_csv(path, rows, fieldnames, backup=False):
    with _atomic_file(path, backup, newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def safe_read_json(path, default):
    """Lit un JSON depuis `path` en distinguant trois cas :

      - fichier absent -> `default` (cas normal du premier run)
      - fichier présent mais vide (0 octet ou uniquement des espaces) ->
        `default` — rien à perdre : un fichier réellement corrompu contient
        TOUJOURS un contenu non-vide illisible, un fichier vide n'a jamais
        pu être écrasé silencieusement par erreur puisqu'il ne représentait
        déjà aucune donnée
      - fichier présent, non-vide, JSON invalide -> CorruptJSONError levée
        (jamais retourné comme `default`). Une sauvegarde du contenu brut
        est écrite à côté (path + '.corrupt-<timestamp>') avant de lever
        l'exception.

    L'appelant qui veut un comportement "fatal, message clair" doit laisser
    l'exception remonter (ou la catcher explicitement pour afficher un
    message adapté) — ne jamais la catcher pour retourner `default`.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except FileNotFoundError:
        return default

    if not raw.strip():
        logger.info(f"[io_utils] {path} existe mais est vide — traité comme absent.")
        return default

    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        backup_path = _backup_corrupt_file(path, raw)
        backup_msg = f"Sauvegarde du contenu illisible : {backup_path}" if backup_path else "Échec de la sauvegarde du contenu illisible."
        raise CorruptJSONError(
            f"{path} existe et contient {len(raw)} caractère(s) mais n'est pas un JSON "
            f"valide ({e}). {backup_msg} Le fichier original n'a PAS été modifié. "
            f"Inspectez/réparez manuellement, ou restaurez depuis un backup connu "
            f"(app/data/backups/) avant de relancer."
        ) from e
