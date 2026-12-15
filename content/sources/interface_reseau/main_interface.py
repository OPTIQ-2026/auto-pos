import interface_to_shm_header as shm
import sys
from pathlib import Path

QUI = Path(__file__).resolve().parent                # Le dossier contenant ce fichier (interface)
sys.path.append(str(QUI.parent / "filtrage"))        # Le dossier contenant filtrage.py (qui contient la détection de la fibre)
sys.path.append(str(QUI.parent / "camera"))          # Le dossier contenant camera_connection.py (qui contient la caméra Peak)
sys.path.append(str(QUI.parent / "stepper"))         # Le dossier contenant stage.py

from filtrage import (FENETRE_SUIVI_BAS, UM_PAR_PIXEL, VIDEO, LecteurVideo, Suivi,
                      dessiner_vue, mesurer_image, ouvrir_source)

"""
Ce programme fournit une interface graphique pour le positionnement automatique d'une fibre optique à l'aide 
d'une caméra IDS et d'une platine Zaber, avec un centrage en boucle fermée. L'interface est construite avec NiceGUI.

La détection vient de filtrage.py, la caméra de camera_connection.py (CameraPeak, via filtrage.ouvrir_source).
Deux traitements au choix : Profil (filtrage.py) ou Réseau (programme reseau). En mode Réseau, "Mettre le cœur
à zéro" donne ensuite le déplacement du cœur par rapport à cette position.

Pour exécuter le programme, utilisez la commande suivante, depuis la racine du projet :

    python main.py camera filtrage reseau stepper interface_reseau

Ensuite, ouvrez votre navigateur et accédez à l'adresse suivante :
    http://localhost:8080
"""


import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path

# Les dossiers contenant filtrage.py / camera_connection.py
# Les chemins sont relatifs à ce fichier, e.g. "../filtrage".
EXTRA_FOLDERS = [
    # "../filtrage",
    # "../camera",
]

HERE = Path(__file__).resolve().parent
for _folder in EXTRA_FOLDERS:
    sys.path.append(str((HERE / _folder).resolve()))

import cv2
import numpy as np
from fastapi.responses import StreamingResponse
from nicegui import app, ui

import capture

from filtrage import (FENETRE_SUIVI_BAS, UM_PAR_PIXEL, VIDEO, LecteurVideo, Suivi,
                      dessiner_vue, mesurer_image, ouvrir_source)



class Stage:
    """ One Zaber stage (binary protocol). Les positions et déplacements sont en micromètres.
        Cette partie est le code minimal pour piloter la platine Zaber, sans interface graphique.
    """

    def __init__(self, port="COM6", axis=0, speed_mm_s=1.5,
                 min_um=1000, max_um=24000, max_step_um=100):
        
        from zaber_motion import Units
        from zaber_motion.binary import BinarySettings, Connection

        self.min_um, self.max_um, self.max_step_um = min_um, max_um, max_step_um
        self._um = Units.LENGTH_MICROMETRES
        self._conn = Connection.open_serial_port(port)


        devices = self._conn.detect_devices()
        if len(devices) <= axis:
            self._conn.close()
            raise RuntimeError(f"{len(devices)} stage(s) found, but axis={axis} was requested")
        
        self._dev = devices[axis]
        self._dev.settings.set(BinarySettings.TARGET_SPEED, speed_mm_s,
                               Units.VELOCITY_MILLIMETRES_PER_SECOND)

    def home(self):
        self._dev.home()                      # elle va à la fin du parcours afin de garder le chemin libre

    def move_abs(self, um):
        if not (self.min_um <= um <= self.max_um):
            raise ValueError(f"Hors limites ({self.min_um}..{self.max_um} µm)")
        self._dev.move_absolute(um, self._um)

    def move_rel(self, um):
        if abs(um) > self.max_step_um:
            raise ValueError(f"Pas trop grand (max {self.max_step_um} µm)")
        self.move_abs(self.position() + um)

    def position(self):
        return self._dev.get_position(self._um)

    def close(self):
        self._conn.close()


class FakeStage:
    """
    Une class d'un stage simulé, même interface que Stage.
    """
    reference_um = 12500.0                    # la position à laquelle la fibre simulée est centrée dans l'image

    def __init__(self, min_um=0.0, max_um=25000.0):
        self.min_um, self.max_um = min_um, max_um
        self._pos = self.reference_um

    def home(self):
        self._pos = self.min_um

    def move_abs(self, um):
        if not (self.min_um <= um <= self.max_um):
            raise ValueError(f"Hors limites ({self.min_um}..{self.max_um} µm)")
        self._pos = um

    def move_rel(self, um):
        self.move_abs(self._pos + um)

    def position(self):
        return self._pos

    def close(self):
        pass


class SimulatedCamera:
    """Wraps a video and shifts every frame vertically according to the (fake) stage position,
    so the whole closed loop can be tested without any hardware."""

    def __init__(self, source, stage, drift_um=30.0):
        self.source, self.stage, self.drift_um = source, stage, drift_um

    def start(self):
        self.source.start()

    def get_image(self):
        img = self.source.get_image()
        if img is None:
            return None
        shift_px = (self.stage.position() - self.stage.reference_um + self.drift_um) / UM_PAR_PIXEL
        M = np.float32([[1, 0, 0], [0, 1, shift_px]])
        return cv2.warpAffine(img, M, (img.shape[1], img.shape[0]),
                              borderMode=cv2.BORDER_REPLICATE)

    def revenir_au_debut(self):
        self.source.revenir_au_debut()

    def close(self):
        self.source.close()


class CameraShm:
    """Images publiées dans la SHM par le programme "camera" (l'interface n'ouvre pas la caméra)."""
    ATTENTE_S = 0.5
    REGLAGES = {"exposure": "exposure_ms", "gain": "gain", "frame_rate": "frame_rate", "black_level": "black_level"}

    def __init__(self):
        self.frame_id = -1

    def get_image(self):
        """Image suivante, ou None si le programme camera ne publie rien."""
        fin = time.time() + self.ATTENTE_S
        while time.time() < fin:
            if shm.get("frame_id") not in (-1, self.frame_id):
                frame = shm.get("camera_frame")
                self.frame_id = frame["frame_id"]
                return frame["image"]
            time.sleep(0.005)
        return None

    @staticmethod
    def _regler(nom, valeur):
        shm.set(nom, float(valeur))
        return float(valeur)

    def set_exposure(self, valeur):
        return self._regler("exposure_ms", valeur)

    def set_gain(self, valeur):
        return self._regler("gain", valeur)

    def set_frame_rate(self, valeur):
        return self._regler("frame_rate", valeur)

    def set_black_level(self, valeur):
        return self._regler("black_level", valeur)

    def close(self):
        pass


class StageShm:
    """Platine pilotée par le programme "stepper" : l'interface lui envoie commande_stepper."""

    @staticmethod
    def etat():
        """etat_asservissement publié par le stepper, {} s'il n'est pas lancé."""
        return shm.get("etat_asservissement") or {}

    def axe(self):
        """Axe qui déplace la fibre dans l'image ("y" tant que l'étalonnage n'est pas fait)."""
        return self.etat().get("axe") or "y"

    def position(self):
        positions = shm.get("current_position") if shm.get("connecte") else None
        return positions[self.axe()] if positions else float("nan")

    def commander(self, action, **parametres):
        if not shm.get("connecte"):
            raise RuntimeError("Platine non connectée : le programme stepper est-il lancé ?")
        shm.set("commande_stepper", {"id": time.time(), "action": action, "axe": self.axe(), **parametres})

    def home(self):
        self.commander("home")

    def move_abs(self, um):
        self.commander("goto", um=float(um))

    def move_rel(self, um):
        self.commander("jog", um=float(um))

    def close(self):
        pass


class NoSource:
    """Placeholder used when no camera or video can be opened: the GUI still starts (Image mode only)."""

    def start(self):
        pass

    def get_image(self):
        raise RuntimeError("No live source available")

    def close(self):
        pass


@dataclass
class State:
    status: str = "Stopped"
    error_um: float = float("nan")          # target centre minus image centre
    diameter_um: float = float("nan")
    core_um: float = float("nan")
    core_offset_um: float = float("nan")
    tilt_deg: float = float("nan")
    stage_um: float = float("nan")
    neural_y_px: float = float("nan")       # core height predicted by the neural network
    fibre_fiable: bool = True               # False: values shown but not used for the control
    coeur_fiable: bool = True


class FiberController:
    """Camera + stage + detection + closed-loop control. Contains nothing graphical."""
    CONTROL_DT = 0.3        # one correction every 0.3 s
    FRAME_DT = 0.03         # pause between frames
    NEURAL_MAX_LAG = 10     # oldest prediction shown in Live mode (frames)

    def __init__(self, camera, stage, kp=0.7, deadband_um=1.0, max_step_um=50):
        self.camera, self.stage = camera, stage
        self.kp, self.deadband, self.max_step = kp, deadband_um, max_step_um
        # below this step the tracking windows of filtrage.py still contain the fiber
        self.track_limit_um = 0.5 * FENETRE_SUIVI_BAS * UM_PAR_PIXEL

        self.mode = "Image" if isinstance(camera, NoSource) else "Live"   # "Live" or "Image"
        self.auto = False                   # automatic centering on/off
        self.movement_enabled = False       # autorisation générale des déplacements via l'interface
        self.target = "Fiber center"        # "Fiber center" or "Core center"
        self.direction = 1                  # +1: moving the stage by +x moves the fiber down in the image
        self.image = None                   # uploaded image (grayscale)
        self.state = State()
        self.latest_jpeg = self._placeholder("Starting...")

        self.suivi = Suivi()                # tracking memory of filtrage.py
        self._forget = False                # ask the loop to reset the tracking positions
        self._img_dirty = True              # draw the first frame (or the "Load an image" message)
        self._t_fin_mouvement = None        # last move seen in etat_stepper
        self._frame_id = -1
        self._first_neural_id = 0
        self._send_condition = threading.Condition()
        self._pending_frame = None
        self._send_error = None
        self.neural_zero_px = None          # reference in native image pixels
        self._neural_waiting = False        # Image mode: no prediction yet for this image
        self._last_control = 0.0
        self._prev_err = None
        self._worse = 0
        self._t0 = time.perf_counter()
        self._alive = True
        self._hw_lock = threading.Lock()    # camera and stage are never used by two threads at once

        if hasattr(self.camera, "start"):
            self.camera.start()
        self._sender = threading.Thread(target=self._send_loop, daemon=True)
        self._sender.start()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    # --- mode and image ---
    def set_mode(self, mode):
        """Returns False if the mode cannot be used (Live without a live source)."""
        if mode == "Live" and isinstance(self.camera, NoSource):
            return False
        if mode != self.mode:
            self.neural_zero_px = None
            self.reset_prediction()
        self.mode = mode
        self.stop()
        self._img_dirty = True
        self._forget = True
        return True

    def set_target(self, target):
        self.target = target
        self._img_dirty = True

    def redraw(self):
        self._img_dirty = True

    def reset_prediction(self):
        """Écarte les résultats de la source ou du mode précédent, même en transit."""
        with self._send_condition:
            self._first_neural_id = self._frame_id + 1
            self._pending_frame = None
        self.state.neural_y_px = float("nan")
        self._neural_waiting = False

    def tare_neural(self):
        """Use the last displayed valid core prediction as the displacement zero."""
        y = self.state.neural_y_px
        if not shm.get("predict_active") or not np.isfinite(y):
            return False
        self.neural_zero_px = float(y)
        self.redraw()
        return True

    def load_image_bytes(self, data):
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return False
        self.reset_prediction()
        self.image = img
        self._img_dirty = True
        return True

    # --- camera settings (exposure, gain, contrast, frame_rate, black_level) ---
    def has_camera_setting(self, name):
        return callable(getattr(self.camera, f"set_{name}", None))

    def set_camera(self, name, value):
        """Returns the value really applied by the camera, or None if not supported."""
        setter = getattr(self.camera, f"set_{name}", None)
        if setter is None:
            return None
        with self._hw_lock:
            return setter(value)

    # --- stage (may raise exceptions, handled by the caller) ---
    def jog(self, um):
        if not self.movement_enabled:
            raise RuntimeError("Les déplacements de la platine sont désactivés")
        with self._hw_lock:
            self.stage.move_rel(um)
        self._forget = True

    def move_abs(self, um):
        if not self.movement_enabled:
            raise RuntimeError("Les déplacements de la platine sont désactivés")
        with self._hw_lock:
            self.stage.move_abs(um)
        self._forget = True

    def home(self):
        if not self.movement_enabled:
            raise RuntimeError("Les déplacements de la platine sont désactivés")
        with self._hw_lock:
            self.stage.home()
        self._forget = True

    # --- automatic control ---
    def start(self):
        if isinstance(self.stage, StageShm):    # le stepper fait l'asservissement
            self.stage.commander("start")
            return
        if (self.mode == "Live" and self.movement_enabled
                and shm.get("traitement_profil_active") and not shm.get("predict_active")):
            self._prev_err, self._worse = None, 0
            self.auto = True

    def stop(self):
        self.auto = False
        if isinstance(self.stage, StageShm) and shm.get("connecte"):
            self.stage.commander("stop")

    def close(self):
        self.auto = False
        self._alive = False
        with self._send_condition:
            self._send_condition.notify()
        self._thread.join(timeout=3)
        self._sender.join(timeout=1)
        for device in (self.camera, self.stage):
            try:
                device.close()
            except Exception:
                pass

    # --- main loop ---
    def _loop(self):
        while self._alive:
            try:
                if self.mode == "Live":
                    self._live_step()
                    time.sleep(self.FRAME_DT)
                else:                       # Image mode: redraw only when needed
                    if self._img_dirty:
                        self._img_dirty = False
                        self._analyze_image()
                    elif self._neural_waiting:
                        self._publish_neural(self.image, None)
                    time.sleep(0.1)
            except Exception as ex:         # keep the loop alive, but stop the control
                self.auto = False
                self.state = State(status=f"Error: {ex}")
                time.sleep(0.5)

    def _grab(self):
        grab = getattr(self.camera, "get_image", None) or self.camera.get_frame
        img = grab()
        if img is None and hasattr(self.camera, "revenir_au_debut"):    # video ended: restart it
            self.camera.revenir_au_debut()
            img = grab()
        if img is None:
            raise RuntimeError("No image from the source")
        if img.ndim == 3:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return img

    def _send_image_to_shm(self, img):
        """Garde uniquement la trame la plus récente si l'écriture SHM prend du retard."""
        with self._send_condition:
            self._frame_id += 1
            self._pending_frame = {
                "frame_id": self._frame_id, "t_capture": time.time(), "image": img,
            }
            self._send_condition.notify()

    def _send_loop(self):
        """Une écriture bloquée ne doit pas figer la caméra ni le flux JPEG."""
        last_shape = None
        while self._alive:
            with self._send_condition:
                self._send_condition.wait_for(lambda: self._pending_frame is not None or not self._alive)
                if not self._alive:
                    return
                frame = self._pending_frame
                self._pending_frame = None

            try:
                shape = frame["image"].shape
                shm.set("camera_frame", frame)
                if frame["frame_id"] < self._first_neural_id or not self._alive:
                    continue
                if shape != last_shape:
                    shm.set("image_width", int(shape[1]))
                    shm.set("image_height", int(shape[0]))
                    last_shape = shape
                shm.set("is_image_ready", True)
                # Le réseau ne lit la trame qu'après publication de son numéro.
                shm.set("frame_id", frame["frame_id"])
                self._send_error = None
            except Exception as ex:
                self._send_error = (frame["frame_id"], str(ex))

    def _publish_neural(self, img, stage_um):
        """Affiche l'image avec la dernière prédiction du réseau (prediction_fibre)."""
        error = self._send_error
        if error is not None and error[0] >= self._first_neural_id:
            self._neural_waiting = error[0] < self._frame_id
            self._publish_raw(img, f"Envoi au réseau impossible : {error[1]}", stage_um)
            return

        max_lag = self.NEURAL_MAX_LAG if self.mode == "Live" else 0
        oldest = max(self._first_neural_id, self._frame_id - max_lag)
        try:
            prediction = shm.get("prediction_fibre")
            self._neural_waiting = (prediction is None
                                    or not oldest <= prediction["frame_id"] <= self._frame_id)
            if not self._neural_waiting and not prediction["error"]:
                y = prediction["fiber_center"]
                if not np.isfinite(y) or not 0 <= y < img.shape[0]:
                    raise ValueError("Position du cœur hors image ou non finie")
        except Exception as ex:
            self._neural_waiting = False
            self._publish_raw(img, f"Prédiction illisible : {ex}", stage_um)
            return

        y_px = float("nan")
        if self._neural_waiting:
            status = "En attente du réseau (est-il lancé ?)"
        elif prediction["error"]:
            status = f"Réseau : {prediction['error']}"
        else:
            y_px = prediction["fiber_center"]
            status = "Prédiction du réseau (prototype)"
        self._publish_raw(img, status, stage_um, y_px)

    def _live_step(self):
        etat = shm.get("etat_stepper")
        if etat and (etat["en_mouvement"] or etat["t_fin_mouvement"] != self._t_fin_mouvement):
            self._t_fin_mouvement = etat["t_fin_mouvement"]
            self._forget = True

        if self._forget:                    # the stage moved: look for the fiber everywhere
            self._forget = False
            self.suivi.y_haut = None
            self.suivi.y_bas = None
            self.suivi.y_coeur = (None, None)

        depuis_shm = isinstance(self.camera, CameraShm)
        with self._hw_lock:
            img = self.camera.get_image() if depuis_shm else self._grab()
            stage_um = self.stage.position()
        if img is None:
            self.latest_jpeg = self._placeholder("En attente de la camera")
            self.state = State(status="Pas d'image : le programme camera est-il lancé ?")
            return
        if depuis_shm:
            self._frame_id = self.camera.frame_id

        if bool(shm.get("predict_active")):
            try:
                if not depuis_shm:
                    self._send_image_to_shm(img)
            except Exception as ex:
                self._publish_raw(img, f"Envoi au réseau impossible : {ex}", stage_um)
                return
            self._publish_neural(img, stage_um)
            return
        if not bool(shm.get("traitement_profil_active")):
            self._publish_raw(img, "Traitement désactivé", stage_um)
            return

        try:
            m, I = mesurer_image(img, self.suivi, time.perf_counter() - self._t0)
        except Exception:
            self._publish_raw(img, "Detection failed", stage_um)
            return

        center, err = self._evaluate(m, img.shape[0])
        status = "Stopped"
        if center is None:
            status = "Detection unreliable"
        elif self.auto:
            status = self._control(err)
        self._publish(img, I, m, err, status, stage_um)

    def _evaluate(self, m, height):
        """Centre of the chosen target (px) and its error (µm) w.r.t. the image centre."""
        if self.target == "Core center":
            center = (m.y_coeur[0] + m.y_coeur[1]) / 2 if m.coeur_ok else None
        else:
            center = (m.y_haut + m.y_bas) / 2 if m.bas_ok else None
        if center is None:
            return None, float("nan")
        return center, (center - height / 2) * UM_PAR_PIXEL

    def _control(self, err):
        """One control iteration. Returns the status text."""
        if not self.movement_enabled:
            self.auto = False
            return "Stopped: stage movement disabled"
        if abs(err) <= self.deadband:
            self._worse, self._prev_err = 0, None
            return "Centered"
        if time.time() - self._last_control < self.CONTROL_DT:
            return "Centering"
        self._last_control = time.time()

        # safety: if the error keeps growing, the correction sign is probably wrong
        if self._prev_err is not None and abs(err) > abs(self._prev_err) + self.deadband:
            self._worse += 1
        else:
            self._worse = 0
        self._prev_err = err
        if self._worse >= 3:
            self.auto = False
            return "Stopped: error is growing, try inverting the correction sign"

        step = float(np.clip(-self.direction * self.kp * err, -self.max_step, self.max_step))
        try:
            with self._hw_lock:
                if not self.auto or not self.movement_enabled or self.mode != "Live":
                    return "Stopped"
                self.stage.move_rel(step)
        except Exception as ex:
            self.auto = False
            return f"Stopped: {ex}"
        if abs(step) > self.track_limit_um:
            self._forget = True
        return "Centering"

    def _analyze_image(self):
        self._neural_waiting = False
        if self.image is None:
            self.latest_jpeg = self._placeholder("Load an image")
            self.state = State(status="No image loaded")
            return
        if bool(shm.get("predict_active")):
            if shm.get("camera_running"):     # les deux images se mélangeraient dans la SHM
                self._publish_raw(self.image, "Réseau sur une image : arrêter d'abord le programme camera", None)
                return
            try:
                self._send_image_to_shm(self.image)
            except Exception as ex:
                self._publish_raw(self.image, f"Envoi au réseau impossible : {ex}", None)
                return
            self._publish_neural(self.image, None)
            return
        if not bool(shm.get("traitement_profil_active")):
            self._publish_raw(self.image, "Traitement désactivé", None)
            return
        try:
            m, I = mesurer_image(self.image, Suivi(), 0.0)    # fresh tracking memory
        except Exception:
            self._publish_raw(self.image, "Detection failed", None)
            return
        center, err = self._evaluate(m, self.image.shape[0])
        status = "Image analysed" if center is not None else "Detection unreliable"
        self._publish(self.image, I, m, err, status, None)

    def _publish(self, img, I, m, err, status, stage_um):
        """Update the measurements and the JPEG (image + profile + detected lines)."""
        vue = dessiner_vue(img, I, m)                   # half-size view built by filtrage.py
        H, W = img.shape[:2]
        ref = int(H / 2 * 0.5)                          # reference line = image centre
        cv2.line(vue, (0, ref), (int(W * 0.5), ref), (255, 150, 0), 1)
        ok, buf = cv2.imencode(".jpg", vue)
        # affichage seulement : mêmes valeurs sans les seuils de fiabilité
        brut = replace(m, haut_ok=True, bas_ok=True, coeur_ok=True)
        self.state = State(
            status=status,
            error_um=self._evaluate(brut, H)[1],
            fibre_fiable=m.bas_ok,
            coeur_fiable=m.coeur_ok,
            diameter_um=brut.diametre_px * UM_PAR_PIXEL,
            core_um=brut.coeur_px * UM_PAR_PIXEL,
            core_offset_um=brut.decentrage_px * UM_PAR_PIXEL,
            tilt_deg=float(np.degrees(np.arctan(m.pente))),
            stage_um=float("nan") if stage_um is None else stage_um,
        )
        if ok:
            self.latest_jpeg = buf.tobytes()

    def _publish_raw(self, img, status, stage_um, neural_y_px=float("nan")):
        """Raw image only, with the line predicted by the neural network if there is one."""
        vue = cv2.resize(img, None, fx=0.5, fy=0.5)
        is_neural = bool(shm.get("predict_active"))
        zero = self.neural_zero_px if is_neural else None
        has_prediction = np.isfinite(neural_y_px)
        if zero is not None or has_prediction:
            vue = cv2.cvtColor(vue, cv2.COLOR_GRAY2BGR)
        if zero is not None:
            y0 = int(round(zero * 0.5))
            for x in range(0, vue.shape[1], 24):
                cv2.line(vue, (x, y0), (min(x + 12, vue.shape[1] - 1), y0), (0, 255, 255), 1)
        if has_prediction:
            y = int(round(neural_y_px * 0.5))
            cv2.line(vue, (0, y), (vue.shape[1], y), (255, 0, 255), 2)
        ok, buf = cv2.imencode(".jpg", vue)
        self.state = State(status=status,
                           stage_um=float("nan") if stage_um is None else stage_um,
                           neural_y_px=neural_y_px)
        if ok:
            self.latest_jpeg = buf.tobytes()

    @staticmethod
    def _placeholder(text):
        img = np.zeros((480, 640, 3), np.uint8)
        cv2.putText(img, text, (150, 245), cv2.FONT_HERSHEY_SIMPLEX, 1, (200, 200, 200), 2)
        return cv2.imencode(".jpg", img)[1].tobytes()


# ===============================================================
# La partie graphique : tout ce qui concerne l'interface est dans cette classe
# ===============================================================

class FiberGUI:
    # key (camera.set_<key>), title, unit, min, max, step, initial value
    CAMERA_SETTINGS = [
        ("exposure", "Exposure", "ms", 0.1, 50, 0.1, 10.0),
        ("gain", "Gain", "", 1, 10, 0.1, 1.0),
        ("contrast", "Contrast", "", 0.1, 3, 0.05, 1.0),
        ("frame_rate", "Frame rate", "fps", 1, 60, 1, 30),
        ("black_level", "Black level", "", 0, 100, 1, 0),
    ]

    def __init__(self, controller):
        self.ctrl = controller
        self.err_hist = deque(maxlen=150)       # about 30 s at 0.2 s
        self.stage_hist = deque(maxlen=150)
        self.cam_meta, self.cam_labels, self.cam_sliders = {}, {}, {}
        self.build()

    # --- /video address: the browser reads the JPEG stream from here ---
    @staticmethod
    def register_video_route(controller):
        @app.get("/video")
        def video():
            def frames():
                previous = None
                while True:
                    jpeg = controller.latest_jpeg
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                           + jpeg + b"\r\n")
                    # Une image fixe demande moins de bande passante que le direct.
                    time.sleep(0.2 if controller.mode == "Image" and jpeg is previous else 0.03)
                    previous = jpeg

            return StreamingResponse(
                frames(), media_type="multipart/x-mixed-replace; boundary=frame"
            )

    # --- page layout ---
    def build(self):
        # Header
        with ui.row().classes("w-full items-center justify-between mb-4"):
            with ui.column().classes("gap-0"):
                ui.label("Fiber auto-positioning").classes("text-h5 font-bold")
                ui.label("Camera acquisition, fiber analysis and positioning").classes(
                    "text-sm text-grey-7"
                )

            self.header_status = ui.label("Starting...").classes(
                "text-sm font-semibold"
            )

        # Three-panel layout inspired by the Camera Interface reference.
        # The existing controller and all its callbacks remain unchanged.
        with ui.element("div").classes("fiber-layout"):

            # ----------------------------------------------------------------
            # Panel sur la gauche: acquisition et paramètre de la caméra
            #  ----------------------------------------------------------------
            with ui.column().classes("w-full min-w-0 gap-4"):

                # Cette partie est visible même si la caméra n'est pas disponible (mode Image)
                with ui.card().classes("w-full"):
                    ui.label("Acquisition").classes("text-lg font-semibold")

                    self.mode_toggle = ui.toggle(
                        ["Live", "Image"],
                        value=self.ctrl.mode,
                        on_change=self.on_mode,
                    ).classes("w-full")

                    ui.upload(
                        label="Load image",
                        auto_upload=True,
                        on_upload=self.on_upload,
                    ).props("accept=image/*").classes("w-full")

                capture.carte(self.ctrl.enregistreur)

                # Les différents réglages de la caméra sont visibles seulement si la caméra est disponible (mode Live)
                # Le gain, l'exposition, le contraste, la fréquence d'acquisition et le niveau noir sont réglables.
                
                with ui.card().classes("w-full"):
                    ui.label("Camera settings").classes("text-lg font-semibold")

                    for key, title, unit, lo, hi, step, init in self.CAMERA_SETTINGS:
                        self.cam_meta[key] = (title, unit)
                        self.cam_labels[key] = ui.label(
                            f"{title}: {init} {unit}".strip()
                        ).classes("text-sm")

                        self.cam_sliders[key] = ui.number(
                            min=lo,
                            max=hi,
                            step=step,
                            value=init,
                            on_change=lambda e, k=key: self.on_camera_setting(k, e.value),
                        ).classes("w-full")

                with ui.card().classes("w-full"):
                    ui.label("Calibration").classes("text-lg font-semibold")
                    ui.label(
                        f"Image scale: {UM_PAR_PIXEL:.4f} µm/px"
                    ).classes("text-sm text-grey-7")

            # ----------------------------------------------------------------
            # Panel du centre: image en direct, mesures et graphique
            # ----------------------------------------------------------------

            with ui.column().classes("w-full min-w-0 gap-4"):

                with ui.card().classes("w-full"):
                    with ui.row().classes("w-full items-center justify-between"):
                        ui.label("Live view").classes("text-lg font-semibold")
                        ui.label("Camera preview").classes("text-sm text-grey-7")

                    ui.html(
                        '<img src="/video" '
                        'style="display:block;width:100%;max-height:620px;'
                        'object-fit:contain;background:#0f172a;border-radius:10px;">',
                        sanitize=False,
                    ).classes("w-full")

                with ui.card().classes("w-full"):
                    ui.label("Measurements").classes("text-lg font-semibold")

                    self.lbl_status = ui.label("Status: Starting...")
                    self.lbl_error = ui.label()
                    self.lbl_stats = ui.label()

                    with ui.card().classes("w-full bg-blue-1"):
                        ui.label("Décalage de la fibre (envoyé au stepper)").classes("text-xs text-grey-7")
                        self.lbl_decalage = ui.label("—").classes("font-semibold")

                    with ui.grid(columns=2).classes("w-full gap-2"):

                        with ui.card().classes("bg-grey-2"):

                            ui.label("Diamètre de la fibre").classes("text-xs text-grey-7")
                            self.lbl_diameter = ui.label("—").classes("font-semibold")

                        with ui.card().classes("bg-grey-2"):
                            ui.label("Distance du cœur").classes("text-xs text-grey-7")
                            self.lbl_core = ui.label("—").classes("font-semibold")

                        with ui.card().classes("bg-grey-2"):
                            ui.label("Décalage du cœur").classes("text-xs text-grey-7")
                            self.lbl_offset = ui.label("—").classes("font-semibold")

                        with ui.card().classes("bg-grey-2"):
                            ui.label("Inclinaison").classes("text-xs text-grey-7")
                            self.lbl_tilt = ui.label("—").classes("font-semibold")

                with ui.card().classes("w-full"):
                    ui.label("Historique des positions").classes("text-lg font-semibold")
                    self.plot = ui.echart({
                        "legend": {"data": ["Error (µm)", "Stage (µm)"]},
                        "xAxis": {"type": "category", "show": False, "data": []},
                        "yAxis": [
                            {"type": "value", "name": "Error (µm)"},
                            {"type": "value", "name": "Stage (µm)", "scale": True},
                        ],
                        "series": [
                            {
                                "name": "Error (µm)",
                                "type": "line",
                                "yAxisIndex": 0,
                                "showSymbol": False,
                                "data": [],
                                "markLine": {
                                    "silent": True,
                                    "symbol": "none",
                                    "data": [
                                        {"yAxis": self.ctrl.deadband},
                                        {"yAxis": -self.ctrl.deadband},
                                    ],
                                },
                            },
                            {
                                "name": "Stage (µm)",
                                "type": "line",
                                "yAxisIndex": 1,
                                "showSymbol": False,
                                "data": [],
                            },
                        ],
                        "animation": False,
                    }).classes("w-full h-64")

            # ----------------------------------------------------------------------------------
            # Panel de droite : section de contrôle du stage et de l'asservissement automatique
            # ----------------------------------------------------------------------------------

            #Afin d'assurer un controle efficace du stage et de l'asservissement automatique, 
            #cette section fournit des commandes pour ajuster la position du stage, définir les paramètres de l'asservissement
            #et visualiser l'état actuel du système. Le pas de déplacement est effectué en live pour l'utilisation manuelle,
            #en arrêtant l'asservissement automatique selon le besoin.

            with ui.column().classes("w-full min-w-0 gap-4"):

                with ui.card().classes("w-full"):
                    ui.label("Contrôle du stage").classes("text-lg font-semibold")

                    self.stage_enable = ui.switch(
                        "Autoriser les déplacements de la platine",
                        value=bool(shm.get("platine_active")),
                        on_change=self.on_stage_enable,
                    )
                    self.ctrl.movement_enabled = bool(self.stage_enable.value)

                    self.step = ui.select(
                        [1, 5, 10, 50, 100],
                        value=10,
                        label="Step (µm)",
                    ).classes("w-full")

                    with ui.row().classes("w-full justify-center"):

                        self.btn_minus = ui.button(
                            "−", on_click=lambda: self.on_jog(-1)
                        ).props("outline").classes("w-16")

                        self.btn_plus = ui.button(
                            "+", on_click=lambda: self.on_jog(+1)
                        ).props("outline").classes("w-16")

                    self.goto = ui.number(
                        "Position (µm)",
                        value=None if isinstance(self.ctrl.stage, StageShm) else 12500,
                        format="%.1f",
                    ).classes("w-full")

                    with ui.row().classes("w-full"):
                        self.btn_go = ui.button(
                            "Go", on_click=self.on_goto
                        ).classes("flex-grow")
                        self.btn_home = ui.button(
                            "Home", on_click=self.on_home
                        ).props("outline").classes("flex-grow")

                    self.lbl_stage = ui.label("Stage: —").classes("text-sm")

                with ui.card().classes("w-full"):
                    ui.label("Mode de traitement").classes("text-lg font-semibold")

                    profile_active = bool(shm.get("traitement_profil_active"))
                    neural_active = bool(shm.get("predict_active"))
                    if profile_active and neural_active:
                        # En cas d'état incohérent au démarrage, priorité au mode profil.
                        neural_active = False
                        shm.set("predict_active", False)
                    self.mode_traitement = ui.toggle(
                        ["Profil", "Réseau", "Aucun"],
                        value="Profil" if profile_active else ("Réseau" if neural_active else "Aucun"),
                        on_change=self.on_mode_traitement,
                    ).props("dense no-caps")
                    self.lbl_neural = ui.label().classes("text-sm")
                    self.btn_tare = ui.button("Mettre le cœur à zéro", on_click=self.on_neural_tare)
                    self.btn_tare.disable()
                    self.lbl_delta_neural = ui.label("Déplacement du cœur : —").classes("text-sm")

                with ui.card().classes("w-full"):
                    ui.label("Asservissement automatique").classes("text-lg font-semibold")

                    self.target_toggle = ui.toggle(
                        ["Centre de la fibre", "Centre du cœur"],
                        value="Centre de la fibre",
                        on_change=self.on_target,
                    ).classes("w-full")

                    self.invert = ui.checkbox(
                        "Inverser le sens de la correction",
                        on_change=self.on_invert,
                    )

                    with ui.row().classes("w-full"):
                        self.btn_start = ui.button(
                            "Start", on_click=lambda: self._safe(self.ctrl.start), color="positive"
                        ).classes("flex-grow")
                        self.btn_stop = ui.button(
                            "Stop", on_click=lambda: self._safe(self.ctrl.stop), color="negative"
                        ).classes("flex-grow")

                    self.lbl_stepper = ui.label().classes("text-sm")
                    if isinstance(self.ctrl.stage, StageShm):   # le stepper trouve le sens et vise la fibre
                        self.target_toggle.set_enabled(False)
                        self.invert.set_enabled(False)

        # Keep the three columns usable on smaller windows.
        ui.add_head_html("""
        <style>
            .fiber-layout {
                display: grid;
                grid-template-columns: minmax(230px, 280px)
                                       minmax(420px, 1fr)
                                       minmax(220px, 260px);
                gap: 16px;
                width: 100%;
                align-items: start;
            }
            .fiber-layout > * { min-width: 0; }
            @media (max-width: 1100px) {
                .fiber-layout {
                    grid-template-columns: minmax(220px, 1fr) minmax(0, 2fr);
                }
            }
            @media (max-width: 750px) {
                .fiber-layout { grid-template-columns: minmax(0, 1fr); }
            }
        </style>
        """)

        self.refresh()
        ui.timer(0.2, self.refresh)
        ui.timer(0.5, self.update_plot)

    # --- callbacks: mode and image ---
    def on_mode(self, e):
        if not self.ctrl.set_mode(e.value):             # Live is not possible without a live source
            ui.notify("No live source available", type="warning")
            self.mode_toggle.value = "Image"
            return
        self.err_hist.clear()
        self.stage_hist.clear()
        self.refresh()

    async def on_upload(self, e):
        if hasattr(e, "file"):                  # recent NiceGUI
            data = await e.file.read()
        else:                                   # older NiceGUI
            data = e.content.read()
        if self.ctrl.load_image_bytes(data):
            self.btn_tare.disable()
            self.mode_toggle.value = "Image"
        else:
            ui.notify("Cannot read this image", type="negative")

    # --- callbacks: camera ---
    def on_camera_setting(self, key, value):
        applied = self.ctrl.set_camera(key, value)      # the camera may clamp the value
        if applied is not None:
            title, unit = self.cam_meta[key]
            self.cam_labels[key].text = f"{title}: {applied:.2f} {unit}".strip()

    # --- callbacks: SHM / autorisations ---
    def on_stage_enable(self, e):
        enabled = bool(e.value)
        self.ctrl.movement_enabled = enabled
        shm.set("platine_active", enabled)
        if not enabled:
            self.ctrl.stop()
        self.refresh()

    def on_neural_tare(self):
        if not self.ctrl.tare_neural():
            ui.notify("Attends une prédiction valide pour faire le zéro.", type="warning")
        self.refresh()

    def on_mode_traitement(self, e):
        if not isinstance(self.ctrl.stage, StageShm):   # le stepper ne dépend pas de ce choix
            self.ctrl.stop()
        shm.set("traitement_profil_active", False)
        shm.set("predict_active", False)
        self.ctrl.reset_prediction()
        if e.value == "Profil":
            shm.set("traitement_profil_active", True)
        elif e.value == "Réseau":
            shm.set("predict_active", True)
        self.ctrl.redraw()
        self.refresh()

    # --- callbacks: stage ---
    def on_jog(self, direction):
        self._safe(self.ctrl.jog, direction * self.step.value)

    def on_goto(self):
        if not self.ctrl.movement_enabled:
            ui.notify("Activez d'abord les déplacements de la platine", type="warning")
            return
        if self.goto.value is None:
            ui.notify("Entrez d'abord une position", type="warning")
            return
        # L'interface travaille en µm ; les coordonnées de la platine dans le SHM sont en mm.
        shm.set("CIBLE_Y", float(self.goto.value) / 1000.0)
        self._safe(self.ctrl.move_abs, self.goto.value)

    def on_home(self):
        self._safe(self.ctrl.home)

    @staticmethod
    def _safe(action, *args):
        try:
            action(*args)
        except Exception as ex:
            ui.notify(str(ex), type="negative")

    # --- callbacks: control options ---
    def on_target(self, e):
        self.ctrl.set_target("Core center" if e.value == "Centre du cœur" else "Fiber center")

    def on_invert(self, e):
        self.ctrl.direction = -1 if e.value else 1

    # --- periodic updates ---
    @staticmethod
    def _fmt(value, spec, unit=""):
        if value is None or np.isnan(value):
            return "—"
        return f"{value:{spec}} {unit}".strip()

    def _mesure(self, value, spec, unit, fiable):
        texte = self._fmt(value, spec, unit)
        return texte if fiable or texte == "—" else f"{texte} (peu fiable)"

    @staticmethod
    def _texte_decalage():
        """Texte du décalage calculé par le filtrage (decalage, en mm dans la SHM)."""
        t = shm.get("t_decalage")
        if t is None or time.time() - t > 2:
            return "— (pas de mesure : camera et filtrage sont-ils lancés ?)"
        decalage = shm.get("decalage")
        if decalage is None:
            return "— (fibre non visible ou platine en mouvement)"
        sens = "trop basse" if decalage > 0 else "trop haute"
        return f"{decalage * 1000:+.2f} µm (fibre {sens})"

    def refresh(self):
        s = self.ctrl.state
        live = self.ctrl.mode == "Live"
        auto = self.ctrl.auto
        stepper = isinstance(self.ctrl.stage, StageShm)
        if stepper:
            etat = self.ctrl.stage.etat()
            auto = bool(etat.get("actif"))
            self.lbl_stepper.text = f"Stepper : {etat.get('message', 'non lancé')}"
        if isinstance(self.ctrl.camera, CameraShm) and shm.get("camera_running"):
            for key, nom in self.ctrl.camera.REGLAGES.items():
                title, unit = self.cam_meta[key]
                self.cam_labels[key].text = f"{title}: {shm.get(nom):.2f} {unit}".strip()

        # camera and stage controls only in Live mode; manual stage moves not during automatic control
        for key, slider in self.cam_sliders.items():
            slider.set_enabled(live and self.ctrl.has_camera_setting(key))
        self.btn_start.set_enabled(
            live and self.ctrl.movement_enabled and (stepper or self.mode_traitement.value == "Profil")
        )
        self.btn_stop.set_enabled(live and self.ctrl.movement_enabled)
        self.step.set_enabled(live and self.ctrl.movement_enabled and not auto)
        for el in (self.btn_minus, self.btn_plus, self.btn_go, self.btn_home, self.goto):
            el.set_enabled(live and self.ctrl.movement_enabled and not auto)

        self.header_status.text = "Asservissement actif" if auto else "Asservissement arrêté"
        fibre_ok, coeur_ok = s.fibre_fiable, s.coeur_fiable
        self.lbl_status.text = f"Status: {s.status}"
        self.lbl_error.text = f"Error: {self._mesure(s.error_um, '+.2f', 'µm', fibre_ok)}"
        self.lbl_decalage.text = self._texte_decalage()
        self.lbl_diameter.text = f"Fiber diameter: {self._mesure(s.diameter_um, '.1f', 'µm', fibre_ok)}"
        self.lbl_core.text = f"Core lines distance: {self._mesure(s.core_um, '.1f', 'µm', coeur_ok)}"
        self.lbl_offset.text = f"Core offset: {self._mesure(s.core_offset_um, '+.2f', 'µm', fibre_ok and coeur_ok)}"
        self.lbl_tilt.text = f"Tilt: {self._fmt(s.tilt_deg, '+.2f', '°')}"
        self.lbl_stage.text = f"Stage: {self._fmt(s.stage_um, '.1f', 'µm')}"
        self.lbl_neural.text = f"Cœur prédit : y = {self._fmt(s.neural_y_px, '.1f', 'px')}"
        valide = (self.mode_traitement.value == "Réseau") and np.isfinite(s.neural_y_px)
        zero = self.ctrl.neural_zero_px
        self.btn_tare.set_enabled(bool(valide))
        self.lbl_delta_neural.text = (
            f"Déplacement du cœur : {s.neural_y_px - zero:+.1f} px"
            if valide and zero is not None else "Déplacement du cœur : —"
        )
        if not stepper and s.stage_um is not None and not np.isnan(s.stage_um):
            # POS_y est exprimée en mm dans la configuration SHM.
            shm.set("POS_y", float(s.stage_um) / 1000.0)

        if live:
            err = None if np.isnan(s.error_um) or not fibre_ok else round(s.error_um, 2)
            stg = None if np.isnan(s.stage_um) else round(s.stage_um, 2)
            self.err_hist.append(err)
            self.stage_hist.append(stg)
            last = [v for v in list(self.err_hist)[-25:] if v is not None]     # last ~5 s
            self.lbl_stats.text = (f"Error, last 5 s: {np.mean(last):+.2f} ± {np.std(last):.2f} µm"
                                   if last else "")
        else:
            self.lbl_stats.text = ""

    def update_plot(self):
        self.plot.options["xAxis"]["data"] = list(range(len(self.err_hist)))
        self.plot.options["series"][0]["data"] = list(self.err_hist)
        self.plot.options["series"][1]["data"] = list(self.stage_hist)
        self.plot.update()

    @classmethod
    def run(cls, controller, port=8080):
        """Une seule caméra et un seul contrôleur, même si la page est ouverte plusieurs fois."""
        cls.register_video_route(controller)
        controller.enregistreur = capture.Enregistreur(controller)
        app.on_shutdown(controller.enregistreur.arreter)
        app.on_shutdown(controller.close)       # release camera and stage when the app stops
        ui.run(lambda: cls(controller), port=port, title="Fiber auto-positioning", reload=False)


# ===============================================================
# Configuration et démarrage
# ===============================================================
if __name__ in {"__main__", "__mp_main__"}:
    # Live source:
    #   "shm":      Images du programme camera, platine du programme stepper (lancement par main.py)
    #   "filtrage": Il utilise les paramètres de vidéo de filtrage.py (None = caméra IDS)
    #   "camera":   Caméra IDS
    #   "video":    TEST_VIDEO
    #   "none":     Pas de source en direct, mode image uniquement
    SOURCE = "shm"
    TEST_VIDEO = "test-video-1.avi"   # utilisé uniquement avec SOURCE = "video"
    USE_STAGE = False                 # True: real Zaber stage, False: simulated stage
    STAGE_PORT = "COM6"               # on Linux: "/dev/ttyUSB0"
    STAGE_AXIS = 0                    # 0 or 1: the stage that moves the fiber vertically in the image

    def open_source():
        try:
            if SOURCE == "shm":
                return CameraShm()
            if SOURCE == "camera":
                return ouvrir_source(None)
            if SOURCE == "video":
                return ouvrir_source(TEST_VIDEO)
            if SOURCE == "none":
                return NoSource()
            return ouvrir_source(VIDEO)
        except Exception as ex:
            print(f"Cannot open the live source ({ex}). Starting in Image mode only.")
            return NoSource()

    if SOURCE == "shm":
        stage = StageShm()
    else:
        stage = Stage(STAGE_PORT, axis=STAGE_AXIS) if USE_STAGE else FakeStage()
    camera = open_source()
    if isinstance(camera, LecteurVideo) and not USE_STAGE:
        camera = SimulatedCamera(camera, stage)     # the video follows the simulated stage

    FiberGUI.run(FiberController(camera, stage))