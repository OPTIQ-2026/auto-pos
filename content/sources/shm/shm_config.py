DEFAULT_SHM_SIZE = 1024 * 1024  # 1 Mo

SHM_PREFIX = "auto-pos-shm"

# Everything here is for illustrative purposes.

SHARED_VARIABLES = {

    #Camera
    "camera_connecter": {
        "initial_value": False,
        "size": DEFAULT_SHM_SIZE,
    },

    "camera_running": {
        "initial_value": False,
        "size": DEFAULT_SHM_SIZE,
    },
    "camera_error": {
        "initial_value": "",
        "size": DEFAULT_SHM_SIZE,
    },

    #format de l'image
    "image_width": {
        "initial_value": 1920,
        "size": DEFAULT_SHM_SIZE,
    },
    "image_height": {
        "initial_value": 1200,
        "size": DEFAULT_SHM_SIZE,
    },
    "um_per_pixel": {
        "initial_value": 0.586,
        "size": DEFAULT_SHM_SIZE,
    },

    #reglages de la caméra
    "exposure_ms": {
        "initial_value": 5.0,
        "size": DEFAULT_SHM_SIZE,
    },
    "gain": {
        "initial_value": 1.0,
        "size": DEFAULT_SHM_SIZE,
    },
    "frame_rate": {
        "initial_value": 10.0,
        "size": DEFAULT_SHM_SIZE,
    },
    "black_level": {
        "initial_value": 0.0,
        "size": DEFAULT_SHM_SIZE,
    },
    "contrast": {
        "initial_value": 1.0,
        "size": DEFAULT_SHM_SIZE,
    },







    

    "snapshot_image": {
        "initial_value": None,
        "size": 10 * DEFAULT_SHM_SIZE,
    },

    "stepper_state": {
        "initial_value": False,
        "size": DEFAULT_SHM_SIZE,
    },

    "velocity_x": {
        "initial_value": 0,
        "size": DEFAULT_SHM_SIZE,
    },

    "velocity_y": {
        "initial_value": 0,
        "size": DEFAULT_SHM_SIZE,
    },

    "current_position": {
        "initial_value": 0,
        "size": DEFAULT_SHM_SIZE,
    },

    "target_position": {
        "initial_value": 0,
        "size": DEFAULT_SHM_SIZE,
    },

    # Caméra -> filtrage

    # Numéro de la dernière image publiée (-1 : aucune image encore).
    # Petite variable que le filtrage surveille pour ne relire l'image que si elle a changé.
    "frame_id": {
        "initial_value": -1,
        "size": 1024,
    },

    # Dernière image : dict (voir filtrage/camera_connection.py)
    #   frame_id, frame_id_camera, t_camera, t_reception, t_capture,
    #   exposure_ms, gain, saturee, nb_perdues_camera, image (numpy uint8 2D).
    # Les temps t_reception / t_capture sont en time.time() : horloge commune à tous les processus.
    # Mono8 1920x1200 ≈ 2,3 Mo une fois sérialisée.
    "camera_frame": {
        "initial_value": None,
        "size": 4 * DEFAULT_SHM_SIZE,
    },

    # Filtrage -> interface / stepper

    # Dernière mesure : dict (voir main_filtrage.py)
    #   résultats : diametre_um, coeur_um, decentrage_um, pente, haut_ok, diametre_ok, coeur_ok
    #   temps     : frame_id, t_capture, t_mesure, latence_ms, duree_traitement_ms,
    #               nb_images_sautees, nb_images_sautees_total
    "mesure_fibre": {
        "initial_value": None,
        "size": DEFAULT_SHM_SIZE,
    },

    # La fibre est-elle dans l'image ? Pour le balayage de la platine.
    "fibre_detectee": {
        "initial_value": {"detectee": False, "frame_id": -1, "t_capture": None},
        "size": 1024,
    },

    # Stepper -> filtrage / interface

    # État des platines Zaber (temps en time.time()).
    # Une mesure n'est utilisable pour corriger la position que si
    #   mesure["t_capture"] > t_fin_mouvement + temps de stabilisation.
    "etat_stepper": {
        "initial_value": {
            "en_mouvement": False,
            "t_debut_mouvement": None,
            "t_fin_mouvement": None,
            "duree_commande_ms": None,
        },
        "size": 4096,
    },

    # Interface -> stepper : dernière commande (voir Controle dans main_stepper.py).
    #   {"id": n, "action": "start" | "stop" | "jog" | "cible", ...}, exécutée une fois par id.
    "commande_stepper": {
        "initial_value": {"id": 0, "action": None},
        "size": 4096,
    },

    # Interface -> caméra : réglages demandés {"id": n, "exposure": ms, "gain": g, "frame_rate": fps,
    # "black_level": niveau} (seules les clés présentes sont appliquées). Les valeurs réellement
    # appliquées sont recopiées dans camera_frame.
    "reglages_camera": {
        "initial_value": {"id": 0},
        "size": 4096,
    },

    # Stepper -> interface : état de l'asservissement
    #   actif, etalonne, axe, px_par_um, cible_px, position_px, erreur_um, message, t.
    "etat_asservissement": {
        "initial_value": None,
        "size": 4096,
    },

    # main.py -> tous : arrêt demandé. Les programmes qui le surveillent s'arrêtent d'eux-mêmes
    # et ferment proprement leurs fichiers (vidéo, CSV) avant que main.py ne force l'arrêt.
    "arret_demande": {
        "initial_value": False,
        "size": 1024,
    },

}