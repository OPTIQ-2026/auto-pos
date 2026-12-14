"""
Fiber auto-positioning: NiceGUI interface (Miriam's layout), connected to the other programs through the SHM.

Run with the whole chain:
    python main.py camera filtrage stepper interface        then open http://localhost:8080

The interface does not open the camera or the Zaber stage itself (only one program can use them):
    - the image comes from camera_connection.py (camera_frame), the detection from main_filtrage.py (mesure_fibre),
    - the stage position and the closed loop come from main_stepper.py (current_position, etat_asservissement),
    - the buttons send orders: commande_stepper (Start/Stop, jog, Go, Home, fiber/core center)
      and reglages_camera (exposure, gain, frame rate, black level).
The "Image" mode still analyses an uploaded image locally with filtrage.py.
"""

import asyncio
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

QUI = Path(__file__).resolve().parent
sys.path.append(str(QUI.parent))                     # package shm
sys.path.append(str(QUI.parent / "filtrage"))        # filtrage.py and camera_connection.py

import cv2
import numpy as np
from fastapi.responses import StreamingResponse
from nicegui import app, background_tasks, ui

import interface_to_shm_header as shm
from filtrage import EXPOSITION_MS, GAIN, UM_PAR_PIXEL, Mesure, Suivi, dessiner_vue, mesurer_image

STAGE_AXIS = "y"        # stage moved by the manual buttons before the stepper has chosen its axis
PORT = int(os.environ.get("AUTOPOS_PORT", 8080))


# ===============================================================
# NON-GRAPHICAL PART
# ===============================================================
def read(name, default=None):
    """Value of a SHM variable, default if it cannot be read (yet)."""
    try:
        value = shm.get(name)
    except Exception:
        return default
    return default if value is None else value


def is_number(x):
    return isinstance(x, (int, float)) and x == x


def contrast(img, factor):
    """Contrast around the mean grey (display only, like camera_connection.contraste)."""
    if factor == 1:
        return img
    levels = (np.arange(256) - 127.5) * max(factor, 0.0) + 127.5
    return np.clip(levels, 0, 255).astype(np.uint8)[img]


def mesure_from_shm(m, t):
    """Rebuild the Mesure of filtrage.py from mesure_fibre, so dessiner_vue draws the same view."""
    nan = float("nan")
    return Mesure(
        t=t, pente=m["pente"] if is_number(m["pente"]) else 0.0,
        y_haut=m["y_haut_px"], c_haut=0.0, haut_ok=m["haut_ok"],
        y_bas=m["y_bas_px"], c_bas=0.0, bas_ok=m["diametre_ok"],
        y_coeur=(m.get("y_coeur_haut_px", nan), m.get("y_coeur_bas_px", nan)), c_coeur=0.0,
        coeur_ok=m["coeur_ok"],
    )


@dataclass
class State:
    status: str = "Stopped"
    error_um: float = float("nan")          # target centre minus target line
    diameter_um: float = float("nan")
    core_um: float = float("nan")
    core_offset_um: float = float("nan")
    tilt_deg: float = float("nan")
    stage_um: float = float("nan")
    latency_ms: float = float("nan")
    camera_fps: float = float("nan")


class FiberController:
    """Reads the SHM (image, detection, stage, closed loop) and sends the orders. Contains nothing graphical."""
    FRAME_DT = 0.05         # at most 20 views per second for the browser

    def __init__(self):
        self.mode = "Live"                  # "Live" or "Image"
        self.target = "Fiber center"        # "Fiber center" or "Core center"
        self.contrast = 1.0                 # display only
        self.image = None                   # uploaded image (grayscale)
        self.state = State()
        self.loop = {}                      # etat_asservissement of the stepper ({} if not running)
        self.camera = {}                    # settings really applied by the camera
        self.latest_jpeg = self._placeholder("Waiting for the camera...")

        self._img_dirty = True
        self._t0 = time.time()
        self._ids = deque(maxlen=30)        # (time, frame_id) to compute the camera frame rate
        self._alive = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    # --- mode and image ---
    def set_mode(self, mode):
        self.mode = mode
        self._img_dirty = True
        return True

    def set_target(self, target):
        self.target = target
        self.send("grandeur", valeur="y_coeur_centre_px" if target == "Core center" else "y_centre_px")

    def load_image_bytes(self, data):
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return False
        self.image = img
        self._img_dirty = True
        return True

    # --- orders ---
    def send(self, action, **parameters):
        """New order for the stepper (executed once, identified by its id)."""
        previous = read("commande_stepper", {"id": 0})
        shm.set("commande_stepper", {"id": previous["id"] + 1, "action": action, **parameters})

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
        return self.loop.get("zone_morte_um", 0.5)

    # --- camera settings (exposure, gain, frame_rate, black_level go to camera_connection.py; contrast is display only) ---
    def has_camera_setting(self, name):
        return name == "contrast" or self.camera_running

    @property
    def camera_running(self):
        return is_number(self.state.camera_fps) and self.state.camera_fps > 0

    def set_camera(self, name, value):
        """Returns the value displayed (the value applied by the camera is shown when it comes back)."""
        if name == "contrast":
            self.contrast = value
            return value
        previous = read("reglages_camera", {"id": 0})
        shm.set("reglages_camera", {"id": previous["id"] + 1, name: value})
        return value

    # --- stage (the stepper checks the limits and answers in its status message) ---
    def jog(self, um):
        self.send("jog", axe=self.axis, um=um)

    def move_abs(self, um):
        self.send("goto", axe=self.axis, um=um)

    def home(self):
        self.send("home", axe=self.axis)

    # --- automatic control (done by main_stepper.py) ---
    def start(self):
        self.send("start")

    def stop(self):
        self.send("stop")

    def close(self):
        self._alive = False
        self._thread.join(timeout=3)

    # --- main loop ---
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
                        self.state = State(status="Waiting for the camera (python main.py camera filtrage stepper interface)")
                        self.latest_jpeg = self._placeholder("Waiting for the camera...")
                    time.sleep(self.FRAME_DT)
                else:                       # Image mode: redraw only when needed
                    if self._img_dirty:
                        self._img_dirty = False
                        self._analyze_image()
                    time.sleep(0.1)
            except Exception as ex:
                self.state = State(status=f"Error: {ex}")
                time.sleep(0.5)

    def _count(self, frame_id):
        now = time.time()
        if frame_id >= 0 and (not self._ids or self._ids[-1][1] != frame_id):
            self._ids.append((now, frame_id))
        while self._ids and now - self._ids[0][0] > 3:          # no image for 3 s: camera stopped
            self._ids.popleft()

    def _fps(self):
        if len(self._ids) < 2:
            return float("nan")
        (t0, i0), (t1, i1) = self._ids[0], self._ids[-1]
        return (i1 - i0) / (t1 - t0) if t1 > t0 else float("nan")

    def _live_step(self):
        frame = read("camera_frame")
        if frame is None:
            return
        img = frame["image"]
        self.camera = {"exposure": frame.get("exposure_ms"), "gain": frame.get("gain"),
                       "frame_rate": frame.get("frame_rate"), "black_level": frame.get("black_level")}
        position = read("current_position")
        stage_um = position.get(self.axis, float("nan")) if isinstance(position, dict) else float("nan")
        m = read("mesure_fibre")

        if m is None:
            self._publish_raw(img, "Waiting for the detection (filtrage)", stage_um)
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
            status = "Stepper not running (manual moves and Start need it)"
        if center is None:
            status = "Detection unreliable | " + status
        self._publish(img, I, mesure, err, status, stage_um, m.get("latence_ms", float("nan")))

    def _target_line(self, height):
        cible = self.loop.get("cible_px")
        return cible if is_number(cible) else height / 2

    def _evaluate(self, m, height):
        """Centre of the chosen target (px) and its error (µm) w.r.t. the target line."""
        if self.target == "Core center":
            center = (m.y_coeur[0] + m.y_coeur[1]) / 2 if m.coeur_ok else None
        else:
            center = (m.y_haut + m.y_bas) / 2 if m.bas_ok else None
        if center is None:
            return None, float("nan")
        return center, (center - self._target_line(height)) * UM_PAR_PIXEL

    def _analyze_image(self):
        if self.image is None:
            self.latest_jpeg = self._placeholder("Load an image")
            self.state = State(status="No image loaded")
            return
        try:
            m, I = mesurer_image(self.image, Suivi(), 0.0)    # fresh tracking memory
        except Exception:
            self._publish_raw(self.image, "Detection failed", None)
            return
        center, err = self._evaluate(m, self.image.shape[0])
        status = "Image analysed" if center is not None else "Detection unreliable"
        self._publish(self.image, I, m, err, status, None)

    def _publish(self, img, I, m, err, status, stage_um, latency_ms=float("nan")):
        """Update the measurements and the JPEG (image + profile + detected lines + target line)."""
        vue = dessiner_vue(contrast(img, self.contrast), I, m)     # half-size view built by filtrage.py
        H, W = img.shape[:2]
        line = int(self._target_line(H) * 0.5)
        cv2.line(vue, (0, line), (int(W * 0.5), line), (255, 0, 255), 1)
        cv2.putText(vue, "target", (int(W * 0.5) - 70, line - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 0, 255), 2)
        if self.mode == "Live" and read("etat_stepper", {}).get("en_mouvement"):
            cv2.putText(vue, "STAGE MOVING", (10, vue.shape[0] - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2)
        ok, buf = cv2.imencode(".jpg", vue)
        self.state = State(
            status=status,
            error_um=err,
            diameter_um=m.diametre_px * UM_PAR_PIXEL,
            core_um=m.coeur_px * UM_PAR_PIXEL,
            core_offset_um=m.decentrage_px * UM_PAR_PIXEL,
            tilt_deg=float(np.degrees(np.arctan(m.pente))),
            stage_um=float("nan") if stage_um is None else stage_um,
            latency_ms=latency_ms,
            camera_fps=self._fps(),
        )
        if ok:
            self.latest_jpeg = buf.tobytes()

    def _publish_raw(self, img, status, stage_um):
        """No detection: show the raw image only."""
        ok, buf = cv2.imencode(".jpg", cv2.resize(contrast(img, self.contrast), None, fx=0.5, fy=0.5))
        self.state = State(status=status, stage_um=float("nan") if stage_um is None else stage_um,
                           camera_fps=self._fps())
        if ok:
            self.latest_jpeg = buf.tobytes()

    @staticmethod
    def _placeholder(text):
        img = np.zeros((480, 640, 3), np.uint8)
        cv2.putText(img, text, (60, 245), cv2.FONT_HERSHEY_SIMPLEX, 1, (200, 200, 200), 2)
        return cv2.imencode(".jpg", img)[1].tobytes()


# ===============================================================
# GRAPHICAL PART: everything about the interface is in this class
# ===============================================================
class FiberGUI:
    # key, title, unit, min, max, step, initial value (exposure and gain: values of filtrage.py)
    CAMERA_SETTINGS = [
        ("exposure", "Exposure", "ms", 0.1, 50, 0.1, EXPOSITION_MS),
        ("gain", "Gain", "", 1, 10, 0.1, GAIN),
        ("contrast", "Contrast (display)", "", 0.1, 3, 0.05, 1.0),
        ("frame_rate", "Frame rate", "fps", 1, 60, 1, 30),
        ("black_level", "Black level", "", 0, 100, 1, 0),
    ]

    def __init__(self, controller):
        self.ctrl = controller
        self.err_hist = deque(maxlen=150)       # about 30 s at 0.2 s
        self.stage_hist = deque(maxlen=150)
        self.cam_meta, self.cam_labels, self.cam_sliders = {}, {}, {}
        self.build()

    # --- /video address: the browser reads the JPEG stream from here (registered once) ---
    @staticmethod
    def register_video_route(ctrl):
        @app.get("/video")
        def video():
            def frames():
                while ctrl._alive:
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                           + ctrl.latest_jpeg + b"\r\n")
                    time.sleep(0.05)

            return StreamingResponse(
                frames(), media_type="multipart/x-mixed-replace; boundary=frame"
            )

    # --- page layout ---
    def build(self):
        ui.label("Fiber auto-positioning").classes("text-h5")

        with ui.row().classes("items-start"):
            html = '<img src="/video" style="width:800px; background:#000">'
            try:
                ui.html(html, sanitize=False)
            except TypeError:                   # older NiceGUI versions
                ui.html(html)

            with ui.column():
                # mode and image upload
                self.mode_toggle = ui.toggle(["Live", "Image"], value=self.ctrl.mode,
                                             on_change=self.on_mode)
                ui.upload(label="Load image", auto_upload=True,
                          on_upload=self.on_upload).props("accept=image/*").classes("w-64")

                # measurements
                self.lbl_status = ui.label().classes("w-80")
                self.lbl_error = ui.label()
                self.lbl_stats = ui.label()
                self.lbl_diameter = ui.label()
                self.lbl_core = ui.label()
                self.lbl_offset = ui.label()
                self.lbl_tilt = ui.label()
                self.lbl_stage = ui.label()
                self.lbl_loop = ui.label()
                self.lbl_camera = ui.label()
                ui.label(f"Scale: {UM_PAR_PIXEL:.4f} µm/px")

            with ui.column():
                # camera
                ui.label("Camera").classes("text-bold")
                for key, title, unit, lo, hi, step, init in self.CAMERA_SETTINGS:
                    self.cam_meta[key] = (title, unit)
                    self.cam_labels[key] = ui.label(f"{title}: {init} {unit}".strip())
                    self.cam_sliders[key] = ui.slider(
                        min=lo, max=hi, step=step, value=init,
                        on_change=lambda e, k=key: self.on_camera_setting(k, e.value),
                    ).classes("w-64")

                # stage
                ui.label("Stage").classes("text-bold")
                self.step = ui.select([1, 5, 10, 50, 100], value=10,
                                      label="Step (µm)").classes("w-32")
                with ui.row():
                    self.btn_minus = ui.button("−", on_click=lambda: self.on_jog(-1))
                    self.btn_plus = ui.button("+", on_click=lambda: self.on_jog(+1))
                with ui.row().classes("items-end"):
                    self.goto = ui.number("Position (µm)", value=12700,
                                          format="%.1f").classes("w-32")
                    self.btn_go = ui.button("Go", on_click=self.on_goto)
                    self.btn_home = ui.button("Home", on_click=self.on_home)

                # automatic control (main_stepper.py)
                ui.label("Automatic control").classes("text-bold")
                self.target_toggle = ui.toggle(["Fiber center", "Core center"],
                                               value="Fiber center", on_change=self.on_target)
                with ui.row().classes("items-end"):
                    self.target_line = ui.number("Target line (px)", value=600, min=0, max=1200,
                                                 step=10).classes("w-32")
                    ui.button("Set", on_click=self.on_target_line)
                    ui.button("Middle", on_click=lambda: self.ctrl.send("cible", px=None)).props("outline")
                with ui.row():
                    self.btn_start = ui.button("Start", on_click=self.ctrl.start, color="green")
                    self.btn_stop = ui.button("Stop", on_click=self.ctrl.stop, color="red")
                ui.label("The correction sign is found by the stepper calibration.").classes("text-xs text-grey")

        self.plot = ui.echart({
            "legend": {"data": ["Error (µm)", "Stage (µm)"]},
            "xAxis": {"type": "category", "show": False, "data": []},
            "yAxis": [{"type": "value", "name": "Error (µm)"},
                      {"type": "value", "name": "Stage (µm)", "scale": True}],
            "series": [
                {"name": "Error (µm)", "type": "line", "yAxisIndex": 0,
                 "showSymbol": False, "data": [],
                 "markLine": {"silent": True, "symbol": "none",
                              "data": [{"yAxis": self.ctrl.deadband},
                                       {"yAxis": -self.ctrl.deadband}]}},
                {"name": "Stage (µm)", "type": "line", "yAxisIndex": 1,
                 "showSymbol": False, "data": []},
            ],
            "animation": False,
        }).classes("w-full h-72")

        ui.timer(0.2, self.refresh)
        ui.timer(0.5, self.update_plot)

    # --- callbacks: mode and image ---
    def on_mode(self, e):
        self.ctrl.set_mode(e.value)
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
        self.ctrl.set_camera(key, value)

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

    def on_target_line(self):
        if is_number(self.target_line.value):
            self.ctrl.send("cible", px=float(self.target_line.value))

    # --- periodic updates ---
    @staticmethod
    def _fmt(value, spec, unit=""):
        if not is_number(value):
            return "—"
        return f"{value:{spec}} {unit}".strip()

    def refresh(self):
        s = self.ctrl.state
        live = self.ctrl.mode == "Live"
        auto = self.ctrl.auto
        stepper = self.ctrl.stepper_running

        # camera settings need camera_connection.py, stage buttons need main_stepper.py; no manual move during auto
        for key, slider in self.cam_sliders.items():
            slider.set_enabled(live and self.ctrl.has_camera_setting(key))
        for el in (self.btn_start, self.btn_stop, self.step, self.target_toggle):
            el.set_enabled(live and stepper)
        for el in (self.btn_minus, self.btn_plus, self.btn_go, self.btn_home, self.goto):
            el.set_enabled(live and stepper and not auto)

        # values really applied by the camera
        for key, applied in self.ctrl.camera.items():
            if is_number(applied):
                title, unit = self.cam_meta[key]
                self.cam_labels[key].text = f"{title}: {applied:.2f} {unit}".strip()

        self.lbl_status.text = f"Status: {s.status}"
        self.lbl_error.text = f"Error: {self._fmt(s.error_um, '+.2f', 'µm')}"
        self.lbl_diameter.text = f"Fiber diameter: {self._fmt(s.diameter_um, '.1f', 'µm')}"
        self.lbl_core.text = f"Core lines distance: {self._fmt(s.core_um, '.1f', 'µm')}"
        self.lbl_offset.text = f"Core offset: {self._fmt(s.core_offset_um, '+.2f', 'µm')}"
        self.lbl_tilt.text = f"Tilt: {self._fmt(s.tilt_deg, '+.2f', '°')}"
        self.lbl_stage.text = f"Stage {self.ctrl.axis}: {self._fmt(s.stage_um, '.1f', 'µm')}"
        loop = self.ctrl.loop
        if loop.get("etalonne"):
            self.lbl_loop.text = (f"Loop: {'ON' if auto else 'OFF'} | axis {loop['axe']} | "
                                  f"{loop['px_par_um']:+.3f} px/µm")
        else:
            self.lbl_loop.text = f"Loop: {'not calibrated yet' if stepper else 'stepper not running'}"
        self.lbl_camera.text = (f"Camera: {self._fmt(s.camera_fps, '.0f', 'fps')} | "
                                f"latency {self._fmt(s.latency_ms, '.0f', 'ms')}")

        if live:
            err = None if not is_number(s.error_um) else round(s.error_um, 2)
            stg = None if not is_number(s.stage_um) else round(s.stage_um, 2)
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
        self.plot.options["series"][0]["markLine"]["data"] = [{"yAxis": self.ctrl.deadband},
                                                              {"yAxis": -self.ctrl.deadband}]
        self.plot.update()

    def run(self, port=PORT):
        ui.run(port=port, title="Fiber auto-positioning", reload=False,
               show=os.environ.get("AUTOPOS_SANS_NAVIGATEUR") is None)


# ===============================================================
# START
# ===============================================================
async def watch_stop_request():
    """main.py asks the programs to stop (arret_demande): close the interface, even without a browser."""
    while not read("arret_demande", False):
        await asyncio.sleep(0.5)
    print("Arrêt de l'interface", flush=True)
    threading.Timer(2, os._exit, args=(0,)).start()     # the web server waits for open browsers
    app.shutdown()


if __name__ in {"__main__", "__mp_main__"}:
    # NiceGUI runs this script again for every browser page: the controller, the /video route and
    # the stop watcher are created only once, the page (FiberGUI) is built every time.
    if getattr(app, "fiber_controller", None) is None:
        print(f"Lancement de l'interface : http://localhost:{PORT}", flush=True)
        app.fiber_controller = FiberController()
        FiberGUI.register_video_route(app.fiber_controller)
        app.on_startup(lambda: background_tasks.create(watch_stop_request()))
        app.on_shutdown(app.fiber_controller.close)
    FiberGUI(app.fiber_controller).run()
