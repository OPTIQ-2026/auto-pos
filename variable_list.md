**Liste des variables mises en commun avec leur nom**

*Pour bien communiquer entre les programmes, merci de respecter les noms des variables*.
*Pour l'instant il s'agit de noms tests, on les changera selon les choix communs si besoin et si conflit.*

**Variables relatives à la caméra :**

    • camera_connecter : TRUE si la camera est bien connectée.
    • camera_running : TRUE si l'acquisition est en cours.
    • camera_error : Text rapport de la derinière erreur en lien avec la caméra.
    • exposure_ms : Temps d'exposition de la caméra.
    • gain : Gain de la caméra.
    • black_level : Niveau de noir.
    • contrast : Constrate exigé de la caméra.
    • um_per_pixel : Dimension en µm d'un pixel (supposé carré).
    • frame_rate : Nombre d'acquisitions par seconde.

**Variables relatives à l'image acquise :**

    • is_image_ready : TRUE si une image est capturée, FALSE quand elle perd en traitement, redeviens TRUE lorsqu'une nouvelle image ets chargée.
    • current_image : Image captée depuis la caméra.
    • image_width : Largeur de l'image.
    • image_height : Hauteur de l'image.

**Variables relatives au traitement : *(temporaires imaginées)***

    • active : FALSE empeche au programme d'écrire sur CIBLE_X et CIBLE_Y (c'est équivalent au mode manuel), TRUE et le programme peut écrire dessus.
    • fiber_center : Centre calculé de la fibre
    • fiber_fit : Contour détecté de la fibre sous forme de calc qu'on pourra superposer si désiré dans l'interface.

**Variables relatives à la platine :**

    • connecte : TRUE si les platines sont connectées au PC (écrit par main_stepper)
    • active : TRUE si l'utilisateur autorise les déplacements.
    • CIBLE_X, CIBLE_Y : Coordonnées x et y cibles.
    • POS_x : position actuelle en X (mm).
    • POS_y : position actuelle en Y (mm).
    • offset_x : décalage ajouté à la cible en X.
    • offset_y : décalage ajouté à la cible en Y.
    • VITESSE : Vitesse de déplacement de la platine (mm/s).
    • X_MIN, X_MAX : Coordonnées maximales selon x pour le déplacement de la platine.
    • Y_MIN, Y_MAX : Coordonnées maximales selon y pour le déplacement de la platine.

**Variables relatives au réseau de neurones :**

    • predict_active : TRUE si la prédiction est activée, FALSE si elle est en pause. FALSE par défaut.
    • camera_frame : Image brute et informations de capture, fournies par le programme de la caméra. Le réseau utilise la dernière image disponible.
    • frame_id : Numéro de la dernière image publiée par la caméra. Le réseau le lit pour repérer les nouvelles images.
    • prediction_fibre : Résultat publié par le réseau. Vaut None si le réseau est en pause ou n’a pas encore de résultat.
    • fiber_center : Hauteur estimée du cœur de la fibre en pixels dans l’image brute. Vaut None si la prédiction a échoué.
    • frame_id : Numéro de l’image utilisée pour cette prédiction.
    • t_capture : Instant de capture de l’image, en secondes.
    • t_prediction : Instant de fin du calcul, en secondes.
    • error : Message d’erreur si la prédiction a échoué, sinon None.