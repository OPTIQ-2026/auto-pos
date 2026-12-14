"""
interface_shm.py

Interface web (NiceGUI) du banc, branchée sur la SHM (l'interface de Miriam est main_interface.py). Lancée par main.py :

    python main.py camera filtrage stepper interface_shm      puis http://localhost:8080

Elle n'ouvre ni la caméra ni la Zaber : elle lit ce que publient les autres programmes
(image, mesure de la fibre, position des platines, état de l'asservissement) et envoie
ses commandes au stepper par commande_stepper (Start / Stop, déplacement manuel, cible).

Mise en page reprise de l'interface de l'équipe (interface-v2.py).
"""

import asyncio
import os
import threading
import time
from collections import deque

import cv2
import numpy as np
from fastapi.responses import StreamingResponse
from nicegui import app, background_tasks, ui

import interface_to_shm_header as shm


# PARAMÈTRES

PORT_WEB = 8080
FPS_VIDEO = 15                 # images/s envoyées au navigateur
ECHELLE_VIDEO = 0.5            # image réduite de moitié pour le navigateur
QUALITE_JPEG = 80
HISTORIQUE_S = 60              # durée affichée sur le graphique
DOSSIER_CAPTURES = os.path.join(os.path.expanduser("~"), "Videos", "auto-pos")


# LECTURE DE LA SHM

def lire(nom, defaut=None):
    """Lecture d'une variable de la SHM, defaut si elle n'est pas (encore) lisible."""
    try:
        valeur = shm.get(nom)
    except Exception:
        return defaut
    return defaut if valeur is None else valeur


def envoyer_commande(action, **parametres):
    """Écrit une nouvelle commande pour le stepper (id incrémenté : exécutée une seule fois)."""
    precedente = lire("commande_stepper", {"id": 0})
    shm.set("commande_stepper", {"id": precedente["id"] + 1, "action": action, **parametres})


def est_nombre(x):
    return isinstance(x, (int, float)) and x == x


# IMAGE ANNOTÉE

def dessiner(image, mesure, asservissement):
    """Image + bord haut (rouge), bord bas (bleu), centre de la fibre (vert), cible (magenta)."""
    vue = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    H, W = image.shape
    pente = mesure.get("pente", 0.0) if mesure else 0.0
    pente = pente if est_nombre(pente) else 0.0

    def ligne(y, couleur, epaisseur=3):
        if est_nombre(y):
            cv2.line(vue, (0, int(round(y - pente * W / 2))), (W, int(round(y + pente * W / 2))), couleur, epaisseur)

    if mesure:
        ligne(mesure.get("y_haut_px"), (0, 0, 255))
        ligne(mesure.get("y_bas_px"), (255, 128, 0))
        ligne(mesure.get("y_centre_px"), (0, 200, 0), 1)

    cible = asservissement.get("cible_px") if asservissement else None
    cible = cible if est_nombre(cible) else H / 2
    cv2.line(vue, (0, int(cible)), (W, int(cible)), (255, 0, 255), 2)
    cv2.putText(vue, "cible", (W - 130, int(cible) - 12), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 0, 255), 3)

    if lire("etat_stepper", {}).get("en_mouvement"):
        cv2.putText(vue, "PLATINE EN MOUVEMENT", (20, H - 30), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 255), 4)
    return cv2.resize(vue, None, fx=ECHELLE_VIDEO, fy=ECHELLE_VIDEO)


def image_attente(texte):
    vue = np.full((600, 960, 3), 30, np.uint8)
    cv2.putText(vue, texte, (40, 300), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (200, 200, 200), 2)
    return vue


def flux_video():
    """Flux MJPEG : la dernière image de la caméra, annotée avec la dernière mesure."""
    dernier_id = None
    while not lire("arret_demande", False):
        frame_id = lire("frame_id", -1)
        if frame_id == dernier_id:
            time.sleep(0.01)
            continue
        if frame_id < 0:
            vue = image_attente("En attente des images de la camera...")
        else:
            frame = lire("camera_frame")
            if frame is None:
                time.sleep(0.05)
                continue
            vue = dessiner(frame["image"], lire("mesure_fibre"), lire("etat_asservissement"))
        dernier_id = frame_id
        ok, jpeg = cv2.imencode(".jpg", vue, [cv2.IMWRITE_JPEG_QUALITY, QUALITE_JPEG])
        if ok:
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg.tobytes() + b"\r\n"
        time.sleep(1 / FPS_VIDEO)


@app.get("/video")
def route_video():
    return StreamingResponse(flux_video(), media_type="multipart/x-mixed-replace; boundary=frame")


# SUIVI DES MESURES (cadence caméra, historique pour le graphique)

class Suivi:
    def __init__(self):
        self.historique = deque()            # (t, position fibre px, cible px, position platine µm)
        self.derniers_ids = deque(maxlen=20)  # (t, frame_id) pour la cadence de la caméra

    def cadence_camera(self):
        frame_id = lire("frame_id", -1)
        maintenant = time.time()
        if frame_id >= 0 and (not self.derniers_ids or self.derniers_ids[-1][1] != frame_id):
            self.derniers_ids.append((maintenant, frame_id))
        if len(self.derniers_ids) < 2:
            return None
        (t0, i0), (t1, i1) = self.derniers_ids[0], self.derniers_ids[-1]
        return (i1 - i0) / (t1 - t0) if t1 > t0 else None

    def ajouter(self, mesure, asservissement, position):
        maintenant = time.time()
        y = mesure.get("y_centre_px") if mesure else None
        cible = asservissement.get("cible_px") if asservissement else None
        if not est_nombre(cible) and mesure:
            cible = mesure.get("hauteur_image", 0) / 2
        axe = (asservissement or {}).get("axe") or "y"
        platine = position.get(axe) if isinstance(position, dict) else None
        self.historique.append((maintenant, y if est_nombre(y) else None, cible, platine))
        while self.historique and maintenant - self.historique[0][0] > HISTORIQUE_S:
            self.historique.popleft()


suivi = Suivi()


# ACTIONS

def capturer_image():
    frame = lire("camera_frame")
    if frame is None:
        ui.notify("Aucune image disponible", color="warning")
        return
    os.makedirs(DOSSIER_CAPTURES, exist_ok=True)
    chemin = os.path.join(DOSSIER_CAPTURES, time.strftime("capture_%Y%m%d_%H%M%S.png"))
    cv2.imwrite(chemin, frame["image"])
    ui.notify(f"Image enregistrée : {chemin}", color="positive")


def deplacement_manuel(sens):
    pas = pas_manuel.value
    if not est_nombre(pas) or pas <= 0:
        ui.notify("Pas invalide", color="warning")
        return
    envoyer_commande("jog", axe=axe_manuel.value, um=sens * float(pas))


def appliquer_cible(milieu=False):
    px = None if milieu or not est_nombre(cible_entree.value) else float(cible_entree.value)
    envoyer_commande("cible", px=px)


# MISE À JOUR DE L'AFFICHAGE

def fmt(valeur, format_, unite=""):
    return f"{valeur:{format_}}{unite}" if est_nombre(valeur) else "—"


def rafraichir():
    mesure = lire("mesure_fibre")
    asservissement = lire("etat_asservissement")
    position = lire("current_position")
    suivi.ajouter(mesure, asservissement, position)

    cadence = suivi.cadence_camera()
    etat_camera.set_text("Caméra : " + (f"{cadence:.0f} images/s" if cadence else "pas d'image"))

    if mesure:
        diametre.set_text(fmt(mesure.get("diametre_um"), ".1f", " µm"))
        centre.set_text(fmt(mesure.get("y_centre_px"), ".1f", " px"))
        latence.set_text(fmt(mesure.get("latence_ms"), ".0f", " ms"))
        bords.set_text("trouvés" if mesure.get("diametre_ok") else "non trouvés")
        bords.classes(replace="text-2xl font-bold " + ("text-green-600" if mesure.get("diametre_ok") else "text-red-500"))

    if isinstance(position, dict):
        platines.set_text("   ".join(f"{axe} = {um:.1f} µm" for axe, um in position.items()))

    if asservissement:
        actif = asservissement.get("actif")
        etat_asserv.set_text("EN MARCHE" if actif else "ARRÊTÉ")
        etat_asserv.classes(replace="text-xl font-bold " + ("text-green-600" if actif else "text-slate-500"))
        erreur.set_text(fmt(asservissement.get("erreur_um"), "+.2f", " µm"))
        message.set_text(asservissement.get("message", ""))
        details = []
        if asservissement.get("etalonne"):
            details.append(f"axe {asservissement['axe']}, {asservissement['px_par_um']:+.3f} px/µm")
        cible = asservissement.get("cible_px")
        details.append("cible : " + ("milieu de l'image" if cible is None else f"{cible:.0f} px"))
        etalonnage.set_text(" | ".join(details))
    else:
        etat_asserv.set_text("stepper non lancé")


def rafraichir_graphique():
    if not suivi.historique:
        return
    t_fin = suivi.historique[-1][0]
    graphique.options["series"][0]["data"] = [[round(t - t_fin, 2), y] for t, y, _, _ in suivi.historique]
    graphique.options["series"][1]["data"] = [[round(t - t_fin, 2), c] for t, _, c, _ in suivi.historique]
    graphique.options["series"][2]["data"] = [[round(t - t_fin, 2), p] for t, _, _, p in suivi.historique]
    graphique.update()


# PAGE

ui.add_head_html("""
<style>
body { background: #F1F5F9; font-family: Inter, Arial, sans-serif; margin: 0; }
.header { background: #1E293B; }
.panel { background: white; border-radius: 14px; border: 1px solid #E2E8F0; }
.video-frame { width: 100%; background: #0F172A; border-radius: 10px; }
</style>
""")

with ui.row().classes("header w-full items-center justify-between px-6 py-4"):
    with ui.row().classes("items-center gap-3"):
        ui.icon("center_focus_strong", size="28px", color="white")
        with ui.column().classes("gap-0"):
            ui.label("Auto-positionnement de la fibre").classes("text-white text-xl font-bold")
            ui.label("Caméra IDS · filtrage · platine Zaber").classes("text-slate-300 text-xs")
    etat_camera = ui.label("Caméra : —").classes("text-slate-300 font-semibold")

with ui.element("div").style("display: grid; grid-template-columns: 280px minmax(0, 1fr) 260px; gap: 16px;"
                             "width: 100%; padding: 16px; align-items: start; box-sizing: border-box;"):

    # gauche : asservissement et cible
    with ui.column().classes("w-full min-w-0 gap-4"):
        with ui.card().classes("panel w-full"):
            ui.label("Asservissement").classes("text-lg font-semibold")
            etat_asserv = ui.label("—").classes("text-xl font-bold")
            with ui.row().classes("w-full"):
                ui.button("Start", icon="play_arrow", on_click=lambda: envoyer_commande("start")) \
                    .props("color=positive").classes("flex-grow")
                ui.button("Stop", icon="stop", on_click=lambda: envoyer_commande("stop")) \
                    .props("color=negative").classes("flex-grow")
            etalonnage = ui.label("").classes("text-slate-500 text-xs")
            message = ui.label("").classes("text-sm")

        with ui.card().classes("panel w-full"):
            ui.label("Cible").classes("text-lg font-semibold")
            cible_entree = ui.number("Ligne cible (px)", value=600, min=0, max=1200, step=10).classes("w-full")
            with ui.row().classes("w-full"):
                ui.button("Appliquer", on_click=lambda: appliquer_cible()).classes("flex-grow")
                ui.button("Milieu", on_click=lambda: appliquer_cible(milieu=True)).props("outline").classes("flex-grow")

        with ui.card().classes("panel w-full"):
            ui.label("Image").classes("text-lg font-semibold")
            ui.button("Capturer l'image", icon="photo_camera", on_click=capturer_image).classes("w-full")

    # centre : vidéo, mesures, graphique
    with ui.column().classes("w-full min-w-0 gap-4"):
        with ui.card().classes("panel w-full"):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label("Vue en direct").classes("text-lg font-semibold")
                ui.label("rouge : bord haut · bleu : bord bas · vert : centre · magenta : cible") \
                    .classes("text-slate-500 text-sm")
            ui.image("/video").classes("video-frame")

        with ui.row().classes("w-full gap-4"):
            for titre in ("Diamètre", "Centre de la fibre", "Erreur", "Bords", "Latence"):
                with ui.card().classes("panel"):
                    ui.label(titre).classes("text-slate-500 text-sm")
                    valeur = ui.label("—").classes("text-2xl font-bold")
                if titre == "Diamètre":
                    diametre = valeur
                elif titre == "Centre de la fibre":
                    centre = valeur
                elif titre == "Erreur":
                    erreur = valeur
                elif titre == "Bords":
                    bords = valeur
                else:
                    latence = valeur

        with ui.card().classes("panel w-full"):
            ui.label(f"Historique ({HISTORIQUE_S} s)").classes("text-lg font-semibold")
            graphique = ui.echart({
                "animation": False,
                "tooltip": {"trigger": "axis"},
                "legend": {"data": ["centre de la fibre (px)", "cible (px)", "platine (µm)"]},
                "xAxis": {"type": "value", "name": "s", "min": -HISTORIQUE_S, "max": 0},
                "yAxis": [{"type": "value", "name": "px", "scale": True},
                          {"type": "value", "name": "µm", "scale": True}],
                "series": [
                    {"name": "centre de la fibre (px)", "type": "line", "showSymbol": False, "data": []},
                    {"name": "cible (px)", "type": "line", "showSymbol": False, "data": [],
                     "lineStyle": {"type": "dashed"}},
                    {"name": "platine (µm)", "type": "line", "showSymbol": False, "data": [], "yAxisIndex": 1},
                ],
            }).classes("w-full h-64")

    # droite : platines et déplacement manuel
    with ui.column().classes("w-full min-w-0 gap-4"):
        with ui.card().classes("panel w-full"):
            ui.label("Platines").classes("text-lg font-semibold")
            platines = ui.label("—").classes("text-sm font-mono")

        with ui.card().classes("panel w-full items-center"):
            ui.label("Déplacement manuel").classes("text-lg font-semibold")
            ui.label("arrête l'asservissement").classes("text-slate-500 text-xs")
            axe_manuel = ui.toggle(["y", "x"], value="y")
            pas_manuel = ui.number("Pas (µm)", value=10, min=0.1, max=500, step=1).classes("w-full")
            with ui.row().classes("w-full justify-center"):
                ui.button("−", on_click=lambda: deplacement_manuel(-1)).props("color=primary").classes("text-xl w-20")
                ui.button("+", on_click=lambda: deplacement_manuel(+1)).props("color=primary").classes("text-xl w-20")

ui.timer(0.25, rafraichir)
ui.timer(0.5, rafraichir_graphique)


async def surveiller_arret():
    """main.py demande l'arrêt (arret_demande) : on ferme l'interface, même sans navigateur ouvert."""
    while not lire("arret_demande", False):
        await asyncio.sleep(0.5)
    print("Arrêt de l'interface", flush=True)
    # le serveur web attend la fermeture des navigateurs encore connectés : on force la sortie
    # (l'interface n'a pas de fichier à fermer)
    threading.Timer(2, os._exit, args=(0,)).start()
    app.shutdown()


if __name__ in {"__main__", "__mp_main__"}:
    if not getattr(app, "surveillance_arret", False):     # le script peut être réexécuté par NiceGUI
        app.surveillance_arret = True
        app.on_startup(lambda: background_tasks.create(surveiller_arret()))
        print("Lancement de l'interface : http://localhost:%d" % PORT_WEB, flush=True)
    ui.run(port=PORT_WEB, title="Auto-pos fibre", reload=False, show=os.environ.get("AUTOPOS_SANS_NAVIGATEUR") is None)
