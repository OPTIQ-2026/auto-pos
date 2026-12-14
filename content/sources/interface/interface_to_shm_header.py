"""
interface_to_shm_header.py

<<<<<<< HEAD
Interface de communication entre les programmes.

Les variables ci-dessous sont des EXEMPLES.
Chacun doit y déclarer ses propres variables globales destinées à être échangées avec les autres programmes.

Plus tard on se chargera de ne modifier que les fonctions en bas du fichier pour communiquer avec le shm.
=======
Interface de communication entre l'interface graphique et les autres programmes.

Variables lues    : frame_id, camera_frame (caméra), mesure_fibre (filtrage),
                    etat_stepper, current_position, etat_asservissement (stepper), arret_demande (main.py)
Variables écrites : commande_stepper (commandes envoyées au stepper)

Toutes doivent être déclarées dans shm_config.SHARED_VARIABLES.
>>>>>>> b9147b7b01feed0579f17a6a426f8f501db12149
"""


# SECTION 0 : SHM Interface Import

from shm.shm_manager import _read, _write

<<<<<<< HEAD
# SECTION 1 : VARIABLES QUI SERONT A PARTAGER (EXEMPLES)

# EXEMPLE : Etat du premier input
input_1_state = False

# EXEMPLE : vitesse de déplacement
slider_value = 1920


# SECTION 2 : Fonctions à accès (pour l'instant en local et plus tard au shm)

def get(nom_variable):
    """Retourne la valeur d'une variable globale."""

    if nom_variable not in globals():
        raise NameError(f"Variable inconnue : {nom_variable}")

    return globals()[nom_variable]


def set(nom_variable, new_value):
    """Modifie la valeur d'une variable globale."""

    if nom_variable not in globals():
        raise NameError(f"Variable inconnue : {nom_variable}")

    globals()[nom_variable] = new_value
=======

# SECTION 1 : Fonctions d'accès à la SHM

def get(nom_variable):
    """Retourne la valeur d'une variable de la SHM."""

    return _read(nom_variable)


def set(nom_variable, new_value):
    """Modifie la valeur d'une variable de la SHM."""

    _write(nom_variable, new_value)
>>>>>>> b9147b7b01feed0579f17a6a426f8f501db12149
