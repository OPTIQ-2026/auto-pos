
from pathlib import Path
import sys

# Ajouter content/sources au chemin de recherche Python
SOURCES_DIRECTORY = Path(__file__).resolve().parents[1]

if str(SOURCES_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(SOURCES_DIRECTORY))

from shm.shm_manager import _read, _write
from shm.shm_config import SHARED_VARIABLES


def get(nom_variable):
    """Lit une variable dans la mémoire partagée."""

    if nom_variable not in SHARED_VARIABLES:
        raise NameError(
            f"La variable '{nom_variable}' n'existe pas dans shm_config.py"
        )

    return _read(nom_variable)


def set(nom_variable, new_value):
    """Écrit une variable dans la mémoire partagée."""

    if nom_variable not in SHARED_VARIABLES:
        raise NameError(
            f"La variable '{nom_variable}' n'existe pas dans shm_config.py"
        )

    _write(nom_variable, new_value)
