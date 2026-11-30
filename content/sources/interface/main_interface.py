import interface_to_shm_header as shm
import threading
import time
from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np
from fastapi.responses import StreamingResponse
from nicegui import app, ui

import threading
import time
#from zaber_motion import Units
#from zaber_motion.binary import Connection, BinarySettings

from filtrage import mesurer_image, Suivi, dessiner_vue, UM_PAR_PIXEL, ouvrir_source

suivi = Suivi()                      # stato di tracciamento, da tenere tra un frame e l'altro
#mesure, I = mesurer_image(img, suivi, t)
#if mesure.bas_ok:                    # rilevamento affidabile
#    centro = (mesure.y_haut + mesure.y_bas) / 2
#    err_um = (centro - img.shape[0] / 2) * UM_PAR_PIXEL
#vue = dessiner_vue(img, I, mesure)   # da codificare in JPEG per lo stream

#fake part
def detect(img, sigma1=2, sigma2=4, min_dist=30):
    """Fibra orizzontale. Ritorna (centro_px, larghezza_px, riga_bordo_alto, riga_bordo_basso)."""
    if img.ndim == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    g = img.astype(np.float32)
    dog = cv2.GaussianBlur(g, (0, 0), sigma1) - cv2.GaussianBlur(g, (0, 0), sigma2)
    a = np.abs(dog.mean(axis=1))              # un valeur chaque ligne
    i1 = int(np.argmax(a))                    
    a2 = a.copy()
    a2[max(0, i1 - min_dist): i1 + min_dist + 1] = 0
    i2 = int(np.argmax(a2))                  
    top, bot = sorted((i1, i2))
    return (top + bot) / 2, float(bot - top), top, bot




class FakeStage:

    def __init__(self, min_um=-2000, max_um=2000):
        self._pos = 0.0
        self.min_um, self.max_um = min_um, max_um

    def home(self):
        self._pos = 0.0

    def move_abs(self, um):
        if not (self.min_um <= um <= self.max_um):
            raise ValueError(f"Posizione fuori corsa ({self.min_um}..{self.max_um} µm)")
        self._pos = um

    def move_rel(self, um):
        self.move_abs(self._pos + um)

    def position(self):
        return self._pos


class FakeCamera:
    W, H = 640, 480
    UM_PER_PX = 0.5                      # 125 µm -> 250 px

    def __init__(self, stage, drift_um=30.0):
        self.stage = stage
        self.drift_um = drift_um         
        self.exposure_ms = 10.0
        self.gain = 0.0

    def set_exposure(self, ms):
        self.exposure_ms = ms

    def set_gain(self, gain):
        self.gain = gain

    def get_frame(self):
        center = self.H / 2 + (self.stage.position() + self.drift_um) / self.UM_PER_PX
        half = 125 / self.UM_PER_PX / 2
        y = np.arange(self.H, dtype=np.float32)[:, None]
        fiber = ((y > center - half) & (y < center + half)).astype(np.float32)
        img = np.repeat(30 + 120 * fiber, self.W, axis=1)
        img = cv2.GaussianBlur(img, (0, 0), 2)
        factor = (self.exposure_ms / 10) * (1 + self.gain / 50)   
        img = img * factor + np.random.normal(0, 4, img.shape)
        return np.clip(img, 0, 255).astype(np.uint8)


@dataclass
class State:
    center_px: float = 0.0
    width_px: float = 0.0
    error_um: float = 0.0
    um_per_px: float = 0.0
    stage_um: float = 0.0
    status: str = "fermo"


class FiberController:
    """Camera + stage + detection + controlleur"""
    CONTROL_DT = 0.3       # un passo di controllo ogni 0.3 s
    FRAME_DT = 0.05        # circa 20 fps

    def __init__(self, camera, stage, kp=0.7, deadband_um=1.0, max_step_um=50):
        self.camera, self.stage = camera, stage
        self.kp, self.deadband, self.max_step = kp, deadband_um, max_step_um

        self.mode = "Live"                  # "Live" ou "Immagine"
        self.auto = False                   # controlleur allumer/etend
        self.image = None                   # image chargé
        self._img_dirty = False
        self.state = State()
        self.latest_jpeg = self._placeholder("Avvio...")
        self._hw_lock = threading.Lock()    # camera et stage n'utilise pas deux thread meme moment
        threading.Thread(target=self._loop, daemon=True).start()

    # mode et image
    def set_mode(self, mode):
        self.mode = mode
        self.auto = False
        self._img_dirty = True

    def load_image_bytes(self, data):
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return False
        self.image = img
        self._img_dirty = True
        return True

    # camera
    def set_exposure(self, ms):
        with self._hw_lock:
            self.camera.set_exposure(ms)

    def set_gain(self, gain):
        with self._hw_lock:
            self.camera.set_gain(gain)

    # stage
    def jog(self, um):
        with self._hw_lock:
            self.stage.move_rel(um)

    def move_abs(self, um):
        with self._hw_lock:
            self.stage.move_abs(um)

    def home(self):
        with self._hw_lock:
            self.stage.home()

    # controlleur automatique
    def start(self):
        if self.mode == "Live":
            self.auto = True

    def stop(self):
        self.auto = False

    # cicle avec acquisition, analyse, control
    def _loop(self):
        last_control = 0.0
        while True:
            if self.mode == "Live":
                with self._hw_lock:
                    frame = self.camera.get_frame()
                    stage_um = self.stage.position()
                center, width, top, bot = detect(frame)
                ok = width >= 10
                upp = 125.0 / width if ok else 0.0
                err = (center - frame.shape[0] / 2) * upp if ok else 0.0

                if not ok:
                    status = "failed detection"
                elif self.auto:
                    status = "centered" if abs(err) <= self.deadband else "centering in progress"
                    now = time.time()
                    if abs(err) > self.deadband and now - last_control >= self.CONTROL_DT:
                        last_control = now
                        step = float(np.clip(-self.kp * err, -self.max_step, self.max_step))
                        try:                    # il segno va verificato con lo stage vero
                            with self._hw_lock:
                                self.stage.move_rel(step)
                        except Exception:
                            self.auto = False
                            status = "stop control"
                else:
                    status = "stopped"

                self._publish(frame, center, width, top, bot, upp, err, stage_um, status)
                time.sleep(self.FRAME_DT)

            else:                               # modalità Immagine: si ridisegna solo se serve
                if self._img_dirty:
                    self._img_dirty = False
                    self._analyze_image()
                time.sleep(0.1)

    def _analyze_image(self):
        if self.image is None:
            self.latest_jpeg = self._placeholder("upload image")
            self.state = State(status="no image")
            return
        frame = self.image
        center, width, top, bot = detect(frame)
        upp = 125.0 / width if width >= 10 else 0.0
        err = (center - frame.shape[0] / 2) * upp
        self._publish(frame, center, width, top, bot, upp, err, None, "image analized")

    def _publish(self, frame, center, width, top, bot, upp, err, stage_um, status):
        """mis a jour"""
        H, W = frame.shape[:2]
        t = max(1, W // 600)
        out = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        cv2.line(out, (0, top), (W, top), (0, 255, 0), t)                          # bordure haute
        cv2.line(out, (0, bot), (W, bot), (0, 255, 0), t)                          # bordure bas
        cv2.line(out, (0, int(center)), (W, int(center)), (0, 0, 255), t)          # centre
        cv2.line(out, (0, H // 2), (W, H // 2), (255, 150, 0), t)                  # referement
        ok, buf = cv2.imencode(".jpg", out)
        self.state = State(center, width, err, upp,
                           stage_um if stage_um is not None else float("nan"), status)
        if ok:
            self.latest_jpeg = buf.tobytes()

    @staticmethod
    def _placeholder(text):
        img = np.zeros((480, 640, 3), np.uint8)
        cv2.putText(img, text, (150, 245), cv2.FONT_HERSHEY_SIMPLEX, 1, (200, 200, 200), 2)
        return cv2.imencode(".jpg", img)[1].tobytes()


##graphical interface
class FiberGUI:
    def __init__(self, controller):
        self.ctrl = controller
        self.err_hist = deque(maxlen=150)     # circa 30 s a 0.2 s
        self.stage_hist = deque(maxlen=150)
        self.register_video_route()
        self.build()

    def register_video_route(self): #where we get the video
        @app.get("/video")
        def video():
            def frames():
                while True:
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                           + self.ctrl.latest_jpeg + b"\r\n")
                    time.sleep(0.05)

            return StreamingResponse(
                frames(), media_type="multipart/x-mixed-replace; boundary=frame"
            )

    #building page aesthetic
    def build(self):
        ui.label("Auto-positioning fibra").classes("text-h5")

        with ui.row().classes("items-start"):
            html = '<img src="/video" style="width:640px; background:#000">'
            try:
                ui.html(html, sanitize=False)
            except TypeError:               # probleme vieux version nicegui
                ui.html(html)

            with ui.column():
                # modalitè et chargement image
                self.mode_toggle = ui.toggle(["Live", "Immagine"], value="Live",
                                             on_change=self.on_mode)
                ui.upload(label="Carica immagine", auto_upload=True,
                          on_upload=self.on_upload).props("accept=image/*").classes("w-64")

                # mesures
                self.lbl_status = ui.label()
                self.lbl_center = ui.label()
                self.lbl_width = ui.label()
                self.lbl_scale = ui.label()
                self.lbl_error = ui.label()
                self.lbl_stats = ui.label()
                self.lbl_stage = ui.label()

                # camera
                ui.label("Camera").classes("text-bold")
                ui.label("Esposizione (ms)")
                self.exposure = ui.slider(min=0.1, max=50, step=0.1, value=10,
                                          on_change=self.on_exposure).props("label-always").classes("w-64")
                ui.label("Gain")
                self.gain = ui.slider(min=0, max=100, step=1, value=0,
                                      on_change=self.on_gain).props("label-always").classes("w-64")

                # platine
                ui.label("Stage").classes("text-bold")
                self.step = ui.select([1, 5, 10, 50, 100], value=10,
                                      label="Passo (µm)").classes("w-32")
                with ui.row():
                    self.btn_minus = ui.button("−", on_click=lambda: self.on_jog(-1))
                    self.btn_plus = ui.button("+", on_click=lambda: self.on_jog(+1))
                with ui.row().classes("items-end"):
                    self.goto = ui.number("Posizione (µm)", value=0, format="%.1f").classes("w-32")
                    self.btn_go = ui.button("Vai", on_click=self.on_goto)
                    self.btn_home = ui.button("Home", on_click=self.on_home)

                # controle automatique
                ui.label("Controllo automatico").classes("text-bold")
                with ui.row():
                    self.btn_start = ui.button("Start", on_click=self.ctrl.start, color="green")
                    self.btn_stop = ui.button("Stop", on_click=self.ctrl.stop, color="red")

        self.plot = ui.echart({
            "legend": {"data": ["Errore (µm)", "Stage (µm)"]},
            "xAxis": {"type": "category", "show": False, "data": []},
            "yAxis": [{"type": "value", "name": "Errore (µm)"},
                      {"type": "value", "name": "Stage (µm)"}],
            "series": [
                {"name": "Errore (µm)", "type": "line", "yAxisIndex": 0,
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

    #  callback
    def on_mode(self, e):
        self.ctrl.set_mode(e.value)
        self.err_hist.clear()
        self.stage_hist.clear()

    async def on_upload(self, e):
        if hasattr(e, "file"):             
            data = await e.file.read()
        else:                               
            data = e.content.read()
        if self.ctrl.load_image_bytes(data):
            self.mode_toggle.value = "Immagine"
        else:
            ui.notify("Immagine non leggibile", type="negative")

    # callback camera 
    def on_exposure(self, e):
        self.ctrl.set_exposure(e.value)

    def on_gain(self, e):
        self.ctrl.set_gain(e.value)

    #callback stage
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

    # continuing updating
    def refresh(self):
        s = self.ctrl.state
        live = self.ctrl.mode == "Live"
        auto = self.ctrl.auto

        # parametres modifiable
        for el in (self.exposure, self.gain, self.btn_start, self.btn_stop, self.step):
            el.set_enabled(live)
        for el in (self.btn_minus, self.btn_plus, self.btn_go, self.btn_home, self.goto):
            el.set_enabled(live and not auto)

        self.lbl_status.text = f"Stato: {s.status}"
        self.lbl_center.text = f"Centro: {s.center_px:.1f} px"
        self.lbl_width.text = f"Larghezza: {s.width_px:.1f} px"
        self.lbl_scale.text = f"Scala: {s.um_per_px:.3f} µm/px"
        self.lbl_error.text = f"Errore: {s.error_um:+.2f} µm"
        self.lbl_stage.text = ("Stage: —" if np.isnan(s.stage_um)
                               else f"Stage: {s.stage_um:+.1f} µm")

        if live:
            self.err_hist.append(round(s.error_um, 2))
            self.stage_hist.append(round(s.stage_um, 2))
            last = list(self.err_hist)[-25:]            # derniere ~5 s
            self.lbl_stats.text = (f"Errore ultimi 5 s: "
                                   f"{np.mean(last):+.2f} ± {np.std(last):.2f} µm")
        else:
            self.lbl_stats.text = ""

    def update_plot(self):
        self.plot.options["xAxis"]["data"] = list(range(len(self.err_hist)))
        self.plot.options["series"][0]["data"] = list(self.err_hist)
        self.plot.options["series"][1]["data"] = list(self.stage_hist)
        self.plot.update()

    def run(self, port=8080):
        ui.run(port=port, title="auto-pos", reload=False)


if __name__ in {"__main__", "__mp_main__"}:
    # simulation
    stage = FakeStage()
    camera = FakeCamera(stage)

    # hardware vrai
    # stage = Stage("COM3")
    # camera = Camera()

    FiberGUI(FiberController(camera, stage)).run()