"""Extraction de profils verticaux pour des acquisitions du même montage."""

# La fonction profil est commune aux vidéos d’entraînement, aux captures PNG
# et aux images reçues en direct. Elle résume la luminosité de haut en bas.

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter1d

# NumPy range les pixels par ligne puis par colonne, d’où la forme (H, W).
# Dans cette image réduite, une ligne correspond à deux lignes de la caméra.
W, H = 960, 600
DEBUT, FIN = 220, 370

def profil(image):
    """Image grise 960 × 600 -> profil vertical de 150 valeurs."""
    if image.shape != (H, W):
        raise ValueError(f'Format interne attendu : {(H,W)}, reçu : {image.shape}')

    # On découpe 11 bandes verticales de 68 pixels de large. Pour chaque bande,
    # on calcule une luminosité moyenne par ligne, soit 600 valeurs de haut en bas.
    colonnes = [image[:, x-34:x+34].mean(axis=1) for x in range(110, 861, 75)]

    # À chaque hauteur, la médiane des 11 bandes limite l’effet d’une tache
    # locale. On lisse ensuite le profil vertical pour atténuer le bruit.
    p = gaussian_filter1d(np.median(colonnes, axis=0), 2.5)

    # La borne de fin est exclue. Les lignes 220 à 369 donnent les 150 entrées
    # du réseau. Cette fenêtre reste fixe même si la fibre se déplace.
    return p[DEBUT:FIN].astype(np.float32)

def profil_image(image):
    """Trame brute Mono8 (1200, 1920) -> même profil que le PNG."""
    # Mono8 signifie que chaque pixel contient un seul niveau de gris, de 0 à 255.
    if image.shape != (1200, 1920) or image.dtype != np.uint8:
        raise ValueError(f'Mono8 attendu : 1920 × 1200 px, reçu {image.shape}, {image.dtype}.')
    # On réduit les deux dimensions de moitié avant de calculer le profil.
    petite = Image.fromarray(image).resize((W, H), Image.Resampling.BICUBIC)
    return profil(np.asarray(petite))


def profil_png(fichier):
    # Le mode L de Pillow convertit le PNG en niveaux de gris sur 8 bits.
    # Le contrôle des dimensions reste celui de profil_image.
    with Image.open(fichier) as image:
        return profil_image(np.asarray(image.convert('L')))


def normaliser(p):
    # On centre chaque profil sur sa propre moyenne, puis on le divise par
    # son écart-type. Le minimum de 0,5 évite une division par zéro et limite
    # l’amplification du bruit quand la luminosité varie peu.
    # Avec axis=-1, le calcul reste indépendant pour chaque image d’un lot.
    p = np.asarray(p, dtype=np.float32)
    return (p-p.mean(axis=-1,keepdims=True))/np.maximum(p.std(axis=-1,keepdims=True),.5)
