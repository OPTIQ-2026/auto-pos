"""
main_filtrage.py

Mesure en direct de la fibre à partir des images publiées par la caméra dans la SHM.

Pour chaque nouvelle image : mesurer_image() (filtrage.py), puis écriture de mesure_fibre :
    {
        "frame_id", "t",
        "diametre_um", "coeur_um", "decentrage_um",   # nan si la mesure n'est pas fiable
        "pente",
        "haut_ok", "diametre_ok", "coeur_ok",
    }

filtrage.py reste utilisable seul (python filtrage.py) pour les tests et l'enregistrement de positions.csv.
"""

import time

import cv2

import filtrage_to_shm_header as shm
from filtrage import UM_PAR_PIXEL, Suivi, dessiner_vue, mesurer_image


AFFICHAGE = True        # fenêtre de contrôle (image + profil) ; 'q' pour arrêter
ATTENTE_S = 0.002       # pause quand aucune nouvelle image n'est arrivée


def en_dict(mesure, frame_id):
    """Convertit une Mesure en dict simple (float / bool Python) pour la SHM."""
    return {
        "frame_id": frame_id,
        "t": float(mesure.t),
        "diametre_um": float(mesure.diametre_px * UM_PAR_PIXEL),
        "coeur_um": float(mesure.coeur_px * UM_PAR_PIXEL),
        "decentrage_um": float(mesure.decentrage_px * UM_PAR_PIXEL),
        "pente": float(mesure.pente),
        "haut_ok": bool(mesure.haut_ok),
        "diametre_ok": bool(mesure.bas_ok),
        "coeur_ok": bool(mesure.coeur_ok),
    }


def main():
    print("Lancement du filtrage")
    print(f"Échelle : {UM_PAR_PIXEL:.4f} µm par pixel")

    suivi = Suivi()
    dernier_id = -1     # valeur initiale de frame_id : aucune image publiée

    try:
        while True:
            if shm.get("frame_id") == dernier_id:
                time.sleep(ATTENTE_S)
                continue

            # L'id contenu dans camera_frame fait foi (la caméra a pu publier une image
            # plus récente entre les deux lectures ; on traite alors directement celle-là).
            frame_id, t, img = shm.get("camera_frame")
            dernier_id = frame_id

            mesure, I = mesurer_image(img, suivi, t)
            shm.set("mesure_fibre", en_dict(mesure, frame_id))

            if AFFICHAGE:
                cv2.imshow("filtrage | image + profil", dessiner_vue(img, I, mesure))
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        if AFFICHAGE:
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
