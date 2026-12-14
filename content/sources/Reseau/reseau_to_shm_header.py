"""Contrat SHM du réseau.
Lues : frame_id, camera_frame, arret_demande.
Écrite : prediction_fibre uniquement.
"""
from shm.shm_manager import _read, _write

VARIABLES_LUES = ("frame_id", "camera_frame", "arret_demande")
VARIABLE_ECRITE = "prediction_fibre"


def get(nom):
    if nom not in VARIABLES_LUES:
        raise KeyError(f"Le réseau ne lit pas {nom!r}.")
    return _read(nom)


def publier(resultat):
    """Écrit le résultat en une fois, avec le numéro de l'image associée."""
    _write(VARIABLE_ECRITE, resultat)
