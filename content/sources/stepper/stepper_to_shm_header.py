"""
stepper_to_shm_header.py

Interface de communication entre les programmes.

Plus tard on se chargera de ne modifier que les fonctions en bas du fichier pour communiquer avec le shm.
"""

# SECTION 0 : SHM Interface Import

# Mis en commentaire pour tester en local sans le dossier shm.
# À réactiver quand on passera au shm.
# from shm.shm_manager import _read, _write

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
offset_x = 1.0       # décalage ajouté à la cible en X (mm)
offset_y = 2.0       # décalage ajouté à la cible en Y (mm)
vitesse = 1.0        # vitesse de déplacement (mm/s)
pas = 0.1            # pas du déplacement relatif (mm)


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
