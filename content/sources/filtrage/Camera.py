"""
Tâche 1 — Acquisition live avec une caméra IDS (uEye CP) via IDS peak.
Installer : IDS peak (extended setup), puis
            pip install ids_peak ids_peak_ipl opencv-python numpy

python Camera.py        : affichage live. Touches : '+' / '-' exposition, 'q' quitter.
python Camera.py --shm  : publie chaque image dans la SHM (lancé par main.py pour "camera").
"""
import sys
import time

import numpy as np
import cv2

try:
    from ids_peak import ids_peak
    from ids_peak_ipl import ids_peak_ipl
    from ids_peak import ids_peak_ipl_extension
except ImportError:      # permet le mode vidéo (VIDEO dans filtrage.py) sur un PC sans IDS peak
    ids_peak = None


class CameraPeak:
    def __init__(self, index=0):
        if ids_peak is None:
            raise ImportError("IDS peak n'est pas installé (pip install ids_peak ids_peak_ipl).")
        ids_peak.Library.Initialize()
        dm = ids_peak.DeviceManager.Instance()
        dm.Update()
        if dm.Devices().empty():
            raise RuntimeError("Aucune caméra trouvée ")
        self.dev = dm.Devices()[index].OpenDevice(ids_peak.DeviceAccessType_Control)
        self.nm = self.dev.RemoteDevice().NodeMaps()[0]   # paramètres caméra
        self.exposition_ms = None                         # valeurs réellement appliquées
        self.gain = None

        # Niveaux de gris 8 bits si la caméra le propose
        try:
            self.nm.FindNode("PixelFormat").SetCurrentEntry("Mono8")
        except Exception:
            pass                                          # conversion faite plus bas

        # Flux de données + buffers où arrivent les images
        self.ds = self.dev.DataStreams()[0].OpenDataStream()
        taille = self.nm.FindNode("PayloadSize").Value()
        for _ in range(self.ds.NumBuffersAnnouncedMinRequired()):
            self.ds.QueueBuffer(self.ds.AllocAndAnnounceBuffer(taille))

        # Couper les modes automatiques, sinon exposition/gain sont en lecture seule
        for nom in ("ExposureAuto", "GainAuto"):
            self._essayer(lambda: self.nm.FindNode(nom).SetCurrentEntry("Off"), nom)

    # outils
    @staticmethod
    def _essayer(action, nom):
        try:
            action()
            return True
        except Exception as e:
            print(f"[info] réglage '{nom}' impossible : {str(e).splitlines()[0][:120]}")
            return False

    @staticmethod
    def _ecrivable(node):
        return node.AccessStatus() == ids_peak.NodeAccessStatus_ReadWrite

    # réglages
    def set_exposure(self, ms):
        node = self.nm.FindNode("ExposureTime")           # en µs
        if self._ecrivable(node):
            us = min(max(ms * 1e3, node.Minimum()), node.Maximum())
            node.SetValue(us)
        else:
            print("[info] ExposureTime non modifiable, valeur actuelle conservée")
        self.exposition_ms = node.Value() / 1e3           # valeur appliquée [ms]
        return self.exposition_ms

    def set_gain(self, g):
        def faire():
            try:
                self.nm.FindNode("GainSelector").SetCurrentEntry("All")
            except Exception:
                pass
            node = self.nm.FindNode("Gain")               # 1.0 = pas d'amplification
            node.SetValue(min(max(g, node.Minimum()), node.Maximum()))
            self.gain = node.Value()                      # valeur appliquée
        self._essayer(faire, "Gain")

    # acquisition
    def start(self):
        self.nm.FindNode("TLParamsLocked").SetValue(1)
        self.ds.StartAcquisition()
        self.nm.FindNode("AcquisitionStart").Execute()
        self.nm.FindNode("AcquisitionStart").WaitUntilDone()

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
        buf = self.ds.WaitForFinishedBuffer(timeout_ms)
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
        self.ds.QueueBuffer(buf)
        return arr, infos

    def close(self):
        try:
            self.nm.FindNode("AcquisitionStop").Execute()
            self.ds.KillWait()
            self.ds.StopAcquisition(ids_peak.AcquisitionStopMode_Default)
            self.ds.Flush(ids_peak.DataStreamFlushMode_DiscardAll)
            for b in self.ds.AnnouncedBuffers():
                self.ds.RevokeBuffer(b)
            self.nm.FindNode("TLParamsLocked").SetValue(0)
        finally:
            ids_peak.Library.Close()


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
    try:
        source.start()
        shm.set("camera_state", True)

        while True:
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

            exposure_ms = None if est_video else source.exposition_ms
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
    """Affichage live de la caméra IDS, '+' / '-' pour l'exposition, 'q' pour quitter."""
    cam = CameraPeak()
    expo = cam.set_exposure(10.0)          # ms — mets la valeur trouvée dans le Cockpit
    cam.set_gain(1.0)
    cam.start()
    try:
        while True:
            img = cam.get_image()
            aff = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
            sature = img.max() >= 255
            cv2.putText(aff, f"expo {expo:.2f} ms   max {img.max()}", (10, 30),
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
    finally:
        cam.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    if "--shm" in sys.argv:
        diffuser_dans_shm()
    else:
        affichage_live()