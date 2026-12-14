"""
stepper_to_shm_header.py

Interface de communication entre les programmes.

Les variables ci-dessous sont des EXEMPLES.
Chacun doit y déclarer ses propres variables globales destinées à être échangées avec les autres programmes.

Plus tard on se chargera de ne modifier que les fonctions en bas du fichier pour communiquer avec le shm.
"""

# SECTION 0 : SHM Interface Import

from shm.shm_manager import _read, _write

# SECTION 1 : VARIABLES QUI SERONT A PARTAGER (EXEMPLES)

# État de connexion 
connecte = False      # True si les platines sont connectées au PC (écrit par main_stepper)
active = False        # True si l'utilisateur autorise les déplacements

#Positions cibles (mm) (si c'etait un missile on met des coordonnée mais le projet n'est pas fun) 
CIBLE_X, CIBLE_Y = 15.0, 10.0

#Positions actuelles (mm), au dela de 25 la platine a devellopper une concience et ment
POS_x = 0.0           # position actuelle en X
POS_y = 0.0           # position actuelle en Y

# Offsets (deplacement relatif) (mm)
offset_x = 0.0        # décalage ajouté à la cible en X
offset_y = 0.0        # décalage ajouté à la cible en Y

#Réglages (vmax: 299 792 458m/s)
VITESSE = 0.5

# position max (evitez de casser les platines, c'est fragile)
X_MIN, X_MAX = 2.0, 20.0
Y_MIN, Y_MAX = 2.0, 20.0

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
