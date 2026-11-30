"""
main_camera.py

Seul processus qui ouvre la caméra IDS (ou la vidéo de test).
Chaque image est publiée dans la SHM : d'abord camera_frame (dict), puis frame_id.
Les autres processus (filtrage, interface) lisent ces variables.

camera_frame = {
    "frame_id":          numéro publié par ce programme (0, 1, 2, ...),
    "frame_id_camera":   numéro donné par la caméra (un trou = image perdue par la caméra),
    "t_camera":          horodatage matériel de la caméra (s, horloge de la caméra),
    "t_reception":       time.time() quand l'image est arrivée sur le PC,
    "t_capture":         estimation du début d'exposition, en time.time() (voir plus bas),
    "exposure_ms":       exposition appliquée (None pour une vidéo),
    "gain":              gain appliqué (None pour une vidéo),
    "saturee":           True si au moins un pixel vaut 255,
    "nb_perdues_camera": total des images perdues par la caméra depuis le lancement,
    "image":             numpy uint8 2D,
}

t_capture = t_reception - exposition. Le vrai début d'exposition est un peu plus tôt
(il manque le temps de transfert USB) : le temps de stabilisation du stepper doit couvrir cette marge.

Le choix caméra / vidéo se fait avec VIDEO dans filtrage/filtrage.py (None = caméra IDS).
La vidéo est relue en boucle pour que le système tourne en continu pendant les tests.
"""

import sys
import time
from pathlib import Path

import camera_to_shm_header as shm

# Camera.py et filtrage.py (ouvrir_source, LecteurVideo) sont dans le dossier filtrage.
DOSSIER_FILTRAGE = Path(__file__).resolve().parent.parent / "filtrage"
if str(DOSSIER_FILTRAGE) not in sys.path:
    sys.path.insert(0, str(DOSSIER_FILTRAGE))

from filtrage import VIDEO, LecteurVideo, ouvrir_source


def main():
    print("Lancement de la camera")

    source = ouvrir_source(VIDEO)
    est_video = isinstance(source, LecteurVideo)

    frame_id = 0
    dernier_id_camera = None
    nb_perdues = 0
    try:
        source.start()
        shm.set("camera_state", True)

        while True:
            img, infos = source.get_image_horodatee()
            t_reception = time.time()

            if img is None:
                if est_video:
                    # fin de la vidéo : on recommence au début
                    source.revenir_au_debut()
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
                "saturee": bool(img.max() >= 255),
                "nb_perdues_camera": nb_perdues,
                "image": img,
            })
            shm.set("frame_id", frame_id)
            frame_id += 1

            if est_video:
                # respecter la cadence de la vidéo (la caméra, elle, impose sa cadence toute seule)
                time.sleep(source.attente_ms / 1000)

    finally:
        try:
            shm.set("camera_state", False)
        except Exception:
            pass
        source.close()


if __name__ == "__main__":
    main()
