DEFAULT_SHM_SIZE = 1024 * 1024  # 1 Mo

SHM_PREFIX = "auto-pos-shm"

# Everything here is for illustrative purposes.

SHARED_VARIABLES = {
    "camera_state": {
        "initial_value": False,
        "size": DEFAULT_SHM_SIZE,
    },

    "gain": {
        "initial_value": 20.0,
        "size": DEFAULT_SHM_SIZE,
    },

    "exposure": {
        "initial_value": 0,
        "size": DEFAULT_SHM_SIZE,
    },

    "zoom_value": {
        "initial_value": 0,
        "size": DEFAULT_SHM_SIZE,
    },

    "snapshot_image": {
        "initial_value": None,
        "size": 10 * DEFAULT_SHM_SIZE,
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

    # Dernière image : tuple (frame_id, t en s, image numpy uint8 2D).
    # Mono8 1920x1200 ≈ 2,3 Mo une fois sérialisée.
    "camera_frame": {
        "initial_value": None,
        "size": 4 * DEFAULT_SHM_SIZE,
    },

    # Filtrage -> interface / stepper

    # Dernière mesure : dict (frame_id, t, diametre_um, coeur_um, decentrage_um, pente, ...).
    "mesure_fibre": {
        "initial_value": None,
        "size": DEFAULT_SHM_SIZE,
    },

}
