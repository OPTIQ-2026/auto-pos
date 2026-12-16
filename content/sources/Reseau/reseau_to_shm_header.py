"""Contrat SHM du réseau. 
Lues : frame_id, camera_frame, predict_active.
Écrite : prediction_fibre uniquement.
"""

# La mémoire partagée (SHM) permet aux programmes du montage d’échanger
# des données. Ce fichier regroupe les accès utilisés par le réseau.

from shm.shm_manager import _read, _write

# frame_id désigne la dernière image et camera_frame contient ses données.
# predict_active indique si le calcul doit être actif ou en pause.
VARIABLES_LUES = ("frame_id", "camera_frame", "predict_active")
# Le réseau transmet toutes les informations de sortie dans une seule variable.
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
    # On vérifie le nom avant la lecture pour signaler immédiatement
    # une faute de frappe ou une variable étrangère à ce module.
    if nom not in VARIABLES_LUES:
        raise KeyError(f"Le réseau ne lit pas {nom!r}.")
    return _read(nom)


def publier(resultat):
    """Écrit le résultat complet dans prediction_fibre, en une opération.

    Args:
        resultat (dict | None): Estimation liée à son numéro de trame, ou None à l'arrêt.
            Cette valeur n'est jamais utilisée comme une commande de platine.
    """
    # On publie ensemble le numéro de trame, les heures, la hauteur et
    # l’erreur éventuelle. Publier None efface le résultat en pause ou à l’arrêt.
    _write(VARIABLE_ECRITE, resultat)
