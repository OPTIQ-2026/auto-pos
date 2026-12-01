import threading
import time

from zaber_motion import Units
from zaber_motion.binary import Connection, BinarySettings

#  RÉGLAGES (arrete de croire que c'est h24 port 5)
PORT = "COM6"

with Connection.open_serial_port(PORT) as connexion:

    # Détection des platines (voir code de renumerotation)
    appareils = connexion.detect_devices()
    print(f"{len(appareils)} platine(s) détectée(s)")

    #attribution (a voir en fontion de ou es x ou y je dois juste échanger le 0 et le 1)
    platine_x = appareils[0]
    platine_y = appareils[1]
    
        # Limite
    X_MIN, X_MAX = 2.0, 20.0
    Y_MIN, Y_MAX = 2.0, 20.0

    platine_x.settings.set(BinarySettings.MINIMUM_POSITION, X_MIN, Units.LENGTH_MILLIMETRES)
    platine_x.settings.set(BinarySettings.MAXIMUM_POSITION, X_MAX, Units.LENGTH_MILLIMETRES)
    platine_y.settings.set(BinarySettings.MINIMUM_POSITION, Y_MIN, Units.LENGTH_MILLIMETRES)
    platine_y.settings.set(BinarySettings.MAXIMUM_POSITION, Y_MAX, Units.LENGTH_MILLIMETRES)

    # Relecture pour vérifier la pos 
    for nom, p in (("X", platine_x), ("Y", platine_y)):
        mini = p.settings.get(BinarySettings.MINIMUM_POSITION, Units.LENGTH_MILLIMETRES)
        maxi = p.settings.get(BinarySettings.MAXIMUM_POSITION, Units.LENGTH_MILLIMETRES)
        print(f"{nom} : limites {mini:.2f} à {maxi:.2f} mm")
    
    #Réglage de la vitesse en mm/s et pas m/s attention ne pas depasser la vitesse de la lumiere 
    VITESSE = 0.5
    platine_x.settings.set(BinarySettings.TARGET_SPEED, VITESSE, Units.VELOCITY_MILLIMETRES_PER_SECOND)
    platine_y.settings.set(BinarySettings.TARGET_SPEED, VITESSE, Units.VELOCITY_MILLIMETRES_PER_SECOND)

    # Homing
    #print("Homing en cours...")
    #platine_x.home()
    #platine_y.home()
    #print("Homing terminé")

    #Déplacement absolu (de 0 à 25mm)
    #platine_x.move_absolute(10, Units.LENGTH_MILLIMETRES)
    #platine_y.move_absolute(15, Units.LENGTH_MILLIMETRES)
    #print("Déplacement absolu terminé")
    
        # target voir acquisition de la pos a integrer ici
    CIBLE_X = 15.0   # entre 0 et 25
    CIBLE_Y = 10.0   # entre 0 et 25

    platine_x.move_absolute(CIBLE_X, Units.LENGTH_MILLIMETRES)
    platine_y.move_absolute(CIBLE_Y, Units.LENGTH_MILLIMETRES)

    x = platine_x.get_position(Units.LENGTH_MILLIMETRES)
    y = platine_y.get_position(Units.LENGTH_MILLIMETRES)
    print(f"Position atteinte : X = {x:.3f} mm, Y = {y:.3f} mm")

    # Déplacement relatif (a voir ici pour le correction de la pos en fonction de la camera je pense)
    #platine_x.move_relative(0.2, Units.LENGTH_MILLIMETRES)
    #platine_y.move_relative(0.2, Units.LENGTH_MILLIMETRES)
    #print("Déplacement relatif terminé")

    # Lecture de la position encore
    x = platine_x.get_position(Units.LENGTH_MILLIMETRES)
    y = platine_y.get_position(Units.LENGTH_MILLIMETRES)
    print(f"Position finale : X = {x:.3f} mm, Y = {y:.3f} mm")



print("Connexion fermée")
