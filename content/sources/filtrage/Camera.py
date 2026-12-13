"""
Tâche 1 — Acquisition live avec une caméra IDS (uEye CP) via IDS peak.
Installer : IDS peak (extended setup), puis
            pip install ids_peak ids_peak_ipl opencv-python numpy

python Camera.py        : affichage live. Touches : '+' / '-' exposition, 'c' / 'x' contraste
                          (affichage seulement), 'q' quitter.
python Camera.py --shm  : publie chaque image dans la SHM (lancé par main.py pour "camera").

IDS peak Cockpit doit être fermé : une seule application peut piloter la caméra.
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
    """
    Caméra IDS pilotée avec IDS peak. Images en niveaux de gris 8 bits (numpy uint8 2D).

    Attributes:
        exposition_ms (float): Exposition réellement appliquée (ms).
        gain (float): Gain réellement appliqué (1 = pas d'amplification), None si non réglable.
        frame_rate (float): Images par seconde appliquées, None si non réglable.
        black_level (float): Niveau du noir appliqué, None si non réglable.
        width, height (int): Taille des images (px).
        running (bool): True pendant l'acquisition.
    """

    def __init__(self, index=0, reglages_usine=True, frame_rate=None, black_level=None):
        """
        Ouvre la caméra et prépare l'acquisition (sans la démarrer).

        Args:
            index (int): Numéro de la caméra si plusieurs sont branchées.
            reglages_usine (bool): True pour repartir du UserSet "Default" : les réglages faits
                dans IDS peak Cockpit sont oubliés, la caméra démarre toujours dans le même état.
            frame_rate (float, optional): Images par seconde ; None = valeur de la caméra.
                La cadence limite l'exposition maximale (exposition < 1 / cadence).
            black_level (float, optional): Niveau du noir ; None = valeur de la caméra.
        """
        if ids_peak is None:
            raise ImportError("IDS peak n'est pas installé (pip install ids_peak ids_peak_ipl).")
        ids_peak.Library.Initialize()
        dm = ids_peak.DeviceManager.Instance()
        dm.Update()
        if dm.Devices().empty():
            ids_peak.Library.Close()
            raise RuntimeError("Aucune caméra trouvée (branchée ? IDS peak Cockpit fermé ?)")
        self.dev = dm.Devices()[index].OpenDevice(ids_peak.DeviceAccessType_Control)
        self.nm = self.dev.RemoteDevice().NodeMaps()[0]   # paramètres caméra
        self.exposition_ms = None                         # valeurs réellement appliquées
        self.gain = None
        self.frame_rate = None
        self.black_level = None
        self.running = False

        # Réglages d'usine : à faire avant tout le reste (ils écrasent le format, l'exposition...)
        if reglages_usine:
            def charger_defaut():
                self.nm.FindNode("UserSetSelector").SetCurrentEntry("Default")
                self.nm.FindNode("UserSetLoad").Execute()
                self.nm.FindNode("UserSetLoad").WaitUntilDone()
            self._essayer(charger_defaut, "UserSet Default")

        # Niveaux de gris 8 bits si la caméra le propose
        try:
            self.nm.FindNode("PixelFormat").SetCurrentEntry("Mono8")
        except Exception:
            pass                                          # conversion faite dans get_image_horodatee

        # Couper les modes automatiques, sinon exposition/gain sont en lecture seule
        for nom in ("ExposureAuto", "GainAuto"):
            self._essayer(lambda: self.nm.FindNode(nom).SetCurrentEntry("Off"), nom)

        self.width = self.nm.FindNode("Width").Value()
        self.height = self.nm.FindNode("Height").Value()
        if frame_rate is not None:
            self.set_frame_rate(frame_rate)
        if black_level is not None:
            self.set_black_level(black_level)
        self.exposition_ms = self.nm.FindNode("ExposureTime").Value() / 1e3

        # Flux de données + buffers où arrivent les images (mis en file au start)
        self.ds = self.dev.DataStreams()[0].OpenDataStream()
        taille = self.nm.FindNode("PayloadSize").Value()
        for _ in range(self.ds.NumBuffersAnnouncedMinRequired()):
            self.ds.AllocAndAnnounceBuffer(taille)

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

    def _regler(self, nom, valeur):
        """
        Règle un paramètre numérique, ramené entre son minimum et son maximum.

        Returns:
            float: Valeur réellement appliquée (la valeur actuelle si le paramètre n'est pas modifiable).
        """
        node = self.nm.FindNode(nom)
        if self._ecrivable(node):
            node.SetValue(min(max(valeur, node.Minimum()), node.Maximum()))
        else:
            print(f"[info] {nom} non modifiable, valeur actuelle conservée")
        return node.Value()

    # réglages
    def set_exposure(self, ms):
        """Exposition en ms. Retourne la valeur appliquée (limitée par la cadence d'images)."""
        self.exposition_ms = self._regler("ExposureTime", ms * 1e3) / 1e3   # la caméra travaille en µs
        return self.exposition_ms

    def set_gain(self, g):
        """Gain (1.0 = pas d'amplification). Retourne la valeur appliquée, None si non réglable."""
        def faire():
            for entree in ("AnalogAll", "All"):           # nom selon le modèle de caméra
                try:
                    self.nm.FindNode("GainSelector").SetCurrentEntry(entree)
                    break
                except Exception:
                    pass
            self.gain = self._regler("Gain", g)
        self._essayer(faire, "Gain")
        return self.gain

    def set_frame_rate(self, fps):
        """
        Images par seconde. Retourne la valeur appliquée, None si non réglable.
        La caméra peut réduire l'exposition pour tenir la cadence : exposition_ms est relue.
        """
        def faire():
            self.frame_rate = self._regler("AcquisitionFrameRate", fps)
            self.exposition_ms = self.nm.FindNode("ExposureTime").Value() / 1e3
        self._essayer(faire, "AcquisitionFrameRate")
        return self.frame_rate

    def set_black_level(self, niveau):
        """Niveau du noir (décalage ajouté à chaque pixel). Retourne la valeur appliquée, None si non réglable."""
        def faire():
            self.black_level = self._regler("BlackLevel", niveau)
        self._essayer(faire, "BlackLevel")
        return self.black_level

    # acquisition
    def start(self):
        """Démarre (ou redémarre après pause) l'acquisition."""
        if self.running:
            return
        for buf in self.ds.AnnouncedBuffers():
            self.ds.QueueBuffer(buf)
        self.nm.FindNode("TLParamsLocked").SetValue(1)
        self.ds.StartAcquisition()
        self.nm.FindNode("AcquisitionStart").Execute()
        self.nm.FindNode("AcquisitionStart").WaitUntilDone()
        self.running = True

    def pause(self):
        """Arrête l'acquisition sans fermer la caméra (on reprend avec start)."""
        if not self.running:
            return
        self.nm.FindNode("AcquisitionStop").Execute()
        self.ds.KillWait()
        self.ds.StopAcquisition(ids_peak.AcquisitionStopMode_Default)
        self.ds.Flush(ids_peak.DataStreamFlushMode_DiscardAll)
        self.nm.FindNode("TLParamsLocked").SetValue(0)
        self.running = False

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

    def take_photo(self, chemin=None):
        """Image suivante, enregistrée dans chemin si donné."""
        img = self.get_image()
        if chemin:
            cv2.imwrite(chemin, img)
        return img

    def close(self):
        """Arrête l'acquisition, libère les buffers et ferme IDS peak."""
        try:
            self.pause()
            for b in self.ds.AnnouncedBuffers():
                self.ds.RevokeBuffer(b)
        finally:
            ids_peak.Library.Close()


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
