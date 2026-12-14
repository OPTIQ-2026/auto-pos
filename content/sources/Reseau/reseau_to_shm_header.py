"""Contrat SHM du réseau. 
Lues : frame_id, camera_frame, predict_active.
Écrite : prediction_fibre uniquement.
"""
from shm.shm_manager import _read, _write

VARIABLES_LUES = ("frame_id", "camera_frame", "predict_active")
VARIABLE_ECRITE = "prediction_fibre"


def get(nom):
    """Lit une entrée SHM autorisée pour le réseau.

    Args:
        nom (str): frame_id, camera_frame ou predict_active.

    Returns:
        object: Valeur partagée, ou None si le paquet caméra est encore vide.

    Raises:
        KeyError: Le nom demandé ne fait pas partie des entrées du réseau.
    """
    if nom not in VARIABLES_LUES:
        raise KeyError(f"Le réseau ne lit pas {nom!r}.")
    return _read(nom)


def publier(resultat):
    """Écrit le résultat complet dans prediction_fibre, en une opération.

    Args:
        resultat (dict | None): Estimation liée à son numéro de trame, ou None à l'arrêt.
            Cette valeur n'est jamais utilisée comme une commande de platine.
    """
    _write(VARIABLE_ECRITE, resultat)
