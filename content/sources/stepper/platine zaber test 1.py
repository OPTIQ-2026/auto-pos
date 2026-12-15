from zaber_motion import Units
from zaber_motion.binary import Connection, BinarySettings
import stepper_to_shm_header as shm

PORT = "COM5"        # à vérifier dans le Gestionnaire de périphériques
MM = Units.LENGTH_MILLIMETRES
MM_S = Units.VELOCITY_MILLIMETRES_PER_SECOND


# def lire_shm(nom, defaut):
#     """Lit une variable du shm, ou renvoie la valeur par défaut si elle manque."""
#     try:
#         return shm.get(nom)
#     except Exception:
#         print(f"Variable '{nom}' absente du header, valeur par défaut : {defaut}")
#         return defaut


# def ecrire_shm(nom, valeur):
#     try:
#         shm.set(nom, valeur)
#     except Exception:
#         pass   # un souci de shm ne doit pas arrêter les platines


def afficher(titre):
    x, y = platine_x.get_position(MM), platine_y.get_position(MM)
    ecrire_shm("pos_x", x)
    ecrire_shm("pos_y", y)
    print(f"{titre} : X = {x:.3f} mm, Y = {y:.3f} mm")


def aller(platine, nom, cible, relatif=False):
    """Déplace une platine en vérifiant la course. Ne plante jamais."""
    try:
        position = platine.get_position(MM)
        arrivee = position + cible if relatif else cible
        if not 0 <= arrivee <= course[nom]:
            print(f"{nom.upper()} : {arrivee:.3f} mm hors course (0 à {course[nom]:.2f}), refusé")
            return
        if relatif:
            platine.move_relative(cible, MM)
        else:
            platine.move_absolute(cible, MM)
    except Exception as e:
        print(f"{nom.upper()} : déplacement impossible : {e}")


# --- Variables lues depuis le shm ---
ACTIVE = lire_shm("active", False)
HOMING = lire_shm("homing", False)
VITESSE = lire_shm("vitesse", 0.5)
PAS = lire_shm("pas", 0.1)
CIBLE_X = lire_shm("cible_x", 10.0) + lire_shm("offset_x", 0.0)
CIBLE_Y = lire_shm("cible_y", 10.0) + lire_shm("offset_y", 0.0)

connexion = None
try:
    connexion = Connection.open_serial_port(PORT)

    appareils = connexion.detect_devices()
    print(f"{len(appareils)} platine(s) détectée(s)")
    if len(appareils) < 2:
        raise RuntimeError("2 platines attendues : vérifier l'alimentation et le câble de chaînage")

    platine_x = appareils[0]   # échanger 0 et 1 si X et Y sont inversés
    platine_y = appareils[1]
    ecrire_shm("connecte", True)

    # Course réelle de chaque platine (25,4 mm pour une T-LSM025A)
    course = {}
    for nom, p in (("x", platine_x), ("y", platine_y)):
        try:
            course[nom] = p.settings.get(BinarySettings.MAXIMUM_POSITION, MM)
        except Exception:
            course[nom] = 25.0
    print(f"Course : X = {course['x']:.2f} mm, Y = {course['y']:.2f} mm")

    # Vitesse
    for nom, p in (("x", platine_x), ("y", platine_y)):
        try:
            p.settings.set(BinarySettings.TARGET_SPEED, VITESSE, MM_S)
        except Exception as e:
            print(f"{nom.upper()} : vitesse non appliquée : {e}")
    afficher("Départ")

    if not ACTIVE:
        print("active = False dans le header : aucun déplacement")
    else:
        if HOMING:
            print("Homing en cours (les platines vont en butée)...")
            try:
                platine_x.home()
                platine_y.home()
            except Exception as e:
                print(f"Homing impossible : {e}")
            afficher("Après homing")

        aller(platine_x, "x", CIBLE_X)
        aller(platine_y, "y", CIBLE_Y)
        afficher("Cible atteinte")

        aller(platine_x, "x", PAS, relatif=True)
        aller(platine_y, "y", PAS, relatif=True)
        afficher("Après relatif")

except KeyboardInterrupt:
    print("Arrêt demandé")
    try:
        platine_x.stop()
        platine_y.stop()
    except Exception:
        pass
except Exception as e:
    print(f"Erreur : {e}")
   
finally:
    ecrire_shm("connecte", False)
    if connexion is not None:
        connexion.close()
    print("Connexion fermée")
