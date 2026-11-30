"""
Tâche 1 — Acquisition live avec une caméra IDS (uEye CP) via IDS peak.
Installer : IDS peak (extended setup), puis
            pip install ids_peak ids_peak_ipl opencv-python numpy
Touches : '+' / '-' exposition, 'q' quitter.
"""
import numpy as np
import cv2
from ids_peak import ids_peak
from ids_peak_ipl import ids_peak_ipl
from ids_peak import ids_peak_ipl_extension


class CameraPeak:
    def __init__(self, index=0):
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


if __name__ == "__main__":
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