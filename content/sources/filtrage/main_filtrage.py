"""
main_filtrage.py

Mesure en direct de la fibre à partir des images publiées par la caméra dans la SHM.

On traite toujours l'image la plus récente : si le filtrage est plus lent que la caméra,
les images intermédiaires sont sautées (comptées dans nb_images_sautees) au lieu de prendre du retard.

Pour chaque image traitée, écriture de mesure_fibre :
    {
        # résultats (nan si la mesure n'est pas fiable)
        "diametre_um", "coeur_um", "decentrage_um", "pente",
        "haut_ok", "diametre_ok", "coeur_ok",

        # position dans l'image (lignes de l'image, à la colonne du centre ; nan si pas fiable)
        "y_haut_px", "y_bas_px",
        "y_centre_px",          # centre de la fibre (milieu des deux bords)
        "y_coeur_centre_px",    # centre du cœur (milieu des deux lignes du cœur)
        "hauteur_image",

        # temps (time.time(), horloge commune à tous les processus)
        "frame_id", "t", "t_capture", "t_mesure",
        "latence_ms",              # de la capture (t_capture) à la publication de la mesure
        "duree_traitement_ms",     # durée de mesurer_image seule
        "nb_images_sautees",       # images non traitées depuis la mesure précédente
        "nb_images_sautees_total",
        "saturee",                 # recopié de l'image : mesure douteuse si True
        "pendant_mouvement",       # image prise pendant / juste après un mouvement de la platine
    }

Toutes les mesures sont aussi enregistrées dans filtrage/mesures/mesures_<date>.csv (séparateur ;),
une ligne par image, écrite tout de suite (rien n'est perdu si le programme est arrêté brutalement).

Quand la platine bouge, la fibre peut sauter de plus que les fenêtres de suivi de filtrage.py :
le suivi est alors remis à zéro (recherche dans toute l'image) pour les images prises pendant
le mouvement et jusqu'à MARGE_APRES_MOUVEMENT_S après.

filtrage.py reste utilisable seul (python filtrage.py) pour les tests et l'enregistrement de positions.csv.
"""

import csv
import os
import time

import cv2
import numpy as np

import filtrage_to_shm_header as shm
from filtrage import DOSSIER, UM_PAR_PIXEL, Suivi, dessiner_vue, mesurer_image


AFFICHAGE = True            # fenêtre de contrôle (image + profil) ; 'q' pour arrêter
AFFICHER_TOUTES_LES = 5     # n'afficher qu'une image traitée sur N (cv2.imshow coûte du temps)
ATTENTE_S = 0.002           # pause quand aucune nouvelle image n'est arrivée
BILAN_TOUTES_LES = 100      # bilan des temps dans la console toutes les N images traitées
ENREGISTRER_CSV = True
MARGE_APRES_MOUVEMENT_S = 0.1   # suivi remis à zéro jusqu'à 0,1 s après la fin d'un mouvement

# vidéo de la vue du filtrage (bords, cible du stepper, position de la platine), à cadence fixe
# pour être relue en temps réel sans ralentir le filtrage
ENREGISTRER_VIDEO = True
VIDEO_FPS = 10
DOSSIER_VIDEO = os.path.join(os.path.expanduser("~"), "Videos", "auto-pos")   # hors OneDrive (fichiers lourds)


def resultats(mesure, hauteur_image):
    """Résultats d'une Mesure en float / bool Python (µm et px) pour la SHM."""
    y_centre = (mesure.y_haut + mesure.y_bas) / 2 if mesure.bas_ok else np.nan
    y_coeur = (mesure.y_coeur[0] + mesure.y_coeur[1]) / 2 if mesure.coeur_ok else np.nan
    return {
        "t": float(mesure.t),
        "diametre_um": float(mesure.diametre_px * UM_PAR_PIXEL),
        "coeur_um": float(mesure.coeur_px * UM_PAR_PIXEL),
        "decentrage_um": float(mesure.decentrage_px * UM_PAR_PIXEL),
        "pente": float(mesure.pente),
        "haut_ok": bool(mesure.haut_ok),
        "diametre_ok": bool(mesure.bas_ok),
        "coeur_ok": bool(mesure.coeur_ok),
        "y_haut_px": float(mesure.y_haut) if mesure.haut_ok else np.nan,
        "y_bas_px": float(mesure.y_bas) if mesure.bas_ok else np.nan,
        "y_centre_px": float(y_centre),
        "y_coeur_centre_px": float(y_coeur),
        "y_coeur_haut_px": float(mesure.y_coeur[0]) if mesure.coeur_ok else np.nan,
        "y_coeur_bas_px": float(mesure.y_coeur[1]) if mesure.coeur_ok else np.nan,
        "hauteur_image": int(hauteur_image),
    }


def pendant_mouvement(frame):
    """True si l'image a été prise pendant un mouvement de la platine ou juste après."""
    etat = shm.get("etat_stepper")
    if etat["en_mouvement"]:
        return True
    t_fin = etat["t_fin_mouvement"]
    return t_fin is not None and frame["t_capture"] < t_fin + MARGE_APRES_MOUVEMENT_S


def ouvrir_csv():
    """Crée filtrage/mesures/mesures_<date>.csv et renvoie le fichier ouvert."""
    dossier = os.path.join(DOSSIER, "mesures")
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, time.strftime("mesures_%Y%m%d_%H%M%S.csv"))
    print(f"Enregistrement des mesures dans {chemin}")
    return open(chemin, "w", newline="", encoding="utf-8")


def vue_complete(image, I, mesure):
    """
    Vue du filtrage (dessiner_vue, réduite de moitié) + infos du stepper :
    ligne cible (milieu de l'image, cible par défaut du stepper), position de la platine, mouvement en cours.
    """
    vue = dessiner_vue(image, I, mesure)
    H, W = image.shape
    y_cible = H // 4                          # milieu de l'image, dans la vue réduite de moitié
    cv2.line(vue, (0, y_cible), (W // 2, y_cible), (255, 0, 255), 1)
    cv2.putText(vue, "cible", (W // 2 - 60, y_cible - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 0, 255), 2)

    position = shm.get("current_position")
    etat = shm.get("etat_stepper")
    texte = time.strftime("%H:%M:%S")
    if isinstance(position, dict):
        texte += "   platine " + "  ".join(f"{axe} = {um:9.1f} um" for axe, um in position.items())
    cv2.putText(vue, texte, (10, vue.shape[0] - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
    if etat["en_mouvement"]:
        cv2.putText(vue, "PLATINE EN MOUVEMENT", (10, vue.shape[0] - 45), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
    return vue


class EnregistreurVideo:
    """Vidéo .avi (MJPG) à VIDEO_FPS images/s : on écrit la dernière vue à chaque tic d'horloge."""

    def __init__(self):
        os.makedirs(DOSSIER_VIDEO, exist_ok=True)
        self.chemin = os.path.join(DOSSIER_VIDEO, time.strftime("video_%Y%m%d_%H%M%S.avi"))
        self.video = None
        self.prochaine = None

    def a_ecrire(self):
        return self.prochaine is None or time.time() >= self.prochaine

    def ecrire(self, vue):
        maintenant = time.time()
        if self.video is None:
            self.video = cv2.VideoWriter(self.chemin, cv2.VideoWriter_fourcc(*"MJPG"), VIDEO_FPS,
                                         (vue.shape[1], vue.shape[0]))
            self.prochaine = maintenant
            print(f"Enregistrement de la vidéo dans {self.chemin}", flush=True)
        if maintenant - self.prochaine > 1:       # long arrêt des images : on ne rattrape pas
            self.prochaine = maintenant
        while self.prochaine <= maintenant:       # duplique si on a pris du retard (lecture en temps réel)
            self.video.write(vue)
            self.prochaine += 1 / VIDEO_FPS

    def close(self):
        if self.video is not None:
            self.video.release()
            print(f"Vidéo enregistrée : {self.chemin}", flush=True)


def afficher_bilan(durees, latences, nb_sautees):
    """Affiche dans la console la durée de traitement, la latence et les images sautées."""
    print(f"[filtrage] traitement {np.mean(durees):5.1f} ms (max {np.max(durees):5.1f}) | "
          f"latence {np.mean(latences):5.1f} ms (max {np.max(latences):5.1f}) | "
          f"sautées {nb_sautees} sur les {len(durees) + nb_sautees} dernières images", flush=True)


def main():
    print("Lancement du filtrage")
    print(f"Échelle : {UM_PAR_PIXEL:.4f} µm par pixel")

    suivi = Suivi()
    dernier_id = -1         # valeur initiale de frame_id : aucune image publiée
    nb_traitees = 0
    nb_sautees_total = 0
    durees, latences, nb_sautees_bilan = [], [], 0
    fichier, ecrivain = (ouvrir_csv() if ENREGISTRER_CSV else None), None
    video = EnregistreurVideo() if ENREGISTRER_VIDEO else None
    prochain_test_arret = 0.0

    try:
        while True:
            if time.time() >= prochain_test_arret:   # main.py demande l'arrêt : on ferme proprement
                prochain_test_arret = time.time() + 0.5
                if shm.get("arret_demande"):
                    break

            if shm.get("frame_id") == dernier_id:
                time.sleep(ATTENTE_S)
                continue

            # L'id contenu dans camera_frame fait foi (la caméra a pu publier une image
            # plus récente entre les deux lectures ; on traite alors directement celle-là).
            frame = shm.get("camera_frame")
            frame_id = frame["frame_id"]
            nb_sautees = max(frame_id - dernier_id - 1, 0) if dernier_id >= 0 else 0
            nb_sautees_total += nb_sautees
            dernier_id = frame_id

            # la fibre a pu bouger de plus que les fenêtres de suivi : on la recherche partout
            bouge = pendant_mouvement(frame)
            if bouge:
                suivi = Suivi()

            t = frame["t_camera"] if frame["t_camera"] is not None else frame["t_reception"]
            debut = time.perf_counter()
            mesure, I = mesurer_image(frame["image"], suivi, t)
            duree_ms = (time.perf_counter() - debut) * 1000

            t_mesure = time.time()
            latence_ms = (t_mesure - frame["t_capture"]) * 1000

            ligne = {
                **resultats(mesure, frame["image"].shape[0]),
                "frame_id": frame_id,
                "t_capture": frame["t_capture"],
                "t_mesure": t_mesure,
                "latence_ms": latence_ms,
                "duree_traitement_ms": duree_ms,
                "nb_images_sautees": nb_sautees,
                "nb_images_sautees_total": nb_sautees_total,
                "saturee": frame["saturee"],
                "pendant_mouvement": bouge,
            }
            # + le profil I(y), pour que l'interface dessine la même vue (pas dans le CSV)
            shm.set("mesure_fibre", {**ligne, "profil": I.astype(np.float32)})

            if fichier is not None:
                if ecrivain is None:
                    ecrivain = csv.DictWriter(fichier, fieldnames=list(ligne), delimiter=";")
                    ecrivain.writeheader()
                ecrivain.writerow(ligne)
                fichier.flush()

            nb_traitees += 1
            durees.append(duree_ms)
            latences.append(latence_ms)
            nb_sautees_bilan += nb_sautees
            if nb_traitees % BILAN_TOUTES_LES == 0:
                afficher_bilan(durees, latences, nb_sautees_bilan)
                durees, latences, nb_sautees_bilan = [], [], 0

            afficher = AFFICHAGE and nb_traitees % AFFICHER_TOUTES_LES == 0
            filmer = video is not None and video.a_ecrire()
            if afficher or filmer:
                vue = vue_complete(frame["image"], I, mesure)
                if filmer:
                    video.ecrire(vue)
                if afficher:
                    cv2.imshow("filtrage | image + profil", vue)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break
    finally:
        if video is not None:
            video.close()
        if fichier is not None:
            fichier.close()
        if AFFICHAGE:
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
