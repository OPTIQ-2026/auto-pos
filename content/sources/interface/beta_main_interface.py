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
Pour exécuter le programme, utilisez la commande suivante :

    python main_interface_shm.py

Ensuite, ouvrez votre navigateur et accédez à l'adresse suivante :
    http://localhost:8080
"""


import threading
import time
from collections import deque
from dataclasses import dataclass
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

#-----------------------------------------------------------------------------
# Modification de fonctions avant FiberController
#-----------------------------------------------------------------------------
STAGE_AXIS = "y"


def read(name, default=None):
    """Lit une variable SHM sans interrompre l'interface si elle n'existe pas encore."""
    try:
        value = shm.get(name)
    except Exception:
        return default

    return default if value is None else value


def is_number(x):
    return isinstance(x, (int, float)) and x == x


def contrast(img, factor):
    """Contraste appliqué uniquement à l'affichage."""
    if factor == 1:
        return img

    levels = (np.arange(256) - 127.5) * max(factor, 0.0) + 127.5
    return np.clip(levels, 0, 255).astype(np.uint8)[img]


def mesure_from_shm(m, t):
    """Reconstruit un objet Mesure à partir des données SHM."""
    nan = float("nan")

    return Mesure(
        t=t,
        pente=m["pente"] if is_number(m["pente"]) else 0.0,
        y_haut=m["y_haut_px"],
        c_haut=0.0,
        haut_ok=m["haut_ok"],
        y_bas=m["y_bas_px"],
        c_bas=0.0,
        bas_ok=m["diametre_ok"],
        y_coeur=(
            m.get("y_coeur_haut_px", nan),
            m.get("y_coeur_bas_px", nan),
        ),
        c_coeur=0.0,
        coeur_ok=m["coeur_ok"],
    )


#------------------------------------------------------------------------------

class FiberController:
    """Interface entre la GUI et les programmes communiquant par SHM."""

    FRAME_DT = 0.05

    def __init__(self):
        self.mode = "Live"
        self.target = "Fiber center"
        self.contrast = 1.0

        self.image = None
        self.state = State()
        self.latest_jpeg = self._placeholder("Waiting for the camera...")

        self.loop = {}
        self.camera = {}

        self._img_dirty = True
        self._t0 = time.time()
        self._ids = deque(maxlen=30)

        self._alive = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    # ---------------------------------------------------------
    # MODE ET IMAGE
    # ---------------------------------------------------------

    def set_mode(self, mode):
        self.mode = mode
        self._img_dirty = True
        return True

    def set_target(self, target):
        self.target = target

        valeur = (
            "y_coeur_centre_px"
            if target in ("Centre du cœur", "Core center")
            else "y_centre_px"
        )

        self.send("grandeur", valeur=valeur)

    def load_image_bytes(self, data):
        img = cv2.imdecode(
            np.frombuffer(data, np.uint8),
            cv2.IMREAD_GRAYSCALE
        )

        if img is None:
            return False

        self.image = img
        self._img_dirty = True
        return True

    # ---------------------------------------------------------
    # COMMUNICATION SHM
    # ---------------------------------------------------------

    def send(self, action, **parameters):
        """Envoie une nouvelle commande au programme stepper."""

        previous = read("commande_stepper", {"id": 0})

        if not isinstance(previous, dict):
            previous = {"id": 0}

        shm.set(
            "commande_stepper",
            {
                "id": previous.get("id", 0) + 1,
                "action": action,
                **parameters
            }
        )

    @property
    def axis(self):
        return self.loop.get("axe") or STAGE_AXIS

    @property
    def auto(self):
        return bool(self.loop.get("actif"))

    @property
    def stepper_running(self):
        return bool(self.loop)

    @property
    def deadband(self):
        return self.loop.get("zone_morte_um", 1.0)

    # ---------------------------------------------------------
    # CAMERA
    # ---------------------------------------------------------

    @property
    def camera_running(self):
        return is_number(self.state.camera_fps) and self.state.camera_fps > 0

    def has_camera_setting(self, name):
        return name == "contrast" or self.camera_running

    def set_camera(self, name, value):
        """Envoie les réglages à la caméra via SHM."""

        if name == "contrast":
            self.contrast = value
            return value

        previous = read("reglages_camera", {"id": 0})

        if not isinstance(previous, dict):
            previous = {"id": 0}

        shm.set(
            "reglages_camera",
            {
                "id": previous.get("id", 0) + 1,
                name: value
            }
        )

        return value

    # ---------------------------------------------------------
    # STAGE
    # ---------------------------------------------------------

    def jog(self, um):
        self.send("jog", axe=self.axis, um=um)

    def move_abs(self, um):
        self.send("goto", axe=self.axis, um=um)

    def home(self):
        self.send("home", axe=self.axis)

    # ---------------------------------------------------------
    # ASSERVISSEMENT
    # ---------------------------------------------------------

    def start(self):
        if self.mode == "Live":
            self.send("start")

    def stop(self):
        self.send("stop")

    def close(self):
        self._alive = False
        self._thread.join(timeout=3)

    # ---------------------------------------------------------
    # BOUCLE PRINCIPALE
    # ---------------------------------------------------------

    def _loop(self):
        last_id = None

        while self._alive:
            try:
                self.loop = read("etat_asservissement", {})

                if self.mode == "Live":

                    frame_id = read("frame_id", -1)

                    self._count(frame_id)

                    if frame_id != last_id and frame_id >= 0:
                        last_id = frame_id
                        self._live_step()

                    elif frame_id < 0:
                        self.state = State(
                            status="Waiting for the camera..."
                        )
                        self.latest_jpeg = self._placeholder(
                            "Waiting for the camera..."
                        )

                    time.sleep(self.FRAME_DT)

                else:
                    if self._img_dirty:
                        self._img_dirty = False
                        self._analyze_image()

                    time.sleep(0.1)

            except Exception as ex:
                self.state = State(status=f"Error: {ex}")
                time.sleep(0.5)

    # ---------------------------------------------------------
    # FREQUENCE CAMERA
    # ---------------------------------------------------------

    def _count(self, frame_id):
        now = time.time()

        if frame_id >= 0 and (
            not self._ids or self._ids[-1][1] != frame_id
        ):
            self._ids.append((now, frame_id))

        while self._ids and now - self._ids[0][0] > 3:
            self._ids.popleft()

    def _fps(self):
        if len(self._ids) < 2:
            return float("nan")

        (t0, i0), (t1, i1) = self._ids[0], self._ids[-1]

        return (i1 - i0) / (t1 - t0) if t1 > t0 else float("nan")

    # ---------------------------------------------------------
    # ACQUISITION ET MESURE EN DIRECT
    # ---------------------------------------------------------

    def _live_step(self):

        frame = read("camera_frame")

        if frame is None:
            return

        img = frame["image"]

        self.camera = {
            "exposure": frame.get("exposure_ms"),
            "gain": frame.get("gain"),
            "frame_rate": frame.get("frame_rate"),
            "black_level": frame.get("black_level"),
        }

        position = read("current_position")

        stage_um = (
            position.get(self.axis, float("nan"))
            if isinstance(position, dict)
            else float("nan")
        )

        m = read("mesure_fibre")

        if m is None:
            self._publish_raw(
                img,
                "Waiting for the detection...",
                stage_um
            )
            return

        mesure = mesure_from_shm(m, time.time() - self._t0)

        I = m.get("profil")

        if I is None or len(I) != img.shape[0]:
            I = np.zeros(img.shape[0], np.float32)

        center, err = self._evaluate(mesure, img.shape[0])

        if self.stepper_running:
            status = self.loop.get("message", "")
            status = ("AUTO: " if self.auto else "") + status
        else:
            status = "Stepper not running"

        if center is None:
            status = "Detection unreliable | " + status

        self._publish(
            img,
            I,
            mesure,
            err,
            status,
            stage_um
        )

    # ---------------------------------------------------------
    # CALCUL DU CENTRE
    # ---------------------------------------------------------

    def _evaluate(self, m, height):

        if self.target == "Core center":
            center = (
                (m.y_coeur[0] + m.y_coeur[1]) / 2
                if m.coeur_ok else None
            )
        else:
            center = (
                (m.y_haut + m.y_bas) / 2
                if m.bas_ok else None
            )

        if center is None:
            return None, float("nan")

        return center, (center - height / 2) * UM_PAR_PIXEL

    # ---------------------------------------------------------
    # MODE IMAGE
    # ---------------------------------------------------------

    def _analyze_image(self):

        if self.image is None:
            self.latest_jpeg = self._placeholder("Load an image")
            self.state = State(status="No image loaded")
            return

        try:
            m, I = mesurer_image(self.image, Suivi(), 0.0)

        except Exception:
            self._publish_raw(
                self.image,
                "Detection failed",
                None
            )
            return

        center, err = self._evaluate(m, self.image.shape[0])

        status = (
            "Image analysed"
            if center is not None
            else "Detection unreliable"
        )

        self._publish(self.image, I, m, err, status, None)

    # ---------------------------------------------------------
    # PUBLICATION DES RESULTATS
    # ---------------------------------------------------------

    def _publish(self, img, I, m, err, status, stage_um):

        vue = dessiner_vue(
            contrast(img, self.contrast),
            I,
            m
        )

        H, W = img.shape[:2]

        ref = int(H / 2 * 0.5)

        cv2.line(
            vue,
            (0, ref),
            (int(W * 0.5), ref),
            (255, 150, 0),
            1
        )

        ok, buf = cv2.imencode(".jpg", vue)

        self.state = State(
            status=status,
            error_um=err,
            diameter_um=m.diametre_px * UM_PAR_PIXEL,
            core_um=m.coeur_px * UM_PAR_PIXEL,
            core_offset_um=m.decentrage_px * UM_PAR_PIXEL,
            tilt_deg=float(np.degrees(np.arctan(m.pente))),
            stage_um=(
                float("nan") if stage_um is None else stage_um
            ),
        )

        # Informations supplémentaires pour la GUI
        self.state.camera_fps = self._fps()

        if ok:
            self.latest_jpeg = buf.tobytes()

    def _publish_raw(self, img, status, stage_um):

        ok, buf = cv2.imencode(
            ".jpg",
            cv2.resize(
                contrast(img, self.contrast),
                None,
                fx=0.5,
                fy=0.5
            )
        )

        self.state = State(
            status=status,
            stage_um=(
                float("nan") if stage_um is None else stage_um
            ),
        )

        self.state.camera_fps = self._fps()

        if ok:
            self.latest_jpeg = buf.tobytes()

    @staticmethod
    def _placeholder(text):

        img = np.zeros((480, 640, 3), np.uint8)

        cv2.putText(
            img,
            text,
            (60, 245),
            cv2.FONT_HERSHEY_SIMPLEX,
            1,
            (200, 200, 200),
            2
        )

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
        self.register_video_route()
        self.build()
        app.on_shutdown(self.ctrl.close)        # release camera and stage when the app stops

    # --- /video address: the browser reads the JPEG stream from here ---
    def register_video_route(self):
        @app.get("/video")
        def video():
            def frames():
                while True:
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                           + self.ctrl.latest_jpeg + b"\r\n")
                    time.sleep(0.03)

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
                        value=12500,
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
                            "Start", on_click=self.ctrl.start, color="positive"
                        ).classes("flex-grow")
                        self.btn_stop = ui.button(
                            "Stop", on_click=self.ctrl.stop, color="negative"
                        ).classes("flex-grow")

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

    async def on_upload(self, e):
        if hasattr(e, "file"):                  # recent NiceGUI
            data = await e.file.read()
        else:                                   # older NiceGUI
            data = e.content.read()
        if self.ctrl.load_image_bytes(data):
            self.mode_toggle.value = "Image"
        else:
            ui.notify("Cannot read this image", type="negative")

    # --- callbacks: camera ---
    def on_camera_setting(self, key, value):
        applied = self.ctrl.set_camera(key, value)      # the camera may clamp the value
        if applied is not None:
            title, unit = self.cam_meta[key]
            self.cam_labels[key].text = f"{title}: {applied:.2f} {unit}".strip()

    # --- callbacks: stage ---
    def on_jog(self, direction):
        self._safe(self.ctrl.jog, direction * self.step.value)

    def on_goto(self):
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
        self.ctrl.set_target(e.value)

    def on_invert(self, e):
        self.ctrl.direction = -1 if e.value else 1

    # --- periodic updates ---
    @staticmethod
    def _fmt(value, spec, unit=""):
        if value is None or np.isnan(value):
            return "—"
        return f"{value:{spec}} {unit}".strip()

    def refresh(self):
        s = self.ctrl.state
        live = self.ctrl.mode == "Live"
        auto = self.ctrl.auto

        # camera and stage controls only in Live mode; manual stage moves not during automatic control
        for key, slider in self.cam_sliders.items():
            slider.set_enabled(live and self.ctrl.has_camera_setting(key))
        for el in (self.btn_start, self.btn_stop, self.step):
            el.set_enabled(live)
        for el in (self.btn_minus, self.btn_plus, self.btn_go, self.btn_home, self.goto):
            el.set_enabled(live and not auto)

        self.lbl_status.text = f"Status: {s.status}"
        self.lbl_error.text = f"Error: {self._fmt(s.error_um, '+.2f', 'µm')}"
        self.lbl_diameter.text = f"Fiber diameter: {self._fmt(s.diameter_um, '.1f', 'µm')}"
        self.lbl_core.text = f"Core lines distance: {self._fmt(s.core_um, '.1f', 'µm')}"
        self.lbl_offset.text = f"Core offset: {self._fmt(s.core_offset_um, '+.2f', 'µm')}"
        self.lbl_tilt.text = f"Tilt: {self._fmt(s.tilt_deg, '+.2f', '°')}"
        self.lbl_stage.text = f"Stage: {self._fmt(s.stage_um, '.1f', 'µm')}"

        if live:
            err = None if np.isnan(s.error_um) else round(s.error_um, 2)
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

    def run(self, port=8080):
        ui.run(port=port, title="Fiber auto-positioning", reload=False)


# ===============================================================
# Configuration et démarrage
# ===============================================================
if __name__ in {"__main__", "__mp_main__"}:
    # Live source:
    #   "filtrage": Il utilise les paramètres de vidéo de filtrage.py (None = caméra IDS)
    #   "camera":   Caméra IDS
    #   "video":    TEST_VIDEO
    #   "none":     Pas de source en direct, mode image uniquement
    SOURCE = "filtrage"
    TEST_VIDEO = "test-video-1.avi"   # utilisé uniquement avec SOURCE = "video"
    USE_STAGE = False                 # True: real Zaber stage, False: simulated stage
    STAGE_PORT = "COM6"               # on Linux: "/dev/ttyUSB0"
    STAGE_AXIS = 0                    # 0 or 1: the stage that moves the fiber vertically in the image

    def open_source():
        try:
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

    FiberGUI(FiberController()).run()