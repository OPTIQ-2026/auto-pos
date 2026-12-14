"""Prédit le y de la fibre à partir de la caméra partagée"""
import math
import time

from Entrainement.predire import charger_modele, prediction
from Entrainement.profils import profil_image
import reseau_to_shm_header as shm


def traiter(frame, modele):
    """Estime l'ordonnée du cœur sur une trame déjà acquise.

    Args:
        frame (dict): Paquet caméra avec frame_id, image Mono8 et, si disponible,
            t_capture en secondes (horloge du projet).
        modele (dict): Poids chargés par charger_modele.

    Returns:
        dict: Numéro et instant de la trame, instant de calcul, estimation
            fiber_center en pixels ou None et message error si le calcul échoue.
    """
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
    """Attend l'activation, puis prédit une fois par nouvelle trame.

    Notes:
        False met le calcul en pause et efface le dernier résultat sans arrêter
        le processus. True le reprend sur la dernière image disponible.
    """
    modele = None
    dernier_id = -1
    print("[reseau] En attente de predict_active = True.", flush=True)
    try:
        # Arrêt du processus géré par le lanceur maître.
        while True:
            while not shm.get("predict_active"):
                if dernier_id != -1:
                    # Ne pas laisser une ancienne estimation affichée en pause.
                    shm.publier(None)
                    dernier_id = -1
                time.sleep(0.05)

            numero = shm.get("frame_id")
            if numero < 0 or numero == dernier_id:
                time.sleep(0.01)
                continue
            frame = shm.get("camera_frame")
            if not isinstance(frame, dict) or frame.get("frame_id") != numero:
                # Le producteur peut déjà être en train de publier l'image suivante.
                time.sleep(0.002)
                continue
            if modele is None:
                modele = charger_modele()
            # L'activation peut changer pendant le chargement ou le calcul.
            if not shm.get("predict_active"):
                continue
            resultat = traiter(frame, modele)
            if not shm.get("predict_active"):
                continue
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
