"""
stepper_to_shm_header.py

Interface de communication entre les programmes.

Les variables déclarées dans shm_config.SHARED_VARIABLES passent par la mémoire partagée.
Les autres restent locales. Sans le dossier shm (test en local), toutes restent locales.
"""

# SECTION 0 : SHM Interface Import

import time
from contextlib import contextmanager

try:
    from shm.shm_manager import _read, _write
    from shm.shm_config import SHARED_VARIABLES
except ImportError:   # test en local sans le dossier shm
    SHARED_VARIABLES = {}

# SECTION 1 : VARIABLES QUI SERONT A PARTAGER

# --- État ---
connecte = False     # True si les platines sont connectées (écrit par le programme)
active = False       # True si l'utilisateur autorise les déplacements
homing = False       # True pour faire un homing au lancement (la platine part à 0)

# --- Positions (mm) ---
cible_x = 15.0       # position cible en X
cible_y = 10.0       # position cible en Y
pos_x = 0.0          # position actuelle en X (écrite par le programme)
pos_y = 0.0          # position actuelle en Y (écrite par le programme)

# --- Réglages ---
offset_x = 0.0       # décalage ajouté à la cible en X (mm)
offset_y = 0.0       # décalage ajouté à la cible en Y (mm)
vitesse = 0.5        # vitesse de déplacement (mm/s)
pas = 0.1            # pas du déplacement relatif (mm)


# SECTION 2 : Fonctions d'accès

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

    t_fin_mouvement est écrit même si le déplacement plante (time.time(), comme t_decalage).
    """

    t_debut = time.time()
    etat = {"en_mouvement": True, "t_debut_mouvement": t_debut, "t_fin_mouvement": None, "duree_commande_ms": None}
    set("etat_stepper", etat)
    try:
        yield
    finally:
        t_fin = time.time()
        set("etat_stepper", {**etat, "en_mouvement": False, "t_fin_mouvement": t_fin,
                             "duree_commande_ms": (t_fin - t_debut) * 1000})
