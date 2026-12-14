import cv2
import numpy as np
import threading
import time
import base64

from nicegui import ui

class CameraEngine:

    """ Une classe pour gérer la capture vidéo à partir d'une caméra. 
    Elle utilise OpenCV pour accéder à la caméra et traiter les images. 

    """
    def __init__(self):

        self.cap = None
        self.running = False
        self.thread = None

        self.lock = threading.Lock()

        self.frame = None
        self.processed_frame = None

        self.fps = 0.0
        self.dark_count = 0.0

        self.exposure = -6
        self.gain = 0

        self.show_contours = False
        self.threshold = 100

        self.camera_index = None

# Détection de la caméra disponible

    def scan_cameras(self):

        available = []

        for i in range(6):

            test = cv2.VideoCapture(i, cv2.CAP_DSHOW)

            if test.isOpened():

                ret, frame = test.read()

                if ret and frame is not None:
                    available.append(i)

            test.release()

        return available

# Une fonction afin de se connecter à la caméra sélectionnée
    def connect(self, index):

        self.disconnect()

        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)

        if not cap.isOpened():
            return False

        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        self.cap = cap
        self.camera_index = index
        self.running = True

        self.thread = threading.Thread(
            target=self.capture_loop,
            daemon=True
        )

        self.thread.start()

        return True

# Une fonction pour se déconnecter de la caméra et libérer les ressources

    def disconnect(self):

        self.running = False

        if self.thread is not None:
            self.thread.join(timeout=2)

        if self.cap is not None:
            self.cap.release()
            self.cap = None

        self.thread = None
        self.camera_index = None

        with self.lock:
            self.frame = None
            self.processed_frame = None

# Cette fonction est le coeur de la capture vidéo. Elle lit les images de la caméra, 
# calcule le FPS, et applique un traitement optionnel pour détecter les contours.

    def capture_loop(self):

        last_time = time.perf_counter()

        while self.running:

            if self.cap is None:
                break

            ret, frame = self.cap.read()

            if not ret or frame is None:
                time.sleep(0.01)
                continue

            now = time.perf_counter()
            dt = now - last_time

            if dt > 0:
                self.fps = 1.0 / dt

            last_time = now

            gray = cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)

            self.dark_count = float(np.mean(gray))

            processed = frame.copy()

            # CONTOURS

            if self.show_contours:

                threshold = int(self.threshold)

                edges = cv2.Canny(gray,threshold,min(threshold * 2, 255))

                contours, _ = cv2.findContours(edges,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)

                cv2.drawContours(
                    processed,
                    contours,
                    -1,
                    (0, 255, 0),
                    1
                )

            with self.lock:

                self.frame = frame.copy()
                self.processed_frame = processed.copy()

#La fonction get_frame() retourne la dernière image traitée, en s'assurant que l'accès à l'image
# est thread-safe grâce à un verrou.

    def get_frame(self):

        with self.lock:

            if self.processed_frame is not None:
                return self.processed_frame.copy()

            return None

# On sauvegarde l'image actuelle dans un fichier PNG avec un nom basé sur le timestamp actuel.

    def save_image(self):

        with self.lock:

            if self.frame is None:
                return None

            frame = self.frame.copy()

        filename = f"capture_{int(time.time())}.png"

        if cv2.imwrite(filename, frame):
            return filename

        return None

# L'exposition et le gain peuvent être ajustés via les fonctions set_exposure() et set_gain(),
# qui mettent à jour les paramètres de la caméra si elle est connectée.

    def set_exposure(self, value):

        self.exposure = value

        if self.cap is not None:
            self.cap.set(cv2.CAP_PROP_EXPOSURE,value)

    def set_gain(self, value):

        self.gain = value

        if self.cap is not None:

            self.cap.set(cv2.CAP_PROP_GAIN,value)

camera = CameraEngine()


# L'etat de la connexion à la caméra et la liste des caméras disponibles 
# sont gérés par les variables globales camera_connected et available_cameras.

camera_connected = False
available_cameras = []

# Dans cette section on traite les interactions avec l'interface utilisateur. 
# Les fonctions scan(), connect_camera(), stop_camera(), capture_image()
# sont appelées en réponse aux actions de l'utilisateur, et elles mettent à jour l'état de
# l'interface et de la caméra en conséquence.

def scan():

    global available_cameras

    available_cameras = camera.scan_cameras()

    camera_selector.options = {
        str(i): f"Camera {i}"
        for i in available_cameras
    }

    if available_cameras:

        camera_selector.value = str(available_cameras[0])
        camera_selector.update()

        ui.notify(
            f"{len(available_cameras)} camera(s) detected",
            color="positive"
        )

    else:

        camera_selector.value = None
        camera_selector.update()

        ui.notify(
            "No camera detected",
            color="warning"
        )


def connect_camera():

    global camera_connected

    if camera_selector.value is None:

        ui.notify(
            "Select a camera first",
            color="warning"
        )
        return

    index = int(camera_selector.value)

    success = camera.connect(0)

    if success:

        camera_connected = True

        status_label.set_text("Connected")
        status_label.classes(
            replace="text-green-400 font-semibold"
        )

        ui.notify(
            "Camera connected",
            color="positive"
        )

    else:

        camera_connected = False

        status_label.set_text("Connection failed")
        status_label.classes(
            replace="text-red-400 font-semibold"
        )

        ui.notify(
            "Unable to connect",
            color="negative"
        )


def stop_camera():

    global camera_connected

    camera.disconnect()
    camera_connected = False

    status_label.set_text("Disconnected")
    status_label.classes(
        replace="text-slate-400 font-semibold"
    )

    video_view.set_source("")

    ui.notify("Camera stopped")


def capture_image():

    filename = camera.save_image()

    if filename:

        ui.notify(
            f"Image saved: {filename}",
            color="positive"
        )

    else:

        ui.notify(
            "No image available",
            color="warning"
        )


# Les differents parametres de la caméra peuvent être ajustés via les fonctions update_exposure(), update_gain(),
# update_contours(), et update_threshold(), qui sont appelées lorsque l'utilisateur interagit 
# avec les éléments de l'interface correspondants.

def update_exposure(value):

    if value is not None:
        camera.set_exposure(float(value))


def update_gain(value):

    if value is not None:
        camera.set_gain(float(value))


def update_contours(value):

    camera.show_contours = value


def update_threshold(value):

    if value is not None:
        camera.threshold = int(value)

def update_target_position(value):

    if value is not None:
        camera.target_position = int(value)

def update_steps(value):

    if value is not None:
        camera.steps = float(value)

# La fonction update_video() est appelée périodiquement pour mettre à jour l'affichage de la vidéo dans l'interface utilisateur.

def update_video():

    if not camera_connected:
        return

    frame = camera.get_frame()

    if frame is None:
        return

    success, buffer = cv2.imencode(
        ".jpg",
        frame,
        [cv2.IMWRITE_JPEG_QUALITY, 85]
    )

    if not success:
        return

    encoded = base64.b64encode(
        buffer.tobytes()
    ).decode("utf-8")

    video_view.set_source(
        f"data:image/jpeg;base64,{encoded}"
    )


# Les métriques de performance de la caméra, telles que le FPS et l'intensité moyenne,
# sont mises à jour périodiquement par la fonction update_metrics().

def update_metrics():

    fps_label.set_text(
        f"{camera.fps:.1f} FPS"
    )

    dark_label.set_text(
        f"{camera.dark_count:.2f}"
    )


# Le mouvement de la caméra dans les directions UP, DOWN, LEFT, RIGHT et HOME est 
# simulé par des notifications dans l'interface utilisateur.

#def move_up():
#    ui.notify("UP command")


#def move_down():
#    ui.notify("DOWN command")


#def move_left():
#    ui.notify("LEFT command")


#def move_right():
#    ui.notify("RIGHT command")


#def move_home():
#    ui.notify("HOME command")


# Le style CSS est ajouté à l'en-tête de la page pour définir l'apparence de l'interface utilisateur,
# y compris les couleurs, les polices et les styles des différents éléments.

ui.add_head_html("""
<style>

body {
    background: #F1F5F9;
    font-family: Inter, Arial, sans-serif;
    margin: 0;
}

.header {
    background: #1E293B;
}

.camera-panel {
    background: white;
    border-radius: 14px;
    border: 1px solid #E2E8F0;
}

.metric {
    background: white;
    border-radius: 12px;
    border: 1px solid #E2E8F0;
}

.xy-button {
    width: 48px;
    height: 48px;
}

.video-frame {
    width: 100%;
    height: 640px;
    background: #0F172A;
    border-radius: 10px;
    object-fit: contain;
}

</style>
""")


# L'entête de l'interface 

with ui.column().classes("w-full gap-0"):

    with ui.row().classes(
        "header w-full items-center justify-between px-6 py-4"
    ):

        with ui.row().classes("items-center gap-3"):

            ui.icon(
                "photo_camera",
                size="28px",
                color="white"
            )

            with ui.column().classes("gap-0"):

                ui.label("Camera Interface").classes(
                    "text-white text-xl font-bold"
                )

                ui.label("Camera control & analysis"
                ).classes(
                    "text-slate-300 text-xs"
                )

        status_label = ui.label(
            "Disconnected"
        ).classes(
            "text-slate-400 font-semibold"
        )


#Les trois sections principales de l'interface sont organisées en colonnes : la colonne de gauche pour la connexion 
# et les paramètres de la caméra, la colonne centrale pour l'affichage de la vidéo et les métriques, 
# et la colonne de droite pour le contrôle XY.
# Chaque section est encapsulée dans des cartes et des colonnes pour une mise en page claire et réactive.

with ui.element("div").style("""
    display: grid;
    grid-template-columns: 280px minmax(0, 1fr) 190px;
    gap: 16px;
    width: 100%;
    padding: 16px;
    align-items: start;
    box-sizing: border-box;
"""):

   # La colonne de gauche contient les éléments pour la connexion à la caméra, le démarrage/arrêt de l'acquisition,
   # la capture d'image, et les paramètres d'image tels que l'exposition et le gain.
   #  Il y a également une section pour les paramètres avancés, comme l'affichage des contours et le seuil de détection.

    with ui.column().classes("w-full min-w-0 gap-4"):

        # Les buttons de connexion et de détection à la caméra

        with ui.card().classes("camera-panel w-full"):

            ui.label(
                "Camera connection"
            ).classes(
                "text-lg font-semibold"
            )

            camera_selector = ui.select(
                options={},
                label="Camera",
                value=None
            ).classes("w-full")

            with ui.row().classes("w-full"):

                ui.button(
                    "Detect",
                    icon="search",
                    on_click=scan
                ).props(
                    "outline"
                ).classes(
                    "flex-grow"
                )

                ui.button(
                    "Connect",
                    icon="link",
                    on_click=connect_camera
                ).classes(
                    "flex-grow"
                )


        # ACQUISITION

        with ui.card().classes("camera-panel w-full"):

            ui.label(
                "Acquisition"
            ).classes(
                "text-lg font-semibold"
            )

            with ui.row().classes("w-full"):

                ui.button(
                    "Start",
                    icon="play_arrow",
                    on_click=connect_camera
                ).classes(
                    "flex-grow bg-green-600"
                )

                ui.button(
                    "Stop",
                    icon="stop",
                    on_click=stop_camera
                ).props(
                    "outline"
                ).classes(
                    "flex-grow"
                )

            ui.button(
                "Capture image",
                icon="photo_camera",
                on_click=capture_image
            ).classes("w-full")

        # Les paramètres d'image tels que l'exposition et le gain sont ajustables via des sliders,
        # et les changements sont appliqués en temps réel à la caméra.

        with ui.card().classes("camera-panel w-full"):

            ui.label(
                "Image settings"
            ).classes(
                "text-lg font-semibold"
            )

            ui.label("Exposure")

            exposure_slider = ui.number(
                min=-100,
                max=100,
                value=-6,
                step=0.1,
                on_change=lambda e: update_exposure(e.value)
            ).classes("w-full")

            ui.label("Gain")

            gain_slider = ui.number(
                min=0,
                max=100,
                value=0,
                step=1,
                on_change=lambda e: update_gain(e.value)
            ).classes("w-full")

        # Les paramètres avancés, tels que l'affichage des contours et le seuil de détection, 
        # sont regroupés dans une section extensible pour une meilleure organisation de l'interface.

        with ui.expansion(
            "Advanced analysis",
            icon="tune"
        ).classes("camera-panel w-full"):

            contour_switch = ui.switch(
                "Show contours",
                value=False,
                on_change=lambda e: update_contours(e.value)
            )

            ui.label("Contour threshold")

            threshold_slider = ui.number(
                min=10,
                max=255,
                value=100,
                on_change=lambda e: update_threshold(e.value)
            ).classes("w-full")


    # La colonne centrale est dédiée à l'affichage de la vidéo en direct de la caméra et aux métriques associées,

    with ui.column().classes("w-full min-w-0 gap-4"):

        # LIVE VIEW

        with ui.card().classes("camera-panel w-full"):

            with ui.row().classes(
                "w-full items-center justify-between"
            ):

                ui.label(
                    "Live view"
                ).classes(
                    "text-lg font-semibold"
                )

                ui.label(
                    "Camera preview"
                ).classes(
                    "text-slate-500 text-sm"
                )

            video_view = ui.image("").classes(
                "video-frame"
            )

        # Les metriques de performance de la caméra, telles que le FPS et l'intensité moyenne,
        # sont affichées dans des cartes séparées pour une lecture facile.

        with ui.row().classes(
            "w-full grid-cols-2 gap-4"
        ):

            with ui.card().classes("metric"):

                ui.label(
                    "Frame rate"
                ).classes(
                    "text-slate-500 text-sm"
                )

                fps_label = ui.label(
                    "0 FPS"
                ).classes(
                    "text-2xl font-bold"
                )

            with ui.card().classes("metric"):

                ui.label(
                    "Mean intensity"
                ).classes(
                    "text-slate-500 text-sm"
                )

                dark_label = ui.label(
                    "0.00"
                ).classes(
                    "text-2xl font-bold"
                )

    # LA COLONNE DE DROITE : CONTROLES XY
    # La colonne de droite contient les contrôles pour déplacer la caméra dans les directions X et Y

    with ui.column().classes("w-full min-w-0 gap-4"):

        with ui.card().classes(
            "camera-panel w-full items-center"
        ):

            ui.label(
                "XY Control"
            ).classes(
                "text-lg font-semibold"
            )

            ui.label(
                "Manual movement"
            ).classes(
                "text-slate-500 text-xs"
            )

            ui.separator()

            # UP

            with ui.row().classes("w-full justify-center"):

                ui.button(
                    icon="keyboard_arrow_up",
                    #on_click=move_up
                ).props(
                    "color=primary"
                ).classes("xy-button")

            # LEFT / HOME / RIGHT

            with ui.row().classes(
                "w-full justify-center items-center gap-1"
            ):

                ui.button(
                    icon="keyboard_arrow_left",
                    #on_click=move_left
                ).props(
                    "color=primary"
                ).classes("xy-button")

                ui.button(
                    icon="home",
                    #on_click=move_home
                ).props(
                    "outline color=primary"
                ).classes("xy-button")

                ui.button(
                    icon="keyboard_arrow_right",
                    #on_click=move_right
                ).props(
                    "color=primary"
                ).classes("xy-button")

            # DOWN

            with ui.row().classes("w-full justify-center"):

                ui.button(
                    icon="keyboard_arrow_down",
                    #on_click=move_down
                ).props(
                    "color=primary"
                ).classes("xy-button")

        with ui.card().classes(
                "camera-panel w-full items-center"
            ):
        
            ui.label(
                        "Mouvement commands"
                    ).classes(
                        "text-lg font-semibold"
                    )
        

            ui.label("Steps")

            steps_number = ui.number(
                min=-0.01,
                max=0.01,
                value=0,
                step=0.001,
                on_change=lambda e: update_steps(e.value)
            ).classes("w-full")

            ui.label("Target position")

            target_position_number = ui.number(
                min=0,
                max=100,
                value=0,
                step=1,
                on_change=lambda e: update_target_position(e.value)
            ).classes("w-full")



# Rafraichissement périodique de la vidéo et des métriques pour assurer une interface réactive et à jour.

ui.timer(
    0.04,
    update_video
)

ui.timer(
    0.5,
    update_metrics
)


ui.run(
    title="Camera Interface",
    reload=False,
    port=8080
)

#COUCOU♥
