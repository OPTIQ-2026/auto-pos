"""
filtrage_to_shm_header.py

Interface de communication entre le filtrage et les autres programmes.

Variables lues    : frame_id, camera_frame (publiées par la caméra)
Variables écrites : mesure_fibre, fibre_detectee (la fibre est-elle dans l'image ?)

Toutes doivent être déclarées dans shm_config.SHARED_VARIABLES.
"""


# SECTION 0 : SHM Interface Import

from shm.shm_manager import _read, _write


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
    """Retourne la valeur d'une variable globale."""

    if nom_variable not in globals():
        raise NameError(f"Variable inconnue : {nom_variable}")

    return globals()[nom_variable]
    # return _read(nom_variable)


def set(nom_variable, new_value):
    """Modifie la valeur d'une variable globale."""

    if nom_variable not in globals():
        raise NameError(f"Variable inconnue : {nom_variable}")

    globals()[nom_variable] = new_value
    # _write(nom_variable, new_value)
