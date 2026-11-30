"""
camera_to_shm_header.py

Interface de communication entre les programmes.

Les variables déclarées dans shm_config.SHARED_VARIABLES passent par la mémoire partagée.
Les autres (les EXEMPLES ci-dessous) restent locales à ce processus.
"""


# SECTION 0 : SHM Interface Import

from shm.shm_manager import _read, _write
from shm.shm_config import SHARED_VARIABLES


# SECTION 1 : VARIABLES QUI SERONT A PARTAGER (EXEMPLES)

# EXEMPLE : Température mesurée par la caméra (°C)
temperature = 20.0

# EXEMPLE : Largeur de l'image (pixels)
image_width = 1920

# EXEMPLE : Hauteur de l'image (pixels)
image_height = 1080

# EXEMPLE : Etat d'acquisition de la caméra
camera_running = False

# Variables réellement échangées via la SHM (voir shm_config.py) :
#   camera_state  : True pendant l'acquisition
#   frame_id      : numéro de la dernière image publiée
#   camera_frame  : (frame_id, t, image)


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
