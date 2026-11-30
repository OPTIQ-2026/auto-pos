"""
stepper_to_shm_header.py

Interface de communication entre les programmes.

Les variables déclarées dans shm_config.SHARED_VARIABLES passent par la mémoire partagée.
Les autres (les EXEMPLES ci-dessous) restent locales à ce processus.
"""

# SECTION 0 : SHM Interface Import

import time
from contextlib import contextmanager

from shm.shm_manager import _read, _write
from shm.shm_config import SHARED_VARIABLES

# SECTION 1 : VARIABLES QUI SERONT A PARTAGER (EXEMPLES)

stepper_value = True

current_location = 15

target_location = 190

# Variables réellement échangées via la SHM (voir shm_config.py) :
#   etat_stepper  : en_mouvement, t_debut_mouvement, t_fin_mouvement, duree_commande_ms (écrit ici)
#   mesure_fibre  : dernière mesure du filtrage (lu ici)


# SECTION 2 : Fonctions d'accès (SHM si la variable y est déclarée, sinon locale)

def get(nom_variable):
    """Retourne la valeur d'une variable (lue dans la SHM si elle y est déclarée)."""

    if nom_variable in SHARED_VARIABLES:
        return _read(nom_variable)

    if nom_variable not in globals():
        raise NameError(f"Variable inconnue : {nom_variable}")

    return globals()[nom_variable]


def set(nom_variable, new_value):
    """Modifie la valeur d'une variable (écrite dans la SHM si elle y est déclarée)."""

    if nom_variable in SHARED_VARIABLES:
        _write(nom_variable, new_value)
        return

    if nom_variable not in globals():
        raise NameError(f"Variable inconnue : {nom_variable}")

    globals()[nom_variable] = new_value


# SECTION 3 : Horodatage des mouvements

@contextmanager
def mouvement():
    """
    À mettre autour de chaque déplacement bloquant des platines, pour publier etat_stepper :

        with shm.mouvement():
            platine_x.move_relative(0.01, Units.LENGTH_MILLIMETRES)

    t_fin_mouvement est écrit même si le déplacement plante. Les temps sont en time.time(),
    la même horloge que t_capture des images.
    """

    t_debut = time.time()
    set("etat_stepper", {
        "en_mouvement": True,
        "t_debut_mouvement": t_debut,
        "t_fin_mouvement": None,
        "duree_commande_ms": None,
    })
    try:
        yield
    finally:
        t_fin = time.time()
        set("etat_stepper", {
            "en_mouvement": False,
            "t_debut_mouvement": t_debut,
            "t_fin_mouvement": t_fin,
            "duree_commande_ms": (t_fin - t_debut) * 1000,
        })


def mesure_utilisable(mesure, stabilisation_s):
    """
    True si l'image de cette mesure a été prise après la fin du dernier mouvement
    plus le temps de stabilisation (donc ni floue, ni prise en cours de déplacement).
    """

    if mesure is None:
        return False

    etat = get("etat_stepper")
    if etat["en_mouvement"]:
        return False
    if etat["t_fin_mouvement"] is None:
        return True

    return mesure["t_capture"] > etat["t_fin_mouvement"] + stabilisation_s
