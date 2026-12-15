"""
filtrage_to_shm_header.py

Interface de communication entre le filtrage et les autres programmes.

Variables lues    : frame_id, camera_frame (publiées par la caméra)
                    etat_stepper, current_position (stepper)
Variables écrites : decalage (fibre -> centre de l'image, en mm), t_decalage, mesure_fibre,
                    et celles de la caméra (voir camera_connection.py)

Les variables déclarées dans shm_config.SHARED_VARIABLES passent par la mémoire partagée.
Les autres (ci-dessous) restent locales à ce programme.
"""


# SECTION 0 : SHM Interface Import

from shm.shm_manager import _read, _write
from shm.shm_config import SHARED_VARIABLES


# Image caméra
frame = None
frame_id = 0

# État du moteur pas à pas
etat_stepper = {}

# Commande d'arrêt
arret_demande = False

# Position actuelle
current_position = 0.0

# Résultat du filtrage
mesure_fibre = {}



# SECTION 1 : Fonctions d'accès à la SHM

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
