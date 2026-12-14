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

#images : 3 cases pour stocker les images, avec un numéro d'image et un timestamp pour chaque case.
# Chaque nouvelle image remplace la plus ancienne 
N_FRAMES = 3
frame_0 = np.zeros((image_height, image_width), dtype=np.uint8)
frame_1 = np.zeros((image_height, image_width), dtype=np.uint8)
frame_2 = np.zeros((image_height, image_width), dtype=np.uint8)
frame_ids = [0, 0, 0]           # numéro de l'image rangée dans chaque case
frame_times = [0.0, 0.0, 0.0]   # instant d'acquisition de chaque case (time.time(), en s)
frame_id = 0                    # numéro de la dernière image COMPLÈTE (0 = aucune image)
latest_slot = 0                 # case (0, 1 ou 2) qui contient la dernière image

#enregistrement des images
def write_frame(image):
    """Range une nouvelle image à la place de la plus ancienne."""
 
    new_id = get("frame_id") + 1
    slot = new_id % N_FRAMES
 
    set(f"frame_{slot}", image)
    ids, times = get("frame_ids"), get("frame_times")
    ids[slot], times[slot] = new_id, time.time()
    set("frame_ids", ids)
    set("frame_times", times)
    set("latest_slot", slot)
    set("is_image_ready", True)
 
 
def read_latest_frame():
    """Renvoie (numéro, image) de la dernière image complète."""
 
    slot = get("latest_slot")
    return get("frame_ids")[slot], get(f"frame_{slot}")
 
 
def read_last_frames():
    """Renvoie les 3 dernières images, de la plus ancienne à la plus récente : liste de (numéro, instant, image)."""
 
    ids, times = get("frame_ids"), get("frame_times")
    ordre = sorted(range(N_FRAMES), key=lambda k: ids[k])
    return [(ids[k], times[k], get(f"frame_{k}")) for k in ordre if ids[k] > 0]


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