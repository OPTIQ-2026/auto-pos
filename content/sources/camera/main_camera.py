import camera_to_shm_header as shm

import cv2
import numpy as np
from ids_peak import ids_peak, ids_peak_ipl_extension
from ids_peak_ipl import ids_peak_ipl


class Camera:
    """Caméra IDS pilotée avec la bibliothèque IDS peak.

    Attributes:
        exposure_ms: Temps d'exposition, en millisecondes.
        gain: Gain du capteur (1 = pas d'amplification).
        frame_rate: Nombre d'images par seconde.
        black_level: Niveau du noir : valeur ajoutée à tous les pixels.
        contrast: Contraste appliqué aux images (1 = image inchangée).
        width: Largeur des images, en pixels (connue après `connect`).
        height: Hauteur des images, en pixels (connue après `connect`).
        running: `True` pendant que la vidéo tourne.
    """
    

    def __init__(self, exposure_ms: float = 5.0, gain: float = 1.0, frame_rate: float = 10.0,
                 black_level: float = 0.0, contrast: float = 1.0) -> None:
        """Prépare la caméra sans s'y connecter.
 
        Les réglages sont appliqués au moment de [`connect`][camera.Camera.connect].
 
        Args:
            exposure_ms: Temps d'exposition, en millisecondes.
            gain: Gain (1 = pas d'amplification).
            frame_rate: Nombre d'images par seconde.
            black_level: Niveau du noir.
            contrast: Contraste (1 = image inchangée).
        """
        self.exposure_ms = exposure_ms
        self.gain = gain
        self.frame_rate = frame_rate
        self.black_level = black_level
        self.contrast = contrast
        self.width = 0
        self.height = 0
        self.running = False
        self._stream = None
        self.set_contrast(contrast)

    def connect(self) -> None:
        """Se connecte à la première caméra IDS branchée et applique les réglages.
 
        La caméra repart de ses réglages d'usine : ce qui a été modifié dans
        IDS peak Cockpit est oublié. IDS peak Cockpit doit être fermé.
        """
        ids_peak.Library.Initialize()
        devices = ids_peak.DeviceManager.Instance()
        devices.Update()
        self._device = devices.Devices()[0].OpenDevice(ids_peak.DeviceAccessType_Control)
        self._nodes = self._device.RemoteDevice().NodeMaps()[0]

        # Réglages par défaut
        self._nodes.FindNode("UserSetSelector").SetCurrentEntry("Default")
        self._nodes.FindNode("UserSetLoad").Execute()
        self._nodes.FindNode("UserSetLoad").WaitUntilDone()
        self._nodes.FindNode("GainSelector").SetCurrentEntry("AnalogAll")

        self.width = self._nodes.FindNode("Width").Value()
        self.height = self._nodes.FindNode("Height").Value()
        self.set_frame_rate(self.frame_rate)      #limite l'exposition pour le debut
        self.set_black_level(self.black_level)
        self.set_gain(self.gain)
        self.set_exposure(self.exposure_ms)
        self._converter = ids_peak_ipl.ImageConverter()

    def start(self) -> None:
        """Démarre la vidéo."""
        if self._stream is None:
            self._stream = self._device.DataStreams()[0].OpenDataStream()
            size = self._nodes.FindNode("PayloadSize").Value()
            for _ in range(self._stream.NumBuffersAnnouncedMinRequired()):
                self._stream.AllocAndAnnounceBuffer(size)
        for buffer in self._stream.AnnouncedBuffers():
            self._stream.QueueBuffer(buffer)
        self._nodes.FindNode("TLParamsLocked").SetValue(1)
        self._stream.StartAcquisition()
        self._nodes.FindNode("AcquisitionStart").Execute()
        self.running = True

    def pause(self) -> None:
        """Pause la vidéo (on redémarre avec `start`)."""
        self._nodes.FindNode("AcquisitionStop").Execute()
        self._stream.KillWait()
        self._stream.StopAcquisition(ids_peak.AcquisitionStopMode_Default)
        self._stream.Flush(ids_peak.DataStreamFlushMode_DiscardAll)
        self._nodes.FindNode("TLParamsLocked").SetValue(0)
        self.running = False

    def close(self) -> None:
        """Arrête la vidéo et déconnecte la caméra."""
        if self.running:
            self.pause()
        if self._stream is not None:
            for buffer in self._stream.AnnouncedBuffers():
                self._stream.RevokeBuffer(buffer)
            self._stream = None
        ids_peak.Library.Close()

    def get_frame(self) -> np.ndarray:
        """Renvoie la dernière image complète (tableau 2D de uint8)."""
        buffer = self._stream.WaitForFinishedBuffer(2000)
        image = ids_peak_ipl_extension.BufferToImage(buffer)
        image = self._converter.Convert(image, ids_peak_ipl.PixelFormatName_Mono8)
        array = image.get_numpy_2D().copy()         # copy: the buffer is reused
        self._stream.QueueBuffer(buffer)
        return self._contrast_table[array]

    def take_photo(self, filename: str | None = None) -> np.ndarray:
        """Renvoie la dernière image complète et l'enregistre si un nom de fichier est donné."""
        image = self.get_frame()
        if filename:
            cv2.imwrite(filename, image)
        return image

    def set_exposure(self, ms: float) -> float:
        """Règle le temps d'exposition en millisecondes. Retourne la valeur appliquée."""
        self.exposure_ms = self._set("ExposureTime", ms * 1000) / 1000   # camera works in µs
        return self.exposure_ms

    def set_gain(self, gain: float) -> float:
        """Règle le gain (1 = pas d'amplification). Retourne la valeur appliquée."""
        self.gain = self._set("Gain", gain)
        return self.gain

    def set_contrast(self, contrast: float) -> float:
        """Règle le facteur de contraste autour du gris moyen (1 = inchangé). Retourne la valeur appliquée."""
        self.contrast = max(contrast, 0.0)
        levels = (np.arange(256) - 127.5) * self.contrast + 127.5
        self._contrast_table = np.clip(levels, 0, 255).astype(np.uint8)
        return self.contrast

    def set_frame_rate(self, fps: float) -> float:
        """Règle le nombre d'images par seconde (limite l'exposition). Retourne la valeur appliquée."""
        self.frame_rate = self._set("AcquisitionFrameRate", fps)
        self.exposure_ms = self._nodes.FindNode("ExposureTime").Value() / 1000
        return self.frame_rate

    def set_black_level(self, level: float) -> float:
        """Règle le niveau de noir (offset ajouté à chaque pixel). Retourne la valeur appliquée."""
        self.black_level = self._set("BlackLevel", level)
        return self.black_level

    def _set(self, name: str, value: float) -> float:
        """Règle une variable de la caméra et retourne la valeur appliquée (dans les limites autorisées)."""
        node = self._nodes.FindNode(name)
        node.SetValue(min(max(value, node.Minimum()), node.Maximum()))
        return node.Value()
print("Lancement de la camera")
