"""
main_camera.py

Seul processus qui ouvre la caméra IDS (ou la vidéo de test).
Chaque image est publiée dans la SHM : d'abord camera_frame = (frame_id, t, image), puis frame_id.
Les autres processus (filtrage, interface) lisent ces variables.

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
    try:
        source.start()
        shm.set("camera_state", True)
        t0 = time.perf_counter()

        while True:
            img = source.get_image()

            if img is None:
                if est_video:
                    # fin de la vidéo : on recommence au début
                    source.revenir_au_debut()
                    continue
                raise RuntimeError("La caméra n'a pas renvoyé d'image.")

            t = frame_id / source.fps if est_video else time.perf_counter() - t0

            # L'image d'abord, le numéro ensuite : quand le filtrage voit un nouveau
            # frame_id, l'image correspondante est déjà dans camera_frame.
            shm.set("camera_frame", (frame_id, t, img))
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
