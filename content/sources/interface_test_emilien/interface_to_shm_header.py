"""
interface_to_shm_header.py

Interface de communication entre les programmes.

Les variables ci-dessous sont des EXEMPLES.
Chacun doit y déclarer ses propres variables globales destinées à être échangées avec les autres programmes.

Plus tard on se chargera de ne modifier que les fonctions en bas du fichier pour communiquer avec le shm.
"""


# SECTION 0 : SHM Interface Import

from shm.shm_manager import _read, _write
import numpy as np


# SECTION 1 : VARIABLES QUI SERONT A PARTAGER

# Autorisations de fonctionnement
platine_active = False
traitement_profil_active = False
predict_active = False

# Consigne et position de la platine (en mm dans le SHM)
CIBLE_Y = 0.0
POS_y = 0.0

# Image transmise au traitement neuronal
is_image_ready = False
current_image = None
image_width = 0
image_height = 0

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