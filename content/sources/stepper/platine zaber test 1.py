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
    
    #Réglage de la vitesse en mm/s et pas m/s attention ne pas depasser la vitesse de la lumiere 
    VITESSE = 1.5
    platine_x.settings.set(BinarySettings.TARGET_SPEED, VITESSE, Units.VELOCITY_MILLIMETRES_PER_SECOND)
    platine_y.settings.set(BinarySettings.TARGET_SPEED, VITESSE, Units.VELOCITY_MILLIMETRES_PER_SECOND)

    # Homing
    print("Homing en cours...")
    platine_x.home()
    platine_y.home()
    print("Homing terminé")

    #Déplacement absolu (de 0 à 25mm)
    platine_x.move_absolute(10, Units.LENGTH_MILLIMETRES)
    platine_y.move_absolute(15, Units.LENGTH_MILLIMETRES)
    print("Déplacement absolu terminé")

    # Déplacement relatif (a voir ici pour le repositionnement en fonction de la camera je pense)
    platine_x.move_relative(0.2, Units.LENGTH_MILLIMETRES)
    platine_y.move_relative(0.2, Units.LENGTH_MILLIMETRES)
    print("Déplacement relatif terminé")
    
        # --- Aller vers une cible avec lecture de position en direct ---
    CIBLE_X = 15.0   # mm (entre 0 et 25)
    CIBLE_Y = 10.0   # mm (entre 0 et 25)

    # Chaque déplacement tourne dans son propre fil pour ne pas bloquer la lecture
    fil_x = threading.Thread(target=platine_x.move_absolute, args=(CIBLE_X, Units.LENGTH_MILLIMETRES))
    fil_y = threading.Thread(target=platine_y.move_absolute, args=(CIBLE_Y, Units.LENGTH_MILLIMETRES))
    fil_x.start()
    fil_y.start()

    # Lecture de la position tant qu'une platine bouge
    while fil_x.is_alive() or fil_y.is_alive():
        x = platine_x.get_position(Units.LENGTH_MILLIMETRES)
        y = platine_y.get_position(Units.LENGTH_MILLIMETRES)
        print(f"X = {x:7.3f} mm | Y = {y:7.3f} mm", end="\r")
        time.sleep(0.2)

    fil_x.join()
    fil_y.join()
    print("\nCible atteinte")

    # Lecture de la position
    x = platine_x.get_position(Units.LENGTH_MILLIMETRES)
    y = platine_y.get_position(Units.LENGTH_MILLIMETRES)
    print(f"Position finale : X = {x:.3f} mm, Y = {y:.3f} mm")


print("Connexion fermée")