"""
Tâche 1 — Acquisition live avec une caméra IDS (uEye CP) via IDS peak.
Installer : IDS peak (extended setup), puis
            pip install ids_peak ids_peak_ipl opencv-python numpy

python camera_connection.py        : affichage live. Touches : '+' / '-' exposition, 'c' / 'x' contraste
                                     (affichage seulement), 'q' quitter.
python camera_connection.py --shm  : publie chaque image dans la SHM (lancé par main.py pour "camera").

IDS peak Cockpit doit être fermé : une seule application peut piloter la caméra.
"""
import os
import sys
import time

import numpy as np
import cv2

# Le pilotage de la caméra (connexion, réglages, start / pause) est dans camera/main_camera.py (Agathe).
# sources/ est ajouté aussi car main_camera.py importe le paquet shm.
SOURCES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for dossier in (os.path.join(SOURCES, "camera"), SOURCES):
    if dossier not in sys.path:
        sys.path.append(dossier)

try:
    from ids_peak import ids_peak
    from ids_peak_ipl import ids_peak_ipl
    from ids_peak import ids_peak_ipl_extension
except ImportError:      # permet le mode vidéo (VIDEO dans filtrage.py) sur un PC sans IDS peak
    ids_peak = None
    Camera = object
else:
    from main_camera import Camera


class CameraPeak(Camera):
    """
    Classe Camera de camera/main_camera.py, complétée pour le filtrage : images brutes (sans contraste)
    en niveaux de gris 8 bits (numpy uint8 2D), avec horodatage et numéro d'image.

    Hérités de Camera : set_exposure, set_gain, set_frame_rate, set_black_level, et les valeurs
    réellement appliquées exposure_ms, gain, frame_rate, black_level, ainsi que width, height, running.
    """

    def __init__(self, frame_rate=None, black_level=None):
        """
        Ouvre la première caméra trouvée, avec les réglages d'usine, sans démarrer l'acquisition.

        Args:
            frame_rate (float, optional): Images par seconde ; None = valeur de la caméra.
                La cadence limite l'exposition maximale (exposition < 1 / cadence).
            black_level (float, optional): Niveau du noir ; None = valeur de la caméra.
        """
        if ids_peak is None:
            raise ImportError("IDS peak n'est pas installé (pip install ids_peak ids_peak_ipl).")
        super().__init__(frame_rate=frame_rate, black_level=black_level)
        # Pas de contraste sur les images mesurées : il fausserait le profil et la saturation.
        # None : l'interface voit que ce réglage n'est pas disponible.
        self.set_contrast = None

        try:
            self.connect()
        except IndexError:                                # liste des caméras vide
            ids_peak.Library.Close()
            raise RuntimeError("Aucune caméra trouvée (branchée ? IDS peak Cockpit fermé ?)") from None
        except Exception:
            ids_peak.Library.Close()
            raise

        # Niveaux de gris 8 bits si la caméra le propose (sinon conversion dans get_image_horodatee)
        # et modes automatiques coupés (sinon exposition / gain sont en lecture seule).
        for nom, valeur in (("PixelFormat", "Mono8"), ("ExposureAuto", "Off"), ("GainAuto", "Off")):
            try:
                self._nodes.FindNode(nom).SetCurrentEntry(valeur)
            except Exception as e:
                print(f"[info] réglage '{nom}' impossible : {str(e).splitlines()[0][:120]}")

    def _set(self, name, value):
        """
        Comme Camera._set, mais un réglage impossible n'arrête pas le programme.

        Returns:
            float: Valeur appliquée ; valeur actuelle si value est None ou si le réglage est en
                lecture seule ; None si le réglage n'existe pas (sauf l'exposition, indispensable).
        """
        try:
            node = self._nodes.FindNode(name)
            if value is None:
                return node.Value()
            if node.AccessStatus() != ids_peak.NodeAccessStatus_ReadWrite:
                print(f"[info] {name} non modifiable, valeur actuelle conservée")
                return node.Value()
            return super()._set(name, value)
        except Exception as e:
            if name == "ExposureTime":
                raise
            print(f"[info] réglage '{name}' impossible : {str(e).splitlines()[0][:120]}")
            return None

    # acquisition
    def start(self):
        """Démarre (ou redémarre après pause) l'acquisition. Sans effet si elle tourne déjà."""
        if not self.running:
            super().start()

    def pause(self):
        """Arrête l'acquisition sans fermer la caméra (on reprend avec start)."""
        if self.running:
            super().pause()

    def get_image(self, timeout_ms=2000):
        """Image suivante -> tableau numpy 2D (hauteur, largeur), uint8."""
        return self.get_image_horodatee(timeout_ms)[0]

    def get_image_horodatee(self, timeout_ms=2000):
        """
        Image suivante avec les infos du buffer, lues avant de rendre le buffer à la caméra.

        Returns:
            tuple: (image uint8 2D, infos) avec infos = {
                "t_camera": horodatage matériel en s (horloge de la caméra), None si indisponible,
                "frame_id_camera": numéro d'image de la caméra (un trou = image perdue), None si indisponible,
            }
        """
        buf = self._stream.WaitForFinishedBuffer(timeout_ms)
        infos = {"t_camera": None, "frame_id_camera": None}
        try:
            infos["t_camera"] = buf.Timestamp_ns() * 1e-9
        except Exception:
            pass
        try:
            infos["frame_id_camera"] = int(buf.FrameID())
        except Exception:
            pass
        img = ids_peak_ipl_extension.BufferToImage(buf)
        img = img.ConvertTo(ids_peak_ipl.PixelFormat(ids_peak_ipl.PixelFormatName_Mono8))
        arr = img.get_numpy_2D().copy()                   # copie avant de rendre le buffer
        self._stream.QueueBuffer(buf)
        return arr, infos


def contraste(img, facteur):
    """
    Contraste autour du gris moyen (1 = image inchangée). Pour l'AFFICHAGE seulement :
    appliqué aux images mesurées, il fausserait le profil et la détection de saturation.
    """
    niveaux = (np.arange(256) - 127.5) * max(facteur, 0.0) + 127.5
    return np.clip(niveaux, 0, 255).astype(np.uint8)[img]


def appliquer_reglages(camera, reglages):
    """Applique les réglages présents dans reglages (exposure, gain, frame_rate, black_level)."""
    reglages_possibles = {"exposure": camera.set_exposure, "gain": camera.set_gain,
                          "frame_rate": camera.set_frame_rate, "black_level": camera.set_black_level}
    for nom, regler in reglages_possibles.items():
        if reglages.get(nom) is None:
            continue
        try:
            applique = regler(float(reglages[nom]))
            print(f"[camera] {nom} = {applique}", flush=True)
        except Exception as erreur:
            print(f"[camera] {nom} non appliqué : {erreur}", flush=True)


def diffuser_dans_shm():
    """
    Publie chaque image de la caméra (ou de la vidéo VIDEO de filtrage.py) dans la SHM :
    d'abord camera_frame (dict), puis frame_id. Le filtrage et l'interface lisent ces variables.

    camera_frame = {
        "frame_id":          numéro publié par ce programme (0, 1, 2, ...),
        "frame_id_camera":   numéro donné par la caméra (un trou = image perdue par la caméra),
        "t_camera":          horodatage matériel de la caméra (s, horloge de la caméra),
        "t_reception":       time.time() quand l'image est arrivée sur le PC,
        "t_capture":         estimation du début d'exposition, en time.time(),
        "exposure_ms":       exposition appliquée (None pour une vidéo),
        "gain":              gain appliqué (None pour une vidéo),
        "saturee":           True si au moins un pixel vaut 255,
        "nb_perdues_camera": total des images perdues par la caméra depuis le lancement,
        "image":             numpy uint8 2D,
    }

    t_capture = t_reception - exposition. Le vrai début d'exposition est un peu plus tôt
    (il manque le transfert USB) : le temps de stabilisation du stepper doit couvrir cette marge.
    La vidéo est relue en boucle pour que le système tourne en continu pendant les tests.
    """
    import filtrage_to_shm_header as shm
    from filtrage import VIDEO, LecteurVideo, ouvrir_source

    print("Lancement de la camera")

    source = ouvrir_source(VIDEO)
    est_video = isinstance(source, LecteurVideo)

    frame_id = 0
    dernier_id_camera = None
    nb_perdues = 0
    dernier_reglage = shm.get("reglages_camera")["id"]
    prochain_test_reglages = 0.0
    try:
        source.start()
        shm.set("camera_state", True)

        while True:
            # réglages demandés par l'interface (lus 3 fois par seconde)
            if not est_video and time.time() >= prochain_test_reglages:
                prochain_test_reglages = time.time() + 0.3
                reglages = shm.get("reglages_camera")
                if reglages["id"] != dernier_reglage:
                    dernier_reglage = reglages["id"]
                    appliquer_reglages(source, reglages)

            img, infos = source.get_image_horodatee()
            t_reception = time.time()

            if img is None:
                if est_video:
                    source.revenir_au_debut()       # fin de la vidéo : on recommence
                    continue
                raise RuntimeError("La caméra n'a pas renvoyé d'image.")

            # images perdues par la caméra (trou dans sa numérotation)
            id_camera = infos["frame_id_camera"]
            if id_camera is not None and dernier_id_camera is not None and id_camera > dernier_id_camera + 1:
                nb_perdues += id_camera - dernier_id_camera - 1
            dernier_id_camera = id_camera

            exposure_ms = None if est_video else source.exposure_ms
            t_capture = t_reception - (exposure_ms or 0) / 1000

            # L'image d'abord, le numéro ensuite : quand le filtrage voit un nouveau
            # frame_id, l'image correspondante est déjà dans camera_frame.
            shm.set("camera_frame", {
                "frame_id": frame_id,
                "frame_id_camera": id_camera,
                "t_camera": infos["t_camera"],
                "t_reception": t_reception,
                "t_capture": t_capture,
                "exposure_ms": exposure_ms,
                "gain": None if est_video else source.gain,
                "frame_rate": None if est_video else source.frame_rate,
                "black_level": None if est_video else source.black_level,
                "saturee": bool(img.max() >= 255),
                "nb_perdues_camera": nb_perdues,
                "image": img,
            })
            shm.set("frame_id", frame_id)
            frame_id += 1

            if est_video:
                time.sleep(source.attente_ms / 1000)   # cadence de la vidéo

    finally:
        try:
            shm.set("camera_state", False)
        except Exception:
            pass
        source.close()


def affichage_live():
    """Affichage live de la caméra IDS : '+' / '-' exposition, 'c' / 'x' contraste, 'q' quitter."""
    cam = CameraPeak()
    expo = cam.set_exposure(10.0)          # ms — mets la valeur trouvée dans le Cockpit
    cam.set_gain(1.0)
    facteur = 1.0                          # contraste d'affichage, sans effet sur les mesures
    cam.start()
    try:
        while True:
            img = cam.get_image()
            sature = img.max() >= 255      # sur l'image brute, avant le contraste
            aff = cv2.cvtColor(contraste(img, facteur), cv2.COLOR_GRAY2BGR)
            cv2.putText(aff, f"expo {expo:.2f} ms   max {img.max()}   contraste x{facteur:.2f}", (10, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                        (0, 0, 255) if sature else (0, 255, 0), 2)
            cv2.imshow("IDS live", aff)
            k = cv2.waitKey(1) & 0xFF
            if k == ord("q"):
                break
            if k == ord("+"):
                expo = cam.set_exposure(expo * 1.25)
            if k == ord("-"):
                expo = cam.set_exposure(expo / 1.25)
            if k == ord("c"):
                facteur *= 1.25
            if k == ord("x"):
                facteur /= 1.25
    finally:
        cam.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    if "--shm" in sys.argv:
        diffuser_dans_shm()
    else:
        affichage_live()
