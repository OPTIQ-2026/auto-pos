"""
camera_to_shm_header.py

Interface de communication entre les programmes.

Les variables ci-dessous sont des EXEMPLES.
Chacun doit y déclarer ses propres variables globales destinées à être échangées avec les autres programmes.

Plus tard on se chargera de ne modifier que les fonctions en bas du fichier pour communiquer avec le shm.
"""


# SECTION 0 : SHM Interface Import

from shm.shm_manager import _read, _write
import numpy as np
import time


# SECTION 1 : VARIABLES QUI SERONT A PARTAGER (EXEMPLES)

#Camera
camera_connecter=False
camera_running=False
camera_error="" #dernière erreur 

#format de l'image
image_width=1920
image_height=1200
um_per_pixel=0.586

#reglages de la caméra
exposure_ms=5.0
gain=1.0
frame_rate=10.0
black_level=0.0
contrast=1.0

# SECTION 2 : Fonctions à accès (pour l'instant en local et plus tard au shm)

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
