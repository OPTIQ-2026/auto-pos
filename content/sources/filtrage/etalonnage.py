"""
Étalonnage de l'échelle (UM_PAR_PIXEL) avec une mire micrométrique.

Prendre une image de la mire avec le même objectif et la même mise au point que pour la fibre.
On clique sur deux graduations éloignées, on donne leur distance réelle en µm,
et on obtient les µm par pixel.

Lancer `python etalonnage.py` puis recopier la ligne UM_PAR_PIXEL affichée dans filtrage.py.
À refaire si on change d'objectif, de zoom ou de position de la caméra.
"""

import os

import cv2
import matplotlib.pyplot as plt
import numpy as np

from filtrage import DOSSIER, TAILLE_PIXEL_CAPTEUR_UM, ouvrir_source


# PARAMÈTRES

IMAGE_MIRE = "mire.png"   # image de la mire, à côté du script ; None pour la prendre avec la caméra


# FONCTIONS

def prendre_image_camera(chemin):
    """
    Prend une image avec la caméra IDS et l'enregistre.

    Args:
        chemin (str): Fichier image à écrire.

    Returns:
        numpy.ndarray: Image en niveaux de gris.
    """
    camera = ouvrir_source(None)
    try:
        camera.start()
        img = camera.get_image()
    finally:
        camera.close()
    cv2.imwrite(chemin, img)
    print("Image de la mire enregistrée dans", chemin)
    return img


def cliquer_deux_points(img):
    """
    Affiche l'image et attend deux clics sur deux graduations.

    Args:
        img (numpy.ndarray): Image de la mire.

    Returns:
        numpy.ndarray: Les deux points (x, y) en pixels.
    """
    plt.figure(figsize=(10, 7))
    plt.imshow(img, cmap="gray")
    plt.title("Cliquer sur deux graduations éloignées")
    points = np.array(plt.ginput(2, timeout=0))
    plt.close()
    if len(points) < 2:
        raise RuntimeError("Il faut cliquer sur deux points.")
    return points


def main():
    """
    Ouvre l'image de la mire (ou la prend avec la caméra si IMAGE_MIRE = None),
    demande les deux clics et la distance réelle, puis affiche UM_PAR_PIXEL.

    Raises:
        FileNotFoundError: Si l'image de la mire n'existe pas.
    """
    if IMAGE_MIRE is None:
        img = prendre_image_camera(os.path.join(DOSSIER, "mire.png"))
    else:
        chemin = IMAGE_MIRE if os.path.isabs(IMAGE_MIRE) else os.path.join(DOSSIER, IMAGE_MIRE)
        img = cv2.imread(chemin, cv2.IMREAD_GRAYSCALE)
        if img is None:
            raise FileNotFoundError(f"Image de la mire introuvable : {chemin}")

    (x1, y1), (x2, y2) = cliquer_deux_points(img)
    distance_px = np.hypot(x2 - x1, y2 - y1)
    print(f"Distance entre les deux clics : {distance_px:.1f} px")
    distance_um = float(input("Distance réelle entre ces deux graduations (µm) : ").replace(",", "."))

    um_par_pixel = distance_um / distance_px
    print(f"\nÉchelle : {um_par_pixel:.5f} µm par pixel "
          f"(grossissement équivalent x{TAILLE_PIXEL_CAPTEUR_UM / um_par_pixel:.2f})")
    print(f"Incertitude due au clic (±1 px) : environ {100 / distance_px:.2f} %")
    print("\nÀ recopier dans filtrage.py :")
    print(f"UM_PAR_PIXEL = {um_par_pixel:.5f}   # étalonné avec etalonnage.py")


if __name__ == "__main__":
    main()
