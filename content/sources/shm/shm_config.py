DEFAULT_SHM_SIZE = 1024 * 1024  # 1 Mo

SHM_PREFIX = "auto-pos-shm"


SHARED_VARIABLES = {

    # Section : VARIABLES RELATIVES À LA CAMÉRA

    "camera_connecter": {
        "initial_value": False,  # TRUE si la caméra est bien connectée.
        "size": DEFAULT_SHM_SIZE,
    },

    "camera_running": {
        "initial_value": False,  # TRUE si l'acquisition est en cours.
        "size": DEFAULT_SHM_SIZE,
    },

    "camera_error": {
        "initial_value": "",  # Texte rapportant la dernière erreur en lien avec la caméra.
        "size": DEFAULT_SHM_SIZE,
    },

    "exposure_ms": {
        "initial_value": 0.0,  # Temps d'exposition de la caméra (ms).
        "size": DEFAULT_SHM_SIZE,
    },

    "gain": {
        "initial_value": 0.0,  # Gain de la caméra.
        "size": DEFAULT_SHM_SIZE,
    },

    "black_level": {
        "initial_value": 0.0,  # Niveau de noir.
        "size": DEFAULT_SHM_SIZE,
    },

    "contrast": {
        "initial_value": 0.0,  # Contraste exigé de la caméra.
        "size": DEFAULT_SHM_SIZE,
    },

    "um_per_pixel": {
        "initial_value": 0.0,  # Dimension en µm d'un pixel (supposé carré).
        "size": DEFAULT_SHM_SIZE,
    },

    "frame_rate": {
        "initial_value": 0.0,  # Nombre d'acquisitions par seconde.
        "size": DEFAULT_SHM_SIZE,
    },

    # Section : VARIABLES RELATIVES À L'IMAGE ACQUISE

    "is_image_ready": {
        "initial_value": False,  # TRUE si une image est capturée.
                                # FALSE quand elle est en traitement.
                                # Reprend TRUE lorsqu'une nouvelle image est chargée.
        "size": DEFAULT_SHM_SIZE,
    },

    "camera_frame": {
        "initial_value": None,  # Image captée depuis la caméra.
        "size": 10 * DEFAULT_SHM_SIZE,
    },

    "frame_id": {
        "initial_value": -1,  # ID de la dernière image captée depuis la caméra (-1 : aucune image).
        "size": DEFAULT_SHM_SIZE,
    },

    "image_width": {
        "initial_value": 0,  # Largeur de l'image.
        "size": DEFAULT_SHM_SIZE,
    },

    "image_height": {
        "initial_value": 0,  # Hauteur de l'image.
        "size": DEFAULT_SHM_SIZE,
    },


    # Section : VARIABLES RELATIVES AU TRAITEMENT (TEMPORAIRES IMAGINÉES)

    "traitement_profil_active": {
        "initial_value": False,  # TRUE active le traitement d'image par profil.
        "size": DEFAULT_SHM_SIZE,
    },

    "fiber_center": {
        "initial_value": None,  # Centre calculé de la fibre.
        "size": DEFAULT_SHM_SIZE,
    },

    "fiber_fit": {
        "initial_value": None,  # Contour détecté de la fibre sous forme de calcul
                                # qu'on pourra superposer si désiré dans l'interface.
        "size": 10 * DEFAULT_SHM_SIZE,
    },

    "decalage": {
        "initial_value": None,  # Centre de la fibre - centre de l'image, en mm (écrit par le filtrage).
                                # Positif : fibre trop basse. None : fibre non visible, ne pas bouger.
        "size": DEFAULT_SHM_SIZE,
    },

    "t_decalage": {
        "initial_value": None,  # Heure de capture (time.time()) de l'image qui a donné decalage.
        "size": 1024,
    },


    # Section : VARIABLES RELATIVES À LA PLATINE

    "connecte": {
        "initial_value": False,  # TRUE si les platines sont connectées au PC
                                # (écrit par main_stepper).
        "size": DEFAULT_SHM_SIZE,
    },

    "platine_active": {
        "initial_value": False,  # TRUE si l'utilisateur autorise les déplacements.
        "size": DEFAULT_SHM_SIZE,
    },

    "CIBLE_X": {
        "initial_value": 0.0,  # Coordonnée cible en X.
        "size": DEFAULT_SHM_SIZE,
    },

    "CIBLE_Y": {
        "initial_value": 0.0,  # Coordonnée cible en Y.
        "size": DEFAULT_SHM_SIZE,
    },

    "POS_x": {
        "initial_value": 0.0,  # Position actuelle en X (mm).
        "size": DEFAULT_SHM_SIZE,
    },

    "POS_y": {
        "initial_value": 0.0,  # Position actuelle en Y (mm).
        "size": DEFAULT_SHM_SIZE,
    },

    "offset_x": {
        "initial_value": 0.0,  # Décalage ajouté à la cible en X.
        "size": DEFAULT_SHM_SIZE,
    },

    "offset_y": {
        "initial_value": 0.0,  # Décalage ajouté à la cible en Y.
        "size": DEFAULT_SHM_SIZE,
    },

    "VITESSE": {
        "initial_value": 0.0,  # Vitesse de déplacement de la platine (mm/s).
        "size": DEFAULT_SHM_SIZE,
    },

    "X_MIN": {
        "initial_value": 0.0,  # Coordonnée minimale selon X pour le déplacement de la platine.
        "size": DEFAULT_SHM_SIZE,
    },

    "X_MAX": {
        "initial_value": 0.0,  # Coordonnée maximale selon X pour le déplacement de la platine.
        "size": DEFAULT_SHM_SIZE,
    },

    "Y_MIN": {
        "initial_value": 0.0,  # Coordonnée minimale selon Y pour le déplacement de la platine.
        "size": DEFAULT_SHM_SIZE,
    },

    "Y_MAX": {
        "initial_value": 0.0,  # Coordonnée maximale selon Y pour le déplacement de la platine.
        "size": DEFAULT_SHM_SIZE,
    },

    "current_position": {
        "initial_value": None,  # Position actuelle de la platine (x, y).
        "size": DEFAULT_SHM_SIZE,
    },

    "etat_asservissement": {
        "initial_value": None,  # Etat de l'asservissement de la platine.
        "size": DEFAULT_SHM_SIZE,
    },

    "etat_stepper": {
        "initial_value": None,  # Etat du stepper de la platine.
        "size": DEFAULT_SHM_SIZE,
    },

    "commande_stepper": {
        "initial_value": None,  # Commande envoyée au stepper de la platine.
        "size": DEFAULT_SHM_SIZE,
    },

    # Section : VARIABLES RELATIVES AU RESEAU DE NEURONES

    "predict_active": {
        "initial_value": False,  # TRUE active le traitement neuronal.
        "size": DEFAULT_SHM_SIZE,
    },

    "prediction_fibre": {
        "initial_value": None,
        "size": 4096,
    }
}