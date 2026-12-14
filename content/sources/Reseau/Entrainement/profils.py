"""Extraction de profils verticaux pour des acquisitions du même montage."""
import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter1d

W, H = 960, 600
DEBUT, FIN = 220, 370

def profil(image):
    """Image grise 960 × 600 -> profil vertical de 150 valeurs."""
    if image.shape != (H, W):
        raise ValueError(f'Format interne attendu : {(H,W)}, reçu : {image.shape}')
    colonnes = [image[:, x-34:x+34].mean(axis=1) for x in range(110, 861, 75)]
    p = gaussian_filter1d(np.median(colonnes, axis=0), 2.5)
    return p[DEBUT:FIN].astype(np.float32)

def profil_image(image):
    """Trame brute Mono8 (1200, 1920) -> même profil que le PNG."""
    if image.shape != (1200, 1920) or image.dtype != np.uint8:
        raise ValueError(f'Mono8 attendu : 1920 × 1200 px, reçu {image.shape}, {image.dtype}.')
    petite = Image.fromarray(image).resize((W, H), Image.Resampling.BICUBIC)
    return profil(np.asarray(petite))


def profil_png(fichier):
    with Image.open(fichier) as image:
        return profil_image(np.asarray(image.convert('L')))


def normaliser(p):
    p = np.asarray(p, dtype=np.float32)
    return (p-p.mean(axis=-1,keepdims=True))/np.maximum(p.std(axis=-1,keepdims=True),.5)
