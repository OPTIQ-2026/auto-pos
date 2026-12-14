"""Prédit le y de la fibre à partir de la caméra partagée, sans ouvrir de matériel."""
import math
import time

from Entrainement.predire import charger_modele, prediction
from Entrainement.profils import profil_image
import reseau_to_shm_header as shm


def traiter(frame, modele):
    resultat = {
        "frame_id": frame["frame_id"],
        "t_capture": frame.get("t_capture"),
        "fiber_center": None,
        "error": None,
    }
    try:
        y = float(prediction(profil_image(frame["image"]), modele))
        if not math.isfinite(y) or not 0 <= y < frame["image"].shape[0]:
            raise ValueError("Position prédite non finie ou hors image.")
        resultat["fiber_center"] = y
    except (AttributeError, KeyError, TypeError, ValueError) as erreur:
        resultat["error"] = str(erreur)
    resultat["t_prediction"] = time.time()
    return resultat


def main():
    modele = charger_modele()
    dernier_id = -1
    print("[reseau] En attente de camera_frame (mode observation).", flush=True)
    try:
        while not shm.get("arret_demande"):
            numero = shm.get("frame_id")
            if numero < 0 or numero == dernier_id:
                time.sleep(0.01)
                continue
            frame = shm.get("camera_frame")
            if not isinstance(frame, dict) or frame.get("frame_id") != numero:
                # Le producteur peut déjà être en train de publier l'image suivante.
                time.sleep(0.002)
                continue
            resultat = traiter(frame, modele)
            shm.publier(resultat)
            if dernier_id == -1:
                print(f"[reseau] Première prédiction : {resultat}", flush=True)
            dernier_id = numero
    finally:
        shm.publier(None)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except FileNotFoundError as erreur:
        raise SystemExit(f"[reseau] Fichier ou mémoire partagée introuvable : {erreur}. "
                         "Lancer le réseau depuis main.py et vérifier le fichier de poids.") from erreur
