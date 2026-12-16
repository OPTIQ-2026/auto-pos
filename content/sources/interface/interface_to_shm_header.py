"""
interface_to_shm_header.py

Interface de communication entre l'interface et les autres programmes.

Variables lues    : decalage, t_decalage (filtrage), platine_active, traitement_profil_active, predict_active, prediction_fibre (réseau)
                    connecte, current_position, etat_stepper, etat_asservissement (stepper)
Variables écrites : commande_stepper, platine_active, traitement_profil_active, predict_active, CIBLE_Y, POS_y (mm),
                    camera_frame, frame_id, image_width, image_height, is_image_ready

Toutes doivent être déclarées dans shm_config.SHARED_VARIABLES.
"""


# SECTION 0 : SHM Interface Import

from shm.shm_manager import _read, _write


# SECTION 1 : Fonctions d'accès à la SHM

def get(nom_variable):
    """Retourne la valeur d'une variable de la SHM."""

    return _read(nom_variable)


def set(nom_variable, new_value):
    """Modifie la valeur d'une variable de la SHM."""

    _write(nom_variable, new_value)
