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

}