"""
Mesure du diamètre d'une fibre optique avec la caméra IDS ou une vidéo .avi.

Aspect des bords (ASPECT_BORDS) :
    "marches" (caméra du banc) : fond clair, chaque bord est une marche nette (clair -> sombre
              en haut, sombre -> clair en bas). On cherche les bords sur la dérivée du profil.
    "lignes"  (vidéo test) : le bord haut est une ligne claire, le bord bas une ligne sombre.
Dans les deux cas le cœur donne deux lignes sombres plus faibles au milieu (cherchées sur le DoG).

Pour chaque image :

1. filtre DoG pour enlever le fond (et dérivée verticale pour les bords en "marches")
2. profil d'intensité I(y), corrigé de l'inclinaison de la fibre
3. position des deux bords et des deux lignes du cœur
4. diamètre, taille du cœur et décentrage

Lancer `python filtrage.py`, q pour arrêter. Les mesures sont enregistrées dans positions.csv.
"""

import os
import time
from dataclasses import dataclass, field

import cv2
import matplotlib.pyplot as plt
import numpy as np


# PARAMÈTRES

DOSSIER = os.path.dirname(os.path.abspath(__file__))  # les fichiers sont lus/écrits à côté du script

# source des images
VIDEO = None                 # None = caméra IDS ; "test-video-1.avi" pour tester sur une vidéo
EXPOSITION_MS = 17.0         # utilisé seulement avec la caméra (01/12 : fond ~175, max ~210, sans saturation)
GAIN = 1.0

# échelle
TAILLE_PIXEL_CAPTEUR_UM = 5.86   # pixel de la caméra IDS U3-3260CP-C-HQ Rev.2.2 (capteur Sony IMX249)
GROSSISSEMENT = 19.31            # objectif x20, étalonné le 01/12 sur la gaine (125 um = 411,9 px, médiane de 200 images)
                                 # 36 pour retrouver 125 um sur la vidéo test
UM_PAR_PIXEL = TAILLE_PIXEL_CAPTEUR_UM / GROSSISSEMENT
# à remplacer par la valeur mesurée sur une mire avec etalonnage.py (ligne à recopier affichée)

# filtre DoG
SIGMA1 = 2    # petit flou, garde les bords
SIGMA2 = 10   # gros flou, sert à enlever le fond

# aspect des bords sur l'image (voir en haut du fichier)
ASPECT_BORDS = "marches"     # "marches" pour la caméra du banc, "lignes" pour la vidéo test

# inclinaison de la fibre
NB_BANDES = 16       # nombre de bandes verticales
MEMOIRE_PENTE = 15   # on prend la médiane de la pente sur les 15 dernières images

# recherche des bords
MARGE_BORD = 3 * SIGMA2     # on ne cherche pas trop près du bord de l'image (artefacts du flou)
FENETRE_SUIVI_HAUT = 50     # le bord haut est cherché à +/- 50 px de l'image d'avant
FENETRE_SUIVI_BAS = 10      # pareil pour le bord bas, à +/- 10 px
DIAMETRE_ATTENDU_UM = 125   # gaine d'une fibre standard
TOLERANCE_UM = 15           # le bord bas est cherché entre 110 et 140 um sous le bord haut
SEUIL_HAUT = 3.0            # en dessous, la ligne claire est trop faible pour être mesurée
SEUIL_BAS = 1.5             # pareil pour la ligne sombre
ECHECS_AVANT_RECHERCHE = 3  # bord haut perdu sur 3 images de suite : on le recherche dans toute l'image

# recherche des deux lignes du cœur (deux creux sombres de part et d'autre du centre de la fibre)
COEUR_ZONE_UM = (2, 20)     # chaque ligne est cherchée entre 2 et 20 um du centre de la fibre
FENETRE_SUIVI_COEUR = 10    # puis à +/- 10 px de sa position sur l'image d'avant
SEUIL_COEUR = 0.8           # en dessous, la ligne du cœur est trop faible pour être mesurée


# SOURCE DES IMAGES

class LecteurVideo:
    """
    Lit une vidéo image par image, avec les mêmes méthodes que CameraPeak (pour tester sans la caméra).

    Attributes:
        chemin (str): Chemin de la vidéo.
        cap (cv2.VideoCapture): Lecteur OpenCV.
        fps (float): Images par seconde (30 si inconnu).
        attente_ms (int): Pause entre deux images (ms).
    """

    def __init__(self, chemin):
        """
        Ouvre la vidéo.

        Args:
            chemin (str): Chemin de la vidéo.

        Raises:
            FileNotFoundError: Si la vidéo ne s'ouvre pas.
        """
        self.chemin = chemin
        self.cap = cv2.VideoCapture(chemin)
        if not self.cap.isOpened():
            raise FileNotFoundError(f"Impossible d'ouvrir la vidéo : {chemin}")
        self.fps = self.cap.get(cv2.CAP_PROP_FPS)
        if self.fps <= 0:
            self.fps = 30.0
        self.attente_ms = int(1000 / self.fps)
        self.nb_lues = 0   # images lues depuis l'ouverture (continue même quand on revient au début)
        nb_images = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        print(f"Vidéo ouverte : {nb_images} images à {self.fps:.1f} images/s")

    def start(self):
        """Ne fait rien, juste pour avoir la même méthode que la caméra."""

    def revenir_au_debut(self):
        """Revient à la première image (on rouvre le fichier car set(POS_FRAMES, 0) sautait une image)."""
        self.cap.release()
        self.cap = cv2.VideoCapture(self.chemin)

    def get_image(self):
        """
        Lit l'image suivante.

        Returns:
            numpy.ndarray or None: Image en niveaux de gris, None à la fin de la vidéo.
        """
        ok, frame = self.cap.read()
        if not ok:
            return None
        if frame.ndim == 3:
            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        self.nb_lues += 1
        return frame

    def get_image_horodatee(self):
        """
        Comme CameraPeak.get_image_horodatee : (image, infos), avec un temps tiré de la cadence de la vidéo.

        Returns:
            tuple: (image ou None à la fin, {"t_camera": s, "frame_id_camera": numéro d'image lue}).
        """
        frame = self.get_image()
        n = self.nb_lues - 1
        return frame, {"t_camera": n / self.fps, "frame_id_camera": n}

    def close(self):
        """Ferme la vidéo."""
        self.cap.release()


def ouvrir_source(video=VIDEO):
    """
    Ouvre la vidéo si elle est donnée, sinon la caméra IDS.

    Args:
        video (str or None): Chemin de la vidéo, ou None pour la caméra.

    Returns:
        LecteurVideo or CameraPeak: Source avec start(), get_image() et close().
    """
    if video is not None:
        chemin = video if os.path.isabs(video) else os.path.join(DOSSIER, video)
        return LecteurVideo(chemin)

    from camera_connection import CameraPeak   # import ici pour ne pas avoir besoin d'IDS peak avec une vidéo
    camera = CameraPeak()
    camera.set_exposure(EXPOSITION_MS)
    camera.set_gain(GAIN)
    return camera


# TRAITEMENT D'UNE IMAGE

def filtrer_dog(img):
    """
    Différence de gaussiennes : petit flou (SIGMA1) moins gros flou (SIGMA2).
    Enlève le fond et le bruit, garde les lignes fines.

    Args:
        img (numpy.ndarray): Image en float32.

    Returns:
        numpy.ndarray: Image filtrée, valeurs autour de 0.
    """
    return cv2.GaussianBlur(img, (0, 0), SIGMA1) - cv2.GaussianBlur(img, (0, 0), SIGMA2)


def profils_par_bande(dog):
    """
    Coupe l'image en NB_BANDES bandes verticales et fait le profil I(y) de chaque bande.

    Args:
        dog (numpy.ndarray): Image filtrée.

    Returns:
        tuple: (B, xc) avec B les profils (un par bande) et xc le milieu de chaque bande,
            compté depuis le centre de l'image (px).
    """
    W = dog.shape[1]
    limites = np.linspace(0, W, NB_BANDES + 1).astype(int)
    B = np.array([dog[:, limites[i]:limites[i + 1]].mean(axis=1) for i in range(NB_BANDES)])
    xc = (limites[:-1] + limites[1:]) / 2 - W / 2
    return B, xc


def est_extremum(P, k):
    """
    Vrai si k est un vrai sommet ou un vrai creux du profil, et pas seulement la plus grande
    (ou plus petite) valeur d'une fenêtre de recherche, prise sur une pente au bord de la fenêtre.

    Args:
        P (numpy.ndarray): Profil.
        k (int): Indice à tester.

    Returns:
        bool: True si P[k] dépasse ses deux voisins du même côté (égalité permise avec un seul).
    """
    a, b, c = P[k - 1], P[k], P[k + 1]
    return bool((b >= a and b >= c or b <= a and b <= c) and not a == b == c)


def affiner(P, k):
    """
    Position d'un maximum ou d'un minimum au dixième de pixel :
    sommet de la parabole qui passe par k et ses deux voisins.
    Si k n'est pas un extremum, le sommet de la parabole peut être très loin : on garde k.

    Args:
        P (numpy.ndarray): Profil.
        k (int): Indice de l'extremum au pixel près.

    Returns:
        float: Position précise (px).
    """
    if not est_extremum(P, k):
        return float(k)
    a, b, c = P[k - 1], P[k], P[k + 1]
    return k + 0.5 * (a - c) / (a - 2 * b + c)   # toujours à moins d'un demi-pixel de k


def mesurer_pente(B, xc, y_haut, rayon=15):
    """
    Pente de la fibre : position de la ligne claire dans chaque bande, puis régression linéaire.

    Args:
        B (numpy.ndarray): Profils des bandes.
        xc (numpy.ndarray): Milieu des bandes (px).
        y_haut (float): Position approximative de la ligne claire (px).
        rayon (int): Demi-largeur de la recherche autour de y_haut (px).

    Returns:
        float: Pente dy/dx (positive si la fibre descend vers la droite).
    """
    k = int(round(y_haut))
    positions = []
    for J in B:
        m = k - rayon + int(np.argmax(J[k - rayon:k + rayon + 1]))
        positions.append(affiner(J, m))
    pente, _ = np.polyfit(xc, positions, 1)
    return pente


def profil_recale(B, xc, pente):
    """
    Remet la fibre à l'horizontale : décale chaque profil de pente * xc puis fait la moyenne.

    Args:
        B (numpy.ndarray): Profils des bandes.
        xc (numpy.ndarray): Milieu des bandes (px).
        pente (float): Pente de la fibre.

    Returns:
        numpy.ndarray: Profil I(y) corrigé.
    """
    y = np.arange(B.shape[1], dtype=float)
    return np.mean([np.interp(y + pente * x, y, J) for J, x in zip(B, xc)], axis=0)


def trouver_bord_haut(I, y_precedent=None):
    """
    Bord haut = ligne claire = maximum du profil.

    Args:
        I (numpy.ndarray): Profil filtré.
        y_precedent (float, optional): Position sur l'image d'avant (px). Si elle est donnée,
            on cherche seulement à +/- FENETRE_SUIVI_HAUT autour.

    Returns:
        tuple: (y, contraste) position du bord (px) et hauteur du pic,
            contraste 0 (non fiable) si le maximum est au bord de la zone, sans vrai pic.
    """
    debut, fin = MARGE_BORD, len(I) - MARGE_BORD
    if y_precedent is not None:   # on cherche près de la position de l'image d'avant
        debut = max(debut, int(y_precedent) - FENETRE_SUIVI_HAUT)
        fin = min(fin, int(y_precedent) + FENETRE_SUIVI_HAUT + 1)
    k = debut + int(np.argmax(I[debut:fin]))
    contraste = float(I[k]) if est_extremum(I, k) else 0.0
    return affiner(I, k), contraste


def chercher_creux(I, debut, fin, y_precedent=None, fenetre=FENETRE_SUIVI_BAS):
    """
    Minimum du profil (ligne sombre) entre debut et fin.
    Si on connaît la position sur l'image d'avant, on cherche seulement autour
    pour ne pas sauter sur un autre creux.

    Args:
        I (numpy.ndarray): Profil filtré.
        debut (int): Début de la zone (px).
        fin (int): Fin de la zone, exclue (px).
        y_precedent (float, optional): Position sur l'image d'avant (px).
        fenetre (int): Demi-largeur de la zone de suivi (px).

    Returns:
        tuple: (y, contraste) position du creux (px) et sa profondeur,
            (nan, 0) si la zone sort de l'image,
            contraste 0 (non fiable) si le minimum est au bord de la zone, sans vrai creux.
    """
    debut = max(debut, MARGE_BORD)
    fin = min(fin, len(I) - MARGE_BORD)
    if y_precedent is not None:
        debut_suivi = max(debut, int(y_precedent) - fenetre)
        fin_suivi = min(fin, int(y_precedent) + fenetre + 1)
        if fin_suivi - debut_suivi >= 3:
            debut, fin = debut_suivi, fin_suivi
    if fin - debut < 3:
        return np.nan, 0.0
    k = debut + int(np.argmin(I[debut:fin]))
    contraste = -float(I[k]) if est_extremum(I, k) else 0.0
    return affiner(I, k), contraste


def trouver_bord_bas(I, y_haut, y_precedent=None):
    """
    Bord bas = ligne sombre = minimum du profil,
    cherché à DIAMETRE_ATTENDU_UM +/- TOLERANCE_UM sous le bord haut.

    Args:
        I (numpy.ndarray): Profil filtré.
        y_haut (float): Position du bord haut (px).
        y_precedent (float, optional): Position sur l'image d'avant (px), None si perdue.

    Returns:
        tuple: (y, contraste) position du bord (px) et profondeur du creux,
            (nan, 0) si la zone sort de l'image.
    """
    debut = int(y_haut + (DIAMETRE_ATTENDU_UM - TOLERANCE_UM) / UM_PAR_PIXEL)
    fin = int(y_haut + (DIAMETRE_ATTENDU_UM + TOLERANCE_UM) / UM_PAR_PIXEL) + 1
    return chercher_creux(I, debut, fin, y_precedent, FENETRE_SUIVI_BAS)


def trouver_coeur(I, y_haut, y_precedents=(None, None)):
    """
    Les deux lignes du cœur : un creux de chaque côté du centre de la fibre,
    entre COEUR_ZONE_UM[0] et COEUR_ZONE_UM[1] µm du centre.

    Args:
        I (numpy.ndarray): Profil filtré.
        y_haut (float): Position du bord haut (px).
        y_precedents (tuple, optional): Positions des deux lignes sur l'image d'avant (px).

    Returns:
        list: [(y1, c1), (y2, c2)] ligne du haut puis ligne du bas, position (px) et contraste.
    """
    centre = y_haut + DIAMETRE_ATTENDU_UM / 2 / UM_PAR_PIXEL
    pres = COEUR_ZONE_UM[0] / UM_PAR_PIXEL
    loin = COEUR_ZONE_UM[1] / UM_PAR_PIXEL
    ligne1 = chercher_creux(I, int(centre - loin), int(centre - pres) + 1,
                            y_precedents[0], FENETRE_SUIVI_COEUR)
    ligne2 = chercher_creux(I, int(centre + pres), int(centre + loin) + 1,
                            y_precedents[1], FENETRE_SUIVI_COEUR)
    return [ligne1, ligne2]


@dataclass
class Suivi:
    """
    Ce qu'on garde d'une image à l'autre pour suivre la fibre.

    Attributes:
        y_haut (float or None): Dernière position fiable du bord haut (px).
        y_bas (float or None): Bord bas sur l'image d'avant (px), None si perdu.
        y_coeur (tuple): Lignes du cœur sur l'image d'avant (px), (None, None) si perdues.
        pentes (list): Dernières pentes mesurées.
        echecs_haut (int): Nombre d'images de suite où le bord haut n'a pas été trouvé.
    """
    y_haut: float = None
    y_bas: float = None
    y_coeur: tuple = (None, None)
    pentes: list = field(default_factory=list)
    echecs_haut: int = 0


def estimer_pente(B, xc, suivi):
    """
    Pente à utiliser pour l'image : médiane des MEMOIRE_PENTE dernières pentes,
    pour que la correction ne saute pas d'une image à l'autre.

    Args:
        B (numpy.ndarray): Profils des bandes.
        xc (numpy.ndarray): Milieu des bandes (px).
        suivi (Suivi): État du suivi, la nouvelle pente y est ajoutée.

    Returns:
        float: Pente médiane, 0 si aucune pente mesurée.
    """
    y_approx, contraste = trouver_bord_haut(B.mean(axis=0), suivi.y_haut)
    if contraste >= SEUIL_HAUT:
        suivi.pentes.append(mesurer_pente(B, xc, y_approx))
        suivi.pentes = suivi.pentes[-MEMOIRE_PENTE:]
    return float(np.median(suivi.pentes)) if suivi.pentes else 0.0


@dataclass
class Mesure:
    """
    Résultat sur une image. Une valeur n'est valable que si le ..._ok qui va avec est vrai.

    Attributes:
        t (float): Temps (s).
        pente (float): Pente de la fibre.
        y_haut (float): Bord haut (px).
        c_haut (float): Contraste du bord haut.
        haut_ok (bool): Bord haut assez contrasté.
        y_bas (float): Bord bas (px).
        c_bas (float): Contraste du bord bas.
        bas_ok (bool): Les deux bords assez contrastés.
        y_coeur (tuple): Lignes du cœur, haut puis bas (px).
        c_coeur (float): Contraste de la plus faible ligne du cœur.
        coeur_ok (bool): Bord haut et lignes du cœur assez contrastés.
    """
    t: float
    pente: float
    y_haut: float
    c_haut: float
    haut_ok: bool
    y_bas: float
    c_bas: float
    bas_ok: bool
    y_coeur: tuple
    c_coeur: float
    coeur_ok: bool

    @property
    def cos_inclinaison(self):
        """cos de l'angle de la fibre, pour mesurer perpendiculairement à la fibre."""
        return float(np.cos(np.arctan(self.pente)))

    @property
    def diametre_px(self):
        """Diamètre de la fibre (px), nan si pas fiable."""
        if not self.bas_ok:
            return np.nan
        return (self.y_bas - self.y_haut) * self.cos_inclinaison

    @property
    def coeur_px(self):
        """Distance entre les deux lignes du cœur (px), nan si pas fiable."""
        if not self.coeur_ok:
            return np.nan
        return (self.y_coeur[1] - self.y_coeur[0]) * self.cos_inclinaison

    @property
    def decentrage_px(self):
        """Centre du cœur moins centre de la fibre (px), positif si le cœur est plus bas, nan si pas fiable."""
        if not (self.coeur_ok and self.bas_ok):
            return np.nan
        centre_coeur = (self.y_coeur[0] + self.y_coeur[1]) / 2
        centre_fibre = (self.y_haut + self.y_bas) / 2
        return (centre_coeur - centre_fibre) * self.cos_inclinaison


def mesurer_image(img, suivi, t):
    """
    Mesure complète sur une image : DoG, profil corrigé, bords et cœur. Met aussi le suivi à jour.

    Args:
        img (numpy.ndarray): Image en niveaux de gris.
        suivi (Suivi): État du suivi.
        t (float): Temps de l'image (s).

    Returns:
        tuple: (mesure, I) le résultat (Mesure) et le profil corrigé.
    """
    img = img.astype(np.float32)        # en float sinon les valeurs négatives du DoG sont perdues
    flou = cv2.GaussianBlur(img, (0, 0), SIGMA1)
    dog = flou - cv2.GaussianBlur(img, (0, 0), SIGMA2)
    B_dog, xc = profils_par_bande(dog)

    if ASPECT_BORDS == "marches":
        # Moins la dérivée verticale : la marche clair -> sombre du bord haut devient un pic (maximum)
        # et la marche sombre -> clair du bord bas un creux (minimum). La suite est donc la même
        # qu'en "lignes". Dérivée des profils de bandes (moyenne et dérivée commutent) : 16 profils
        # au lieu de toute l'image.
        B_bords = -np.gradient(profils_par_bande(flou)[0], axis=1)
    else:
        B_bords = B_dog

    pente = estimer_pente(B_bords, xc, suivi)
    I = profil_recale(B_bords, xc, pente)
    I_coeur = profil_recale(B_dog, xc, pente) if B_bords is not B_dog else I

    y_haut, c_haut = trouver_bord_haut(I, suivi.y_haut)
    y_bas, c_bas = trouver_bord_bas(I, y_haut, suivi.y_bas)
    (y_c1, c_c1), (y_c2, c_c2) = trouver_coeur(I_coeur, y_haut, suivi.y_coeur)
    c_coeur = min(c_c1, c_c2)

    haut_ok = c_haut >= SEUIL_HAUT
    mesure = Mesure(
        t=t, pente=pente,
        y_haut=y_haut, c_haut=c_haut, haut_ok=haut_ok,
        y_bas=y_bas, c_bas=c_bas, bas_ok=haut_ok and c_bas >= SEUIL_BAS,
        y_coeur=(y_c1, y_c2), c_coeur=c_coeur, coeur_ok=haut_ok and c_coeur >= SEUIL_COEUR,
    )

    # si on perd une ligne, on la recherche partout à l'image suivante.
    # Le bord haut garde sa dernière position fiable quelques images (une image ratée ne fait pas
    # tout perdre), puis il est recherché partout : sinon, si la fibre a sauté de plus que
    # FENETRE_SUIVI_HAUT (déplacement de la platine), on la chercherait au mauvais endroit pour toujours.
    if mesure.haut_ok:
        suivi.y_haut = y_haut
        suivi.echecs_haut = 0
    else:
        suivi.echecs_haut += 1
        if suivi.echecs_haut >= ECHECS_AVANT_RECHERCHE:
            suivi.y_haut = None
    suivi.y_bas = y_bas if mesure.bas_ok else None
    suivi.y_coeur = (y_c1, y_c2) if mesure.coeur_ok else (None, None)
    return mesure, I


# AFFICHAGE

def afficher_premiere_image(img):
    """
    Enregistre la première image dans fibre.png et l'affiche, avec sa taille et son min/max
    (max = 255 : image saturée).

    Args:
        img (numpy.ndarray): Première image.
    """
    cv2.imwrite(os.path.join(DOSSIER, "fibre.png"), img)
    print("Taille de l'image :", img.shape)
    print("Valeurs min", img.min(), "et max", img.max())

    plt.imshow(img, cmap="gray")
    plt.title("Étape 1 : image de la fibre")
    plt.xlabel("x [pixels]")
    plt.ylabel("y [pixels]")
    plt.colorbar(label="intensité (0-255)")
    plt.show()


def dessiner_profil(I, H, largeur=300):
    """
    Dessine I(y) en blanc sur fond noir.

    Args:
        I (numpy.ndarray): Profil.
        H (int): Hauteur de l'image (px).
        largeur (int): Largeur du dessin (px).

    Returns:
        numpy.ndarray: Image BGR H x largeur.
    """
    panneau = np.zeros((H, largeur, 3), dtype=np.uint8)
    A = I / (np.abs(I).max() + 1e-9)   # entre -1 et 1
    x = (largeur / 2 + A * (largeur / 2 - 10)).astype(np.int32)
    y = np.arange(H, dtype=np.int32)
    pts = np.column_stack([x, y]).reshape(-1, 1, 2)   # polylines veut des points de forme (N, 1, 2)
    cv2.line(panneau, (largeur // 2, 0), (largeur // 2, H), (80, 80, 80), 1)
    cv2.polylines(panneau, [pts], False, (255, 255, 255), 2)
    return panneau


def dessiner_vue(img, I, m):
    """
    Vue en direct : l'image avec les lignes trouvées à gauche, le profil à droite.
    Rouge = bord haut, bleu = bord bas, vert = cœur, gris si pas fiable.

    Args:
        img (numpy.ndarray): Image en niveaux de gris.
        I (numpy.ndarray): Profil corrigé.
        m (Mesure): Mesure de cette image.

    Returns:
        numpy.ndarray: Image BGR réduite de moitié.
    """
    H, W = img.shape
    img_couleur = cv2.cvtColor(img.astype(np.uint8), cv2.COLOR_GRAY2BGR)
    vue = np.hstack([img_couleur, dessiner_profil(I, H)])

    gris = (150, 150, 150)
    lignes = ((m.y_haut, (0, 0, 255), m.haut_ok),       # OpenCV est en BGR
              (m.y_bas, (255, 128, 0), m.bas_ok),
              (m.y_coeur[0], (0, 200, 0), m.coeur_ok),
              (m.y_coeur[1], (0, 200, 0), m.coeur_ok))
    for y_ligne, couleur, ok in lignes:
        if np.isnan(y_ligne):
            continue
        couleur = couleur if ok else gris
        y_gauche = int(round(y_ligne - m.pente * W / 2))
        y_droite = int(round(y_ligne + m.pente * W / 2))
        cv2.line(vue, (0, y_gauche), (W, y_droite), couleur, 2)
        cv2.line(vue, (W, int(round(y_ligne))), (vue.shape[1], int(round(y_ligne))), couleur, 2)

    # pas d'accents ni de µ dans putText, OpenCV ne les affiche pas
    if m.bas_ok:
        texte1 = (f"t = {m.t:5.1f} s   diametre = {m.diametre_px:5.1f} px"
                  f" = {m.diametre_px * UM_PAR_PIXEL:5.1f} um")
    else:
        texte1 = f"t = {m.t:5.1f} s   (mesure peu fiable)"
    texte2 = f"inclinaison = {np.degrees(np.arctan(m.pente)):+.2f} deg"
    if m.coeur_ok:
        texte3 = f"coeur = {m.coeur_px:5.1f} px = {m.coeur_px * UM_PAR_PIXEL:5.1f} um"
    else:
        texte3 = "coeur : mesure peu fiable"
    for i, texte in enumerate((texte1, texte2, texte3)):
        cv2.putText(vue, texte, (20, 60 * (i + 1)), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 255, 255), 3)

    return cv2.resize(vue, None, fx=0.5, fy=0.5)   # sinon la fenêtre est plus grande que l'écran


# RÉSULTATS

def assembler_resultats(mesures):
    """
    Met les mesures de toutes les images en colonnes (nan si pas fiable).

    Args:
        mesures (list): Une Mesure par image.

    Returns:
        dict: {nom de colonne: tableau}, dans l'ordre du CSV.
    """
    def colonne(valeur):
        return np.array([valeur(m) for m in mesures], dtype=float)

    diametre_px = colonne(lambda m: m.diametre_px)
    return {
        "t_s": colonne(lambda m: m.t),
        "y_haut_px": colonne(lambda m: m.y_haut if m.haut_ok else np.nan),
        "y_bas_px": colonne(lambda m: m.y_bas if m.bas_ok else np.nan),
        "diametre_px": diametre_px,
        "diametre_um": diametre_px * UM_PAR_PIXEL,
        "contraste_haut": colonne(lambda m: m.c_haut),
        "contraste_bas": colonne(lambda m: m.c_bas),
        "inclinaison_deg": colonne(lambda m: np.degrees(np.arctan(m.pente))),
        "y_coeur_haut_px": colonne(lambda m: m.y_coeur[0] if m.coeur_ok else np.nan),
        "y_coeur_bas_px": colonne(lambda m: m.y_coeur[1] if m.coeur_ok else np.nan),
        "coeur_um": colonne(lambda m: m.coeur_px) * UM_PAR_PIXEL,
        "decentrage_um": colonne(lambda m: m.decentrage_px) * UM_PAR_PIXEL,
        "contraste_coeur": colonne(lambda m: m.c_coeur),
    }


def afficher_resume(res):
    """
    Affiche la moyenne et l'écart-type des mesures dans la console.

    Args:
        res (dict): Résultats de assembler_resultats.
    """
    nb_ok = int(np.sum(~np.isnan(res["diametre_px"])))
    nb_coeur = int(np.sum(~np.isnan(res["coeur_um"])))
    print(f"\n{len(res['t_s'])} images, diamètre mesuré sur {nb_ok}, cœur mesuré sur {nb_coeur}")
    print(f"Inclinaison : {np.median(res['inclinaison_deg']):+.2f}°")
    print(f"Bord haut   : moyenne {np.nanmean(res['y_haut_px']):.1f} px")
    print(f"Bord bas    : moyenne {np.nanmean(res['y_bas_px']):.1f} px")
    print(f"Diamètre    : {np.nanmean(res['diametre_px']):.1f} px = {np.nanmean(res['diametre_um']):.1f} µm"
          f"  (écart-type {np.nanstd(res['diametre_um']):.1f} µm)")
    print(f"Cœur        : {np.nanmean(res['coeur_um']):.1f} µm entre les deux lignes"
          f"  (écart-type {np.nanstd(res['coeur_um']):.1f} µm)")
    print(f"Décentrage  : {np.nanmean(res['decentrage_um']):+.1f} µm"
          f"  (écart-type {np.nanstd(res['decentrage_um']):.1f} µm)")


def sauvegarder_csv(res, chemin):
    """
    Enregistre les résultats en CSV (séparateur ;).

    Args:
        res (dict): Résultats de assembler_resultats.
        chemin (str): Fichier à écrire.
    """
    np.savetxt(chemin, np.column_stack(list(res.values())),
               delimiter=";", header=";".join(res), comments="", fmt="%.4f")
    print("Résultats enregistrés dans", chemin)


def tracer_resultats(res):
    """
    Trace en fonction du temps : bords, diamètre, cœur et contraste des lignes.

    Args:
        res (dict): Résultats de assembler_resultats.
    """
    t = res["t_s"]
    _, (ax1, ax2, ax3, ax4) = plt.subplots(4, 1, sharex=True, figsize=(8, 10))

    # position des deux bords et des deux lignes du cœur
    ax1.plot(t, res["y_haut_px"] * UM_PAR_PIXEL, color="tab:red", label="bord haut (ligne claire)")
    ax1.plot(t, res["y_bas_px"] * UM_PAR_PIXEL, color="tab:blue", label="bord bas (ligne sombre)")
    ax1.plot(t, res["y_coeur_haut_px"] * UM_PAR_PIXEL, color="tab:green", label="lignes du cœur")
    ax1.plot(t, res["y_coeur_bas_px"] * UM_PAR_PIXEL, color="tab:green")
    ax1.set_ylabel("position y [µm]")
    ax1.set_title("Étape 4 : bords et diamètre de la fibre au cours du temps")
    ax1.invert_yaxis()   # dans une image y va vers le bas
    ax1.legend()

    # diamètre
    ax2.plot(t, res["diametre_um"], color="tab:purple")
    ax2.axhline(DIAMETRE_ATTENDU_UM, color="gray", linestyle="--", label="valeur attendue")
    ax2.set_ylabel("diamètre [µm]")
    ax2.legend()

    # cœur
    ax3.plot(t, res["coeur_um"], color="tab:green", label="distance entre les lignes du cœur")
    ax3.plot(t, res["decentrage_um"], color="tab:olive", label="décentrage du cœur")
    ax3.axhline(0, color="gray", linewidth=0.8)
    ax3.set_ylabel("cœur [µm]")
    ax3.legend()

    # contraste des lignes, avec les seuils en pointillés
    ax4.plot(t, res["contraste_haut"], color="tab:red", label="ligne claire")
    ax4.plot(t, res["contraste_bas"], color="tab:blue", label="ligne sombre")
    ax4.plot(t, res["contraste_coeur"], color="tab:green", label="cœur (plus faible des deux)")
    ax4.axhline(SEUIL_HAUT, color="tab:red", linestyle="--", linewidth=0.8)
    ax4.axhline(SEUIL_BAS, color="tab:blue", linestyle="--", linewidth=0.8)
    ax4.axhline(SEUIL_COEUR, color="tab:green", linestyle="--", linewidth=0.8)
    ax4.set_xlabel("temps [s]")
    ax4.set_ylabel("contraste")
    ax4.legend()

    for ax in (ax1, ax2, ax3, ax4):
        ax.grid(True)
    plt.tight_layout()
    plt.show()


# PROGRAMME PRINCIPAL

def main():
    """
    Ouvre la source, mesure chaque image en direct (q pour arrêter), puis affiche le résumé,
    enregistre positions.csv et trace les graphiques.

    Raises:
        RuntimeError: Si la source ne donne aucune image.
    """
    source = ouvrir_source(VIDEO)
    est_video = isinstance(source, LecteurVideo)
    attente_ms = source.attente_ms if est_video else 1
    print(f"Échelle : {UM_PAR_PIXEL:.4f} µm par pixel "
          f"(pixel {TAILLE_PIXEL_CAPTEUR_UM} µm / grossissement x{GROSSISSEMENT})")

    mesures = []
    try:
        source.start()

        # étape 1 : première image
        img = source.get_image()
        if img is None:
            raise RuntimeError("La source n'a donné aucune image.")
        afficher_premiere_image(img)
        if est_video:
            source.revenir_au_debut()   # pour mesurer aussi la première image

        # étapes 2 à 4 sur toutes les images
        suivi = Suivi()
        t0 = time.perf_counter()
        while True:
            img = source.get_image()
            if img is None:
                break
            t = len(mesures) / source.fps if est_video else time.perf_counter() - t0
            mesure, I = mesurer_image(img, suivi, t)
            mesures.append(mesure)

            cv2.imshow("image | profil I(y)", dessiner_vue(img, I, mesure))
            if cv2.waitKey(attente_ms) & 0xFF == ord("q"):
                break
    finally:
        # on ferme toujours la source, même si le programme plante
        source.close()
        cv2.destroyAllWindows()

    if mesures:
        res = assembler_resultats(mesures)
        afficher_resume(res)
        sauvegarder_csv(res, os.path.join(DOSSIER, "positions.csv"))
        tracer_resultats(res)


if __name__ == "__main__":
    main()
