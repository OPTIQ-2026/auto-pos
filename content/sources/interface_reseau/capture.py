"""
capture.py

Photo et vidéo de la vue affichée dans l'interface (lignes et texte compris), selon le mode choisi.
Utilisé par main_interface.py et main_interface_new.py.

Fichiers : Vidéos/auto-pos/captures/<photo ou video>_<date>_<source>_<mode>.<jpg ou avi>
    source : live ou image
    mode   : profil, reseau ou brut (aucun traitement)

En mode profil, chaque vidéo a un fichier .csv du même nom avec les déplacements (voir TableDeplacements).
Si le mode change pendant un enregistrement, la vidéo continue dans un nouveau fichier.
"""

import csv
import shutil
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from nicegui import ui

import interface_to_shm_header as shm

DOSSIER = Path.home() / "Videos" / "auto-pos" / "captures"   # hors OneDrive
VIDEO_FPS = 10
CODEC = "XVID"               # reste lisible si le programme est arrêté brutalement
ESPACE_MIN_MO = 300          # en dessous, on n'enregistre plus
TRANSITION_S = 0.6           # après un changement de mode, attend que la vue soit stable
SANS_IMAGE = ("No image loaded", "Pas d'image", "Error")


class TableDeplacements:
    """
    Déplacements de la fibre pendant une vidéo (.csv, séparateur ;), une ligne par image mesurée.

    Colonnes :
        heure, t_s          heure de la mesure, temps depuis le début de la vidéo (s)
        decalage_um         centre de la fibre - centre de l'image, positif si la fibre est trop basse
        deplacement_um      decalage_um - première valeur fiable de la vidéo
        fiable              1 si les deux bords sont bien détectés, 0 sinon
        diametre_um, inclinaison_deg
        platine_um          position de la platine (vide si elle n'est pas connectée)
    """
    COLONNES = ("heure", "t_s", "decalage_um", "deplacement_um", "fiable", "diametre_um", "inclinaison_deg",
                "platine_um")

    def __init__(self, chemin):
        self.fichier = open(chemin, "w", newline="", encoding="utf-8")
        self.table = csv.writer(self.fichier, delimiter=";")
        self.table.writerow(self.COLONNES)
        self.debut = time.time()
        self.reference = None
        self.dernier = None

    def ecrire(self, etat):
        """Ajoute une ligne si etat (State du contrôleur) est une nouvelle mesure."""
        if etat is self.dernier or np.isnan(etat.tilt_deg):   # déjà écrite ou image sans mesure
            return
        self.dernier = etat
        t = time.time()
        fiable = getattr(etat, "fibre_fiable", True) and not np.isnan(etat.error_um)
        if fiable and self.reference is None:
            self.reference = etat.error_um
        deplacement = etat.error_um - self.reference if self.reference is not None else float("nan")
        heure = time.strftime("%H:%M:%S", time.localtime(t)) + f".{int(t % 1 * 1000):03d}"
        nombres = (etat.error_um, deplacement, etat.diameter_um, etat.tilt_deg, etat.stage_um)
        decalage, deplacement, diametre, inclinaison, platine = ("" if np.isnan(v) else f"{v:.3f}" for v in nombres)
        self.table.writerow([heure, f"{t - self.debut:.3f}", decalage, deplacement, int(fiable), diametre,
                             inclinaison, platine])
        self.fichier.flush()

    def close(self):
        self.fichier.close()


class Enregistreur:
    """Enregistre la vue du contrôleur (latest_jpeg). Un seul par contrôleur, partagé par toutes les pages."""

    def __init__(self, controleur):
        self.ctrl = controleur
        self.actif = False
        self.message = ""
        self._debut = 0.0
        self._thread = None

    def mode(self):
        """Exemples : live_profil, live_reseau, image_brut."""
        if shm.get("predict_active"):
            traitement = "reseau"
        else:
            traitement = "profil" if shm.get("traitement_profil_active") else "brut"
        return f"{self.ctrl.mode.lower()}_{traitement}"

    def _image_disponible(self):
        return not self.ctrl.state.status.startswith(SANS_IMAGE)

    def _chemin(self, genre, extension):
        """Nouveau fichier. RuntimeError s'il ne reste pas assez de place."""
        DOSSIER.mkdir(parents=True, exist_ok=True)
        libre_mo = shutil.disk_usage(DOSSIER).free / 1e6
        if libre_mo < ESPACE_MIN_MO:
            raise RuntimeError(f"Disque presque plein ({libre_mo:.0f} Mo libres)")
        base = f"{genre}_{time.strftime('%Y%m%d_%H%M%S')}_{self.mode()}"
        chemin, n = DOSSIER / f"{base}.{extension}", 1
        while chemin.exists():
            n += 1
            chemin = DOSSIER / f"{base}_{n}.{extension}"
        return chemin

    def photo(self):
        """Enregistre la vue actuelle et renvoie le chemin du fichier."""
        if not self._image_disponible():
            raise RuntimeError("Pas d'image à capturer")
        chemin = self._chemin("photo", "jpg")
        chemin.write_bytes(self.ctrl.latest_jpeg)
        self.message = f"Photo : {chemin.name}"
        return chemin

    def demarrer(self):
        if self.actif:
            return
        if not self._image_disponible():
            raise RuntimeError("Pas d'image à enregistrer")
        self._chemin("video", "avi")   # vérifie la place avant de commencer
        self.actif = True
        self._debut = time.time()
        self._thread = threading.Thread(target=self._boucle, daemon=True)
        self._thread.start()

    def arreter(self):
        self.actif = False
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None

    def duree(self):
        return time.time() - self._debut if self.actif else 0.0

    def _boucle(self):
        video, table, cle = None, None, None
        cle_vue, t_vue = None, 0.0
        prochaine = time.time()
        try:
            while self.actif:
                if self._image_disponible():
                    vue = cv2.imdecode(np.frombuffer(self.ctrl.latest_jpeg, np.uint8), cv2.IMREAD_COLOR)
                    if (self.mode(), vue.shape) != cle_vue:
                        cle_vue, t_vue = (self.mode(), vue.shape), time.time()
                    if cle_vue != cle:
                        if cle is not None and time.time() - t_vue < TRANSITION_S:
                            time.sleep(0.02)
                            continue
                        if video is not None:
                            video.release()
                        if table is not None:
                            table.close()
                            table = None
                        chemin = self._chemin("video", "avi")
                        video = cv2.VideoWriter(str(chemin), cv2.VideoWriter_fourcc(*CODEC), VIDEO_FPS,
                                                (vue.shape[1], vue.shape[0]))
                        if not video.isOpened():
                            raise RuntimeError("Impossible de créer la vidéo")
                        cle = cle_vue
                        self.message = f"Vidéo : {chemin.name}"
                        if cle[0].endswith("profil"):
                            table = TableDeplacements(chemin.with_suffix(".csv"))
                            self.message += " (+ déplacements en .csv)"
                    if table is not None:
                        table.ecrire(self.ctrl.state)
                    if shutil.disk_usage(DOSSIER).free / 1e6 < ESPACE_MIN_MO:
                        raise RuntimeError("Disque presque plein, enregistrement arrêté")
                    maintenant = time.time()
                    if maintenant - prochaine > 1:
                        prochaine = maintenant
                    while prochaine <= maintenant:   # répète la vue si on est en retard
                        video.write(vue)
                        prochaine += 1 / VIDEO_FPS
                time.sleep(0.02)
        except Exception as erreur:
            self.message = f"Vidéo arrêtée : {erreur}"
        finally:
            self.actif = False
            if video is not None:
                video.release()
            if table is not None:
                table.close()


def carte(enregistreur):
    """Carte "Capture" de l'interface : choix Photo / Vidéo et un bouton."""

    def cliquer():
        try:
            if enregistreur.actif:
                enregistreur.arreter()
            elif choix.value == "Photo":
                enregistreur.photo()
            else:
                enregistreur.demarrer()
        except Exception as erreur:
            ui.notify(str(erreur), type="warning")
        actualiser()

    def actualiser():
        actif = enregistreur.actif
        choix.set_enabled(not actif)
        if actif:
            bouton.text = f"Arrêter ({enregistreur.duree():.0f} s)"
        else:
            bouton.text = "Prendre une photo" if choix.value == "Photo" else "Enregistrer une vidéo"
        bouton.props(f"color={'negative' if actif else 'primary'}")
        texte.text = enregistreur.message

    with ui.card().classes("w-full"):
        ui.label("Capture").classes("text-lg font-semibold")
        choix = ui.toggle(["Photo", "Vidéo"], value="Vidéo" if enregistreur.actif else "Photo",
                          on_change=lambda: actualiser()).props("no-caps")
        bouton = ui.button(on_click=cliquer).props("no-caps").classes("w-full")
        texte = ui.label().classes("text-xs text-grey-7 break-all")
        ui.label(f"Dossier : {DOSSIER}").classes("text-xs text-grey-7 break-all")

    actualiser()
    ui.timer(0.5, actualiser)
