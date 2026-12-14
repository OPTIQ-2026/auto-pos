"""
interface_to_shm_header.py

Interface de communication entre l'interface graphique et les autres programmes.

Variables lues    : frame_id, camera_frame (caméra), mesure_fibre (filtrage),
                    etat_stepper, current_position, etat_asservissement (stepper), arret_demande (main.py)
Variables écrites : commande_stepper (commandes envoyées au stepper)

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
