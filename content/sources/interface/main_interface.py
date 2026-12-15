
"""
Interface NiceGUI de positionnement de fibre optique.

La communication avec les autres processus se fait uniquement
par interface_to_shm_header.py.

Intégration :
- Acquisition : current_image
- Prédiction réseau : prediction_fibre
- Détection classique : fiber_center
- Mesures géométriques : fiber_fit
"""

import cv2
import numpy as np
import math
import time
import hashlib
import sys
import threading

from pathlib import Path
from collections import deque
from fastapi.responses import StreamingResponse
from nicegui import app, ui

import interface_to_shm_header as shm

from Entrainement.predire import charger_modele, prediction
from Entrainement.profils import profil_image


# ---------------------------------------------------------------------
# Chemins des modules du projet
# ---------------------------------------------------------------------

QUI = Path(__file__).resolve().parent

sys.path.append(str(QUI.parent / "shm"))
sys.path.append(str(QUI.parent / "filtrage"))
sys.path.append(str(QUI.parent / "camera"))
sys.path.append(str(QUI.parent / "stepper"))


# ---------------------------------------------------------------------
# Fonctions utilitaires SHM
# ---------------------------------------------------------------------

def read(name, default=None):
    """Lecture tolérante d'une variable partagée."""
    try:
        value = shm.get(name)
        return default if value is None else value
    except Exception:
        return default


def write(name, value):
    """Écriture tolérante dans la mémoire partagée."""
    try:
        shm.set(name, value)
        return True
    except Exception as exc:
        print(f"Écriture SHM impossible ({name}) : {exc}")
        return False


def number(value, default=float("nan")):
    try:
        result = float(value)
        return result if np.isfinite(result) else default
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------
# Conversion des images
# ---------------------------------------------------------------------

def decode_image(value):
    """Convertit une image SHM en tableau NumPy."""

    if value is None:
        return None

    if isinstance(value, np.ndarray):
        image = value

    elif isinstance(value, (bytes, bytearray, memoryview)):
        image = cv2.imdecode(
            np.frombuffer(value, np.uint8),
            cv2.IMREAD_UNCHANGED
        )

    else:
        try:
            image = np.asarray(value, dtype=np.uint8)
        except Exception:
            return None

    if image is None or image.size == 0:
        return None

    if image.dtype != np.uint8:
        image = np.clip(image, 0, 255).astype(np.uint8)

    return image


def as_image(value):
    """Convertit current_image en image BGR pour l'affichage."""

    image = decode_image(value)

    if image is None:
        return None

    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)

    if image.ndim == 3 and image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)

    if image.ndim == 3 and image.shape[2] == 3:
        return image.copy()

    return None


def as_gray_image(value):
    """Convertit current_image en Mono8 pour le réseau."""

    image = decode_image(value)

    if image is None:
        return None

    if image.ndim == 2:
        return image

    if image.ndim == 3 and image.shape[2] == 3:
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    if image.ndim == 3 and image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)

    return None


def image_signature(image):
    """Identifie une nouvelle image à partir de son contenu."""

    if image is None:
        return None

    image = np.ascontiguousarray(image)

    digest = hashlib.blake2b(
        image.tobytes(),
        digest_size=16
    ).hexdigest()

    return image.shape, digest


# ---------------------------------------------------------------------
# Prédiction du réseau de neurones
# ---------------------------------------------------------------------

def traiter_prediction(image, modele):
    """
    Estime l'ordonnée du cœur sur une image Mono8.

    Retourne un dictionnaire contenant :
    - fiber_center : position verticale prédite
    - error : erreur éventuelle
    - t_prediction : instant de calcul
    """

    resultat = {
        "fiber_center": None,
        "error": None,
        "t_prediction": None,
    }

    try:
        y = float(
            prediction(
                profil_image(image),
                modele
            )
        )

        if not math.isfinite(y) or not 0 <= y < image.shape[0]:
            raise ValueError(
                "Position prédite non finie ou hors image."
            )

        resultat["fiber_center"] = y

    except (AttributeError, KeyError, TypeError, ValueError) as erreur:
        resultat["error"] = str(erreur)

    resultat["t_prediction"] = time.time()

    return resultat


# ---------------------------------------------------------------------
# Extraction des mesures
# ---------------------------------------------------------------------

def extract_measurements(fit):

    result = {
        "diameter": float("nan"),
        "core": float("nan"),
        "offset": float("nan"),
        "tilt": float("nan"),
    }

    if not isinstance(fit, dict):
        return result

    aliases = {
        "diameter": ("diameter_um", "diametre_um", "diameter", "diametre"),
        "core": ("core_um", "coeur_um", "core", "coeur"),
        "offset": ("core_offset_um", "decentrage_um", "offset_um", "offset"),
        "tilt": ("tilt_deg", "inclinaison_deg", "tilt", "pente"),
    }

    for output, keys in aliases.items():
        for key in keys:
            if key in fit:
                result[output] = number(fit[key])
                break

    return result


# ---------------------------------------------------------------------
# Contrôleur
# ---------------------------------------------------------------------

class FiberController:

    def __init__(self):

        self.image = None

        self.latest_jpeg = self.placeholder(
            "Waiting for camera image..."
        )

        self.status = "Waiting for shared data"

        self.error_um = float("nan")

        self.measurements = extract_measurements(None)

        self.auto = False
        self.target = "Centre de la fibre"

        self.direction = 1

        self.deadband_um = 1.0
        self.kp = 0.7
        self.max_step_um = 50.0

        self.last_control = 0.0
        self.control_dt = 0.3

        self.error_history = deque(maxlen=150)
        self.stage_history = deque(maxlen=150)

        self._image_signature = None
        self._lock = threading.Lock()

        # ---------------- Prédiction réseau ----------------

        self.modele_prediction = None

        self.prediction_active = False

        self.prediction_error = None

        self.last_prediction_signature = None

        self.last_prediction = None

    @staticmethod
    def placeholder(message):

        image = np.zeros((480, 640, 3), dtype=np.uint8)

        cv2.putText(
            image,
            message,
            (25, 245),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (210, 210, 210),
            2
        )

        ok, buffer = cv2.imencode(".jpg", image)

        return buffer.tobytes() if ok else b""

    # ---------------------------------------------------------
    # Statuts caméra et platine
    # ---------------------------------------------------------

    def get_camera_status(self):

        connected = bool(read("camera_connecter", False))
        running = bool(read("camera_running", False))
        error = str(read("camera_error", "") or "")

        return connected, running, error

    def get_stage_status(self):

        connected = bool(read("connecte", False))

        x = number(read("POS_x", float("nan")))
        y = number(read("POS_y", float("nan")))

        return connected, x, y

    def get_stage_limits(self):

        return {
            "x_min": number(read("X_MIN", 0.0), 0.0),
            "x_max": number(read("X_MAX", 25000.0), 25000.0),
            "y_min": number(read("Y_MIN", 0.0), 0.0),
            "y_max": number(read("Y_MAX", 25000.0), 25000.0),
        }

    # ---------------------------------------------------------
    # Paramètres caméra
    # ---------------------------------------------------------

    def set_camera_parameter(self, name, value):

        names = {
            "exposure": "exposure_ms",
            "gain": "gain",
            "black_level": "black_level",
            "contrast": "contrast",
            "frame_rate": "frame_rate",
        }

        shm_name = names.get(name)

        if shm_name is None:
            return False

        return write(shm_name, float(value))

    # ---------------------------------------------------------
    # Chargement d'image
    # ---------------------------------------------------------

    def load_image(self, data):

        image = cv2.imdecode(
            np.frombuffer(data, np.uint8),
            cv2.IMREAD_UNCHANGED
        )

        if image is None:
            return False

        if image.ndim == 3 and image.shape[2] == 4:
            image = cv2.cvtColor(
                image,
                cv2.COLOR_BGRA2BGR
            )

        if not write("current_image", image):
            return False

        write("image_height", int(image.shape[0]))
        write("image_width", int(image.shape[1]))
        write("is_image_ready", True)

        return True

    # ---------------------------------------------------------
    # Prédiction du réseau
    # ---------------------------------------------------------

    def start_prediction(self):
        """Active la prédiction."""

        self.prediction_active = True

        # Permet de traiter à nouveau l'image actuelle.
        self.last_prediction_signature = None

        print("[prediction] Activation du réseau.", flush=True)

    def stop_prediction(self):
        """Désactive la prédiction sans arrêter la caméra."""

        self.prediction_active = False

        self.prediction_error = None

        self.last_prediction = None

        self.last_prediction_signature = None

        write("prediction_fibre", None)

        print("[prediction] Réseau désactivé.", flush=True)

    def update_prediction(self):
        """Prédit la position du cœur sur chaque nouvelle image."""

        if not self.prediction_active:
            return

        raw_image = read("current_image", None)

        image = as_gray_image(raw_image)

        if image is None:
            return

        signature = image_signature(image)

        # Ne pas traiter deux fois la même image.
        if signature == self.last_prediction_signature:
            return

        try:

            # Chargement du modèle une seule fois.
            if self.modele_prediction is None:

                print(
                    "[prediction] Chargement du modèle...",
                    flush=True
                )

                self.modele_prediction = charger_modele()

                print(
                    "[prediction] Modèle chargé.",
                    flush=True
                )

            # Vérification avant le calcul.
            if not self.prediction_active:
                return

            resultat = traiter_prediction(
                image,
                self.modele_prediction
            )

            if not self.prediction_active:
                return

            # Publication dans la variable dédiée au réseau.
            if not write("prediction_fibre", resultat):
                self.prediction_error = (
                    "Impossible de publier le résultat dans la SHM."
                )
                return

            self.last_prediction_signature = signature

            self.last_prediction = resultat

            self.prediction_error = resultat["error"]

            if resultat["error"]:

                print(
                    f"[prediction] {resultat['error']}",
                    flush=True
                )

            else:

                print(
                    "[prediction] Position prédite : "
                    f"{resultat['fiber_center']:.2f} px",
                    flush=True
                )

        except Exception as erreur:

            self.prediction_error = str(erreur)

            print(
                f"[prediction] Erreur : {erreur}",
                flush=True
            )

    # ---------------------------------------------------------
    # Actualisation de l'image
    # ---------------------------------------------------------

    def refresh_image_from_shm(self):

        raw = read("current_image", None)

        image = as_image(raw)

        if image is None:
            return

        signature = image_signature(image)

        if signature == self._image_signature:
            return

        self._image_signature = signature

        self.image = image

        # Mesures issues du traitement classique.
        fit = read("fiber_fit", None)

        self.measurements = extract_measurements(fit)

        display = image.copy()

        height, width = display.shape[:2]

        # Priorité à la prédiction du réseau.
        prediction_result = read("prediction_fibre", None)

        center = None

        if isinstance(prediction_result, dict):

            if prediction_result.get("error") is None:
                center = prediction_result.get("fiber_center")

        # Sinon, on affiche le résultat du traitement classique.
        if center is None:
            center = read("fiber_center", None)

        center_x = float("nan")
        center_y = float("nan")

        if isinstance(center, dict):

            center_x = number(center.get("x", float("nan")))

            center_y = number(
                center.get(
                    "fiber_center",
                    center.get("y", float("nan"))
                )
            )

        elif isinstance(center, (tuple, list, np.ndarray)):

            if len(center) >= 2:
                center_x = number(center[0])
                center_y = number(center[1])

            elif len(center) == 1:
                center_y = number(center[0])

        elif center is not None:

            center_y = number(center)

        # Position du cœur.
        if np.isfinite(center_x) and np.isfinite(center_y):

            cv2.circle(
                display,
                (int(center_x), int(center_y)),
                6,
                (0, 255, 0),
                2
            )

        elif np.isfinite(center_y):

            cv2.line(
                display,
                (0, int(center_y)),
                (width - 1, int(center_y)),
                (0, 255, 0),
                2
            )

        # Ligne de référence au centre vertical de l'image.
        cv2.line(
            display,
            (0, height // 2),
            (width - 1, height // 2),
            (255, 150, 0),
            1
        )

        ok, buffer = cv2.imencode(".jpg", display)

        if ok:
            self.latest_jpeg = buffer.tobytes()

        self._update_error(center_y, height)

    def _update_error(self, center_y, height):

        if center_y is None or not np.isfinite(center_y):
            self.error_um = float("nan")
            return

        scale = number(read("um_per_pixel", 0.0), 0.0)

        if scale <= 0:
            self.error_um = float("nan")
            return

        self.error_um = (
            center_y - height / 2
        ) * scale

    def upload_image(self, data):
        return self.load_image(data)

    # ---------------------------------------------------------
    # Déplacement de la platine
    # ---------------------------------------------------------

    def jog_y(self, delta_um):

        current_target = number(
            read("CIBLE_Y", read("POS_y", 0.0)),
            0.0
        )

        limits = self.get_stage_limits()

        target = current_target + float(delta_um)

        target = float(
            np.clip(
                target,
                limits["y_min"],
                limits["y_max"]
            )
        )

        return write("CIBLE_Y", target)

    def goto_y(self, position_um):

        limits = self.get_stage_limits()

        target = float(position_um)

        if not limits["y_min"] <= target <= limits["y_max"]:

            raise ValueError(
                f"Position hors limites : "
                f"{limits['y_min']:.1f} à "
                f"{limits['y_max']:.1f} µm"
            )

        return write("CIBLE_Y", target)

    def jog_x(self, delta_um):

        current_target = number(
            read("CIBLE_X", read("POS_x", 0.0)),
            0.0
        )

        limits = self.get_stage_limits()

        target = current_target + float(delta_um)

        target = float(
            np.clip(
                target,
                limits["x_min"],
                limits["x_max"]
            )
        )

        return write("CIBLE_X", target)

    def goto_x(self, position_um):

        limits = self.get_stage_limits()

        target = float(position_um)

        if not limits["x_min"] <= target <= limits["x_max"]:

            raise ValueError(
                f"Position hors limites : "
                f"{limits['x_min']:.1f} à "
                f"{limits['x_max']:.1f} µm"
            )

        return write("CIBLE_X", target)

    def start_auto(self):

        raise RuntimeError(
            "L'asservissement automatique n'est pas encore "
            "connecté à une commande dédiée dans la SHM."
        )

    def stop_auto(self):
        self.auto = False

    def home(self):

        raise RuntimeError(
            "Home désactivé : aucune commande Home dédiée "
            "n'est définie dans shm_config.py."
        )

    # ---------------------------------------------------------
    # Rafraîchissement général
    # ---------------------------------------------------------

    def refresh(self):

        # Prédiction en premier.
        self.update_prediction()

        # Actualisation de l'affichage.
        self.refresh_image_from_shm()

        camera_connected, camera_running, camera_error = (
            self.get_camera_status()
        )

        stage_connected, stage_x, stage_y = (
            self.get_stage_status()
        )

        if camera_error:

            self.status = f"Erreur caméra : {camera_error}"

        elif not camera_connected:

            self.status = "Caméra non connectée"

        elif not camera_running:

            self.status = "Caméra connectée, acquisition arrêtée"

        elif not stage_connected:

            self.status = "Caméra active, platine non connectée"

        elif self.prediction_active and self.prediction_error:

            self.status = (
                f"Erreur prédiction : {self.prediction_error}"
            )

        elif self.prediction_active:

            self.status = "Caméra active, prédiction en cours"

        else:

            self.status = "Caméra active, prédiction arrêtée"


# ---------------------------------------------------------------------
# Interface graphique
# ---------------------------------------------------------------------

class FiberGUI:

    CAMERA_SETTINGS = [
        ("exposure", "Exposure", "ms", 0.1, 50, 0.1, 10.0),
        ("gain", "Gain", "", 0, 10, 0.1, 1.0),
        ("contrast", "Contrast", "", 0.1, 3, 0.05, 1.0),
        ("frame_rate", "Frame rate", "fps", 1, 60, 1, 30),
        ("black_level", "Black level", "", 0, 100, 1, 0),
    ]

    def __init__(self, controller):

        self.ctrl = controller

        self.err_hist = deque(maxlen=150)
        self.stage_hist = deque(maxlen=150)

        self.cam_labels = {}
        self.cam_sliders = {}

        self.register_video_route()

        self.build()

        app.on_shutdown(self.ctrl.stop_prediction)

    # ---------------------------------------------------------
    # Flux vidéo
    # ---------------------------------------------------------

    def register_video_route(self):

        @app.get("/video")
        def video():

            def frames():

                while True:

                    yield (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n\r\n"
                        + self.ctrl.latest_jpeg
                        + b"\r\n"
                    )

                    time.sleep(0.05)

            return StreamingResponse(
                frames(),
                media_type="multipart/x-mixed-replace; boundary=frame"
            )

    # ---------------------------------------------------------
    # Construction de l'interface
    # ---------------------------------------------------------

    def build(self):

        with ui.row().classes(
            "w-full items-center justify-between mb-4"
        ):

            with ui.column().classes("gap-0"):

                ui.label(
                    "Fiber auto-positioning"
                ).classes("text-h5 font-bold")

                ui.label(
                    "Camera acquisition, fiber analysis and positioning"
                ).classes("text-sm text-grey-7")

            self.header_status = ui.label(
                "Connexion aux données partagées..."
            ).classes("text-sm font-semibold")

        with ui.element("div").classes("fiber-layout"):

            # -------------------------------------------------
            # Colonne gauche
            # -------------------------------------------------

            with ui.column().classes("w-full min-w-0 gap-4"):

                with ui.card().classes("w-full"):

                    ui.label(
                        "Acquisition"
                    ).classes("text-lg font-semibold")

                    self.camera_status = ui.label(
                        "Caméra : —"
                    ).classes("text-sm")

                    self.camera_error = ui.label(
                        ""
                    ).classes("text-sm text-negative")

                    ui.upload(
                        label="Charger une image",
                        auto_upload=True,
                        on_upload=self.on_upload,
                    ).props("accept=image/*").classes("w-full")

                with ui.card().classes("w-full"):

                    ui.label(
                        "Camera settings"
                    ).classes("text-lg font-semibold")

                    for key, title, unit, lo, hi, step, initial in self.CAMERA_SETTINGS:

                        self.cam_labels[key] = ui.label(
                            f"{title}: {initial} {unit}".strip()
                        ).classes("text-sm")

                        self.cam_sliders[key] = ui.number(
                            min=lo,
                            max=hi,
                            step=step,
                            value=initial,
                            on_change=lambda e, k=key: (
                                self.on_camera_setting(k, e.value)
                            ),
                        ).classes("w-full")

                with ui.card().classes("w-full"):

                    ui.label(
                        "Calibration"
                    ).classes("text-lg font-semibold")

                    self.scale_label = ui.label(
                        "Échelle : — µm/px"
                    ).classes("text-sm text-grey-7")

            # -------------------------------------------------
            # Colonne centrale
            # -------------------------------------------------

            with ui.column().classes("w-full min-w-0 gap-4"):

                with ui.card().classes("w-full"):

                    with ui.row().classes(
                        "w-full items-center justify-between"
                    ):

                        ui.label(
                            "Live view"
                        ).classes("text-lg font-semibold")

                        ui.label(
                            "Shared camera image"
                        ).classes("text-sm text-grey-7")

                    ui.html(
                        '<img src="/video" style="display:block;width:100%;'
                        'max-height:620px;object-fit:contain;'
                        'background:#0f172a;border-radius:10px;">',
                        sanitize=False,
                    ).classes("w-full")

                with ui.card().classes("w-full"):

                    ui.label(
                        "Measurements"
                    ).classes("text-lg font-semibold")

                    self.lbl_status = ui.label("Status: —")

                    self.lbl_error = ui.label(
                        "Erreur de centrage : —"
                    )

                    with ui.grid(columns=2).classes("w-full gap-2"):

                        with ui.card().classes("bg-grey-2"):

                            ui.label(
                                "Diamètre de la fibre"
                            ).classes("text-xs text-grey-7")

                            self.lbl_diameter = ui.label(
                                "—"
                            ).classes("font-semibold")

                        with ui.card().classes("bg-grey-2"):

                            ui.label(
                                "Distance du cœur"
                            ).classes("text-xs text-grey-7")

                            self.lbl_core = ui.label(
                                "—"
                            ).classes("font-semibold")

                        with ui.card().classes("bg-grey-2"):

                            ui.label(
                                "Décalage du cœur"
                            ).classes("text-xs text-grey-7")

                            self.lbl_offset = ui.label(
                                "—"
                            ).classes("font-semibold")

                        with ui.card().classes("bg-grey-2"):

                            ui.label(
                                "Inclinaison"
                            ).classes("text-xs text-grey-7")

                            self.lbl_tilt = ui.label(
                                "—"
                            ).classes("font-semibold")

                with ui.card().classes("w-full"):

                    ui.label(
                        "Historique des positions"
                    ).classes("text-lg font-semibold")

                    self.plot = ui.echart({

                        "legend": {
                            "data": [
                                "Error (µm)",
                                "Stage Y (µm)"
                            ]
                        },

                        "xAxis": {
                            "type": "category",
                            "show": False,
                            "data": []
                        },

                        "yAxis": [
                            {
                                "type": "value",
                                "name": "Error (µm)"
                            },
                            {
                                "type": "value",
                                "name": "Stage Y (µm)",
                                "scale": True
                            },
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
                                        {"yAxis": 1.0},
                                        {"yAxis": -1.0}
                                    ],
                                },
                            },

                            {
                                "name": "Stage Y (µm)",
                                "type": "line",
                                "yAxisIndex": 1,
                                "showSymbol": False,
                                "data": [],
                            },

                        ],

                        "animation": False,

                    }).classes("w-full h-64")

            # -------------------------------------------------
            # Colonne droite
            # -------------------------------------------------

            with ui.column().classes("w-full min-w-0 gap-4"):

                with ui.card().classes("w-full"):

                    ui.label(
                        "Contrôle du stage"
                    ).classes("text-lg font-semibold")

                    self.stage_status = ui.label(
                        "Platine : —"
                    ).classes("text-sm")

                    self.step = ui.select(
                        [1, 5, 10, 50, 100],
                        value=10,
                        label="Pas de déplacement (µm)",
                    ).classes("w-full")

                    ui.label(
                        "Axe Y"
                    ).classes("text-sm font-semibold")

                    with ui.row().classes("w-full justify-center"):

                        self.btn_y_minus = ui.button(
                            "−Y",
                            on_click=lambda: self.on_jog_y(-1)
                        ).props("outline").classes("w-20")

                        self.btn_y_plus = ui.button(
                            "+Y",
                            on_click=lambda: self.on_jog_y(+1)
                        ).props("outline").classes("w-20")

                    ui.label(
                        "Axe X"
                    ).classes("text-sm font-semibold")

                    with ui.row().classes("w-full justify-center"):

                        self.btn_x_minus = ui.button(
                            "−X",
                            on_click=lambda: self.on_jog_x(-1)
                        ).props("outline").classes("w-20")

                        self.btn_x_plus = ui.button(
                            "+X",
                            on_click=lambda: self.on_jog_x(+1)
                        ).props("outline").classes("w-20")

                    self.goto_x = ui.number(
                        "Position X cible (µm)",
                        value=number(read("CIBLE_X", 0), 0),
                        format="%.1f",
                    ).classes("w-full")

                    self.btn_goto_x = ui.button(
                        "Aller à X",
                        on_click=lambda: self.on_goto("x")
                    ).classes("w-full")

                    self.goto_y = ui.number(
                        "Position Y cible (µm)",
                        value=number(read("CIBLE_Y", 0), 0),
                        format="%.1f",
                    ).classes("w-full")

                    self.btn_goto_y = ui.button(
                        "Aller à Y",
                        on_click=lambda: self.on_goto("y")
                    ).classes("w-full")

                    self.btn_home = ui.button(
                        "Home",
                        on_click=self.on_home
                    ).props("outline").classes("w-full")

                # -------------------------------------------------
                # Prédiction réseau
                # -------------------------------------------------

                with ui.card().classes("w-full"):

                    ui.label(
                        "Prédiction du réseau de neurones"
                    ).classes("text-lg font-semibold")

                    self.prediction_status = ui.label(
                        "Prédiction arrêtée"
                    ).classes("text-sm")

                    self.prediction_position = ui.label(
                        "Position prédite : —"
                    ).classes("text-sm")

                    with ui.row().classes("w-full"):

                        self.btn_start = ui.button(
                            "Start",
                            on_click=self.on_start,
                            color="positive"
                        ).classes("flex-grow")

                        self.btn_stop = ui.button(
                            "Stop",
                            on_click=self.ctrl.stop_prediction,
                            color="negative"
                        ).classes("flex-grow")

                # -------------------------------------------------
                # Asservissement
                # -------------------------------------------------

                with ui.card().classes("w-full"):

                    ui.label(
                        "Asservissement automatique"
                    ).classes("text-lg font-semibold")

                    self.target_toggle = ui.toggle(
                        ["Centre de la fibre", "Centre du cœur"],
                        value="Centre de la fibre",
                        on_change=self.on_target,
                    ).classes("w-full")

                    self.invert = ui.checkbox(
                        "Inverser le sens de correction",
                        on_change=self.on_invert,
                    )

                    ui.label(
                        "Asservissement mécanique non activé : "
                        "la prédiction ne commande pas directement "
                        "la platine."
                    ).classes("text-xs text-grey-7")

        # ---------------------------------------------------------
        # Mise en forme
        # ---------------------------------------------------------

        ui.add_head_html("""
        <style>
            .fiber-layout {
                display: grid;
                grid-template-columns: minmax(230px, 280px)
                                       minmax(420px, 1fr)
                                       minmax(240px, 280px);
                gap: 16px;
                width: 100%;
                align-items: start;
            }

            .fiber-layout > * {
                min-width: 0;
            }

            @media (max-width: 1100px) {
                .fiber-layout {
                    grid-template-columns:
                        minmax(220px, 1fr) minmax(0, 2fr);
                }
            }

            @media (max-width: 750px) {
                .fiber-layout {
                    grid-template-columns: minmax(0, 1fr);
                }
            }
        </style>
        """)

        ui.timer(0.2, self.refresh)
        ui.timer(0.5, self.update_plot)

    # ---------------------------------------------------------
    # Callbacks
    # ---------------------------------------------------------

    async def on_upload(self, event):

        try:

            data = await event.file.read()

            if self.ctrl.upload_image(data):

                ui.notify(
                    "Image envoyée dans la mémoire partagée",
                    type="positive"
                )

            else:

                ui.notify(
                    "Impossible de lire cette image",
                    type="negative"
                )

        except Exception as exc:

            ui.notify(
                f"Erreur lors du chargement : {exc}",
                type="negative"
            )

    def on_camera_setting(self, key, value):

        if value is None:
            return

        if not self.ctrl.set_camera_parameter(key, value):

            ui.notify(
                f"Impossible d'écrire le paramètre {key} dans la SHM",
                type="warning"
            )

            return

        title, unit = next(
            (item[1], item[2])
            for item in self.CAMERA_SETTINGS
            if item[0] == key
        )

        self.cam_labels[key].text = (
            f"{title}: {float(value):.2f} {unit}".strip()
        )

    def on_jog_y(self, direction):

        self._safe(
            self.ctrl.jog_y,
            direction * float(self.step.value)
        )

    def on_jog_x(self, direction):

        self._safe(
            self.ctrl.jog_x,
            direction * float(self.step.value)
        )

    def on_goto(self, axis):

        if axis == "x":

            self._safe(
                self.ctrl.goto_x,
                self.goto_x.value
            )

        else:

            self._safe(
                self.ctrl.goto_y,
                self.goto_y.value
            )

    def on_home(self):
        self._safe(self.ctrl.home)

    def on_start(self):
        self._safe(self.ctrl.start_prediction)

    def on_target(self, event):
        self.ctrl.target = event.value

    def on_invert(self, event):
        self.ctrl.direction = -1 if event.value else 1

    @staticmethod
    def _safe(action, *args):

        try:

            result = action(*args)

            if result is False:

                ui.notify(
                    "La commande n'a pas pu être envoyée à la SHM",
                    type="warning"
                )

        except Exception as exc:

            ui.notify(
                str(exc),
                type="negative"
            )

    @staticmethod
    def fmt(value, spec, unit=""):

        if value is None or not np.isfinite(number(value)):
            return "—"

        return f"{float(value):{spec}} {unit}".strip()

    # ---------------------------------------------------------
    # Rafraîchissement de l'interface
    # ---------------------------------------------------------

    def refresh(self):

        self.ctrl.refresh()

        camera_connected, camera_running, camera_error = (
            self.ctrl.get_camera_status()
        )

        stage_connected, stage_x, stage_y = (
            self.ctrl.get_stage_status()
        )

        self.header_status.text = self.ctrl.status

        self.camera_status.text = (
            f"Caméra : "
            f"{'connectée' if camera_connected else 'déconnectée'} | "
            f"{'acquisition active' if camera_running else 'arrêtée'}"
        )

        self.camera_error.text = camera_error

        self.stage_status.text = (
            f"Platine : "
            f"{'connectée' if stage_connected else 'déconnectée'} | "
            f"X = {self.fmt(stage_x, '.1f', 'µm')} | "
            f"Y = {self.fmt(stage_y, '.1f', 'µm')}"
        )

        scale = number(
            read("um_per_pixel", float("nan"))
        )

        self.scale_label.text = (
            f"Échelle : {self.fmt(scale, '.5f', 'µm/px')}"
        )

        for slider in self.cam_sliders.values():
            slider.set_enabled(camera_connected)

        for button in (
            self.btn_y_minus,
            self.btn_y_plus,
            self.btn_x_minus,
            self.btn_x_plus,
            self.btn_goto_x,
            self.btn_goto_y,
        ):

            button.set_enabled(stage_connected)

        self.btn_home.set_enabled(False)

        # État des boutons de prédiction.
        self.btn_start.set_enabled(
            not self.ctrl.prediction_active
        )

        self.btn_stop.set_enabled(
            self.ctrl.prediction_active
        )

        # État du réseau.
        if self.ctrl.prediction_active:

            if self.ctrl.prediction_error:

                self.prediction_status.text = (
                    f"Erreur : {self.ctrl.prediction_error}"
                )

            elif self.ctrl.last_prediction is not None:

                self.prediction_status.text = (
                    "Réseau actif : prédiction effectuée"
                )

            else:

                self.prediction_status.text = (
                    "Réseau actif : attente d'une image"
                )

        else:

            self.prediction_status.text = "Prédiction arrêtée"

        result = self.ctrl.last_prediction

        if isinstance(result, dict):

            position = result.get("fiber_center")

        else:

            position = None

        self.prediction_position.text = (
            "Position prédite : "
            f"{self.fmt(position, '.2f', 'px')}"
        )

        # Mesures.
        self.lbl_status.text = f"Status : {self.ctrl.status}"

        self.lbl_error.text = (
            "Erreur de centrage : "
            f"{self.fmt(self.ctrl.error_um, '+.2f', 'µm')}"
        )

        m = self.ctrl.measurements

        self.lbl_diameter.text = self.fmt(
            m["diameter"], ".1f", "µm"
        )

        self.lbl_core.text = self.fmt(
            m["core"], ".1f", "µm"
        )

        self.lbl_offset.text = self.fmt(
            m["offset"], "+.2f", "µm"
        )

        self.lbl_tilt.text = self.fmt(
            m["tilt"], "+.2f", "°"
        )

        self.err_hist.append(
            None if not np.isfinite(self.ctrl.error_um)
            else round(self.ctrl.error_um, 3)
        )

        self.stage_hist.append(
            None if not np.isfinite(stage_y)
            else round(stage_y, 3)
        )

    # ---------------------------------------------------------
    # Graphique
    # ---------------------------------------------------------

    def update_plot(self):

        self.plot.options["xAxis"]["data"] = list(
            range(len(self.err_hist))
        )

        self.plot.options["series"][0]["data"] = list(
            self.err_hist
        )

        self.plot.options["series"][1]["data"] = list(
            self.stage_hist
        )

        self.plot.update()

    # ---------------------------------------------------------
    # Lancement
    # ---------------------------------------------------------

    def run(self, port=8080):

        ui.run(
            port=port,
            title="Fiber auto-positioning",
            reload=False
        )


# ---------------------------------------------------------------------
# Démarrage
# ---------------------------------------------------------------------

if __name__ in {"__main__", "__mp_main__"}:

    FiberGUI(
        FiberController()
    ).run()
