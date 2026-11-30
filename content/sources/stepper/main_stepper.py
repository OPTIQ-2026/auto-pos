"""
main_stepper.py

Boucle fermée : garde la fibre sur une ligne cible de l'image en déplaçant une platine Zaber.

Déroulement :
    1. Connexion aux platines (mêmes appels que "platine zaber test 1.py").
    2. Attente des premières mesures valides du filtrage.
    3. Étalonnage automatique : chaque axe est déplacé de PAS_ETALONNAGE_UM puis ramené.
       L'axe qui fait le plus bouger la fibre dans l'image est retenu, avec son sens
       et son rapport px / µm.
    4. Boucle pas à pas, jusqu'à CTRL+C :
         - moyenne (médiane) de NB_MESURES images prises après stabilisation,
         - erreur = position mesurée - cible,
         - si |erreur| < ZONE_MORTE_UM : on ne bouge pas,
         - sinon déplacement de GAIN_BOUCLE x erreur (limité à PAS_MAX_UM),
         - chaque déplacement est encadré par shm.mouvement() (publie etat_stepper).

Sécurités : pas maximal par correction, déplacement total limité à DEPLACEMENT_MAX_UM
depuis la position de départ, aucun mouvement si la mesure n'est pas fiable.

Chaque cycle est enregistré dans stepper/journal/journal_<date>.csv (séparateur ;).
"""

import csv
import os
import statistics
import time

import stepper_to_shm_header as shm


# PARAMÈTRES

# connexion Zaber
PORT = "COM6"
VITESSE_MM_S = 1.5
AXES = {"x": 0, "y": 1}      # nom -> indice dans detect_devices() (échanger 0 et 1 si besoin)
HOMING = False               # True : homing au démarrage (la platine part à 0, la fibre sort de l'image !)

# ce qu'on asservit
POSITION_ASSERVIE = "y_centre_px"   # centre de la fibre ; "y_coeur_centre_px" pour le centre du cœur
CIBLE_PX = None                     # ligne cible dans l'image ; None = milieu de l'image

# étalonnage automatique
PAS_ETALONNAGE_UM = 10       # 10 µm ≈ 60 px avec le grossissement actuel
AXE_IMPOSE = None            # "x" ou "y" pour ne pas tester les deux axes

# boucle
NB_MESURES = 3               # images moyennées par cycle (médiane)
STABILISATION_S = 0.2        # attente après un mouvement avant d'accepter une image (à mesurer sur le banc)
ZONE_MORTE_UM = 0.5          # en dessous, on ne corrige pas (bruit de mesure)
GAIN_BOUCLE = 0.6            # fraction de l'erreur corrigée à chaque pas (< 1 pour ne pas dépasser)
PAS_MAX_UM = 20              # déplacement maximal par correction
DEPLACEMENT_MAX_UM = 300     # déplacement total maximal depuis le départ (sécurité)
TIMEOUT_MESURE_S = 5         # sans mesure valide pendant ce temps : on ne bouge pas et on réessaie
ATTENTE_CYCLE_S = 0.05       # pause entre deux cycles quand la fibre est dans la zone morte


# PLATINES ZABER

class Platines:
    """Les deux platines Zaber, positions et déplacements en µm."""

    def __init__(self, port=PORT):
        from zaber_motion import Units
        from zaber_motion.binary import BinarySettings, Connection

        self.Units = Units
        self.connexion = Connection.open_serial_port(port)
        appareils = self.connexion.detect_devices()
        print(f"{len(appareils)} platine(s) détectée(s)")
        if len(appareils) < len(AXES):
            raise RuntimeError(f"{len(AXES)} platines attendues, {len(appareils)} détectée(s).")
        self.platines = {nom: appareils[i] for nom, i in AXES.items()}

        for p in self.platines.values():
            p.settings.set(BinarySettings.TARGET_SPEED, VITESSE_MM_S, Units.VELOCITY_MILLIMETRES_PER_SECOND)
        if HOMING:
            print("Homing en cours...")
            for p in self.platines.values():
                p.home()

    def deplacer(self, axe, um):
        """Déplacement relatif bloquant (rend la main une fois le mouvement fini)."""
        self.platines[axe].move_relative(um / 1000, self.Units.LENGTH_MILLIMETRES)

    def position(self, axe):
        """Position actuelle (µm)."""
        return self.platines[axe].get_position(self.Units.LENGTH_MILLIMETRES) * 1000

    def close(self):
        self.connexion.close()


# OUTILS

def publier_position(platines):
    """Écrit current_position = {"x": µm, "y": µm} dans la SHM."""
    shm.set("current_position", {axe: platines.position(axe) for axe in AXES})


def deplacer(platines, axe, um):
    """Déplacement encadré par shm.mouvement() (etat_stepper), puis publication de la position."""
    with shm.mouvement():
        platines.deplacer(axe, um)
    publier_position(platines)


def mesurer(n=NB_MESURES, timeout_s=TIMEOUT_MESURE_S):
    """
    Médiane de la position de la fibre sur n images différentes, prises après le dernier
    mouvement + STABILISATION_S, non saturées et avec une position fiable.

    Returns:
        tuple: (position px, hauteur de l'image), ou (None, None) si pas assez de mesures à temps.
    """
    vues, positions, hauteur = set(), [], None
    debut = time.time()
    while len(positions) < n:
        if time.time() - debut > timeout_s:
            return None, None
        m = shm.get("mesure_fibre")
        if m is None or m["frame_id"] in vues:
            time.sleep(0.005)
            continue
        vues.add(m["frame_id"])
        if m["saturee"] or not shm.mesure_utilisable(m, STABILISATION_S):
            continue
        y = m[POSITION_ASSERVIE]
        if y != y:              # nan : mesure pas fiable
            continue
        positions.append(y)
        hauteur = m["hauteur_image"]
    return statistics.median(positions), hauteur


def etalonner(platines):
    """
    Déplace chaque axe de +PAS_ETALONNAGE_UM puis le ramène, et regarde de combien la fibre bouge.

    Returns:
        tuple: (axe, px_par_um) de l'axe qui déplace la fibre dans l'image (px_par_um signé).
    """
    axes = [AXE_IMPOSE] if AXE_IMPOSE else list(AXES)
    resultats = {}
    for axe in axes:
        y0, _ = mesurer(timeout_s=30)
        if y0 is None:
            raise RuntimeError("Pas de mesure valide pour l'étalonnage (fibre visible ? filtrage lancé ?)")
        deplacer(platines, axe, PAS_ETALONNAGE_UM)
        y1, _ = mesurer(timeout_s=30)
        deplacer(platines, axe, -PAS_ETALONNAGE_UM)
        if y1 is None:
            raise RuntimeError(f"Fibre perdue après le déplacement de l'axe {axe} pendant l'étalonnage.")
        resultats[axe] = (y1 - y0) / PAS_ETALONNAGE_UM
        print(f"[stepper] étalonnage axe {axe} : {y1 - y0:+.1f} px pour {PAS_ETALONNAGE_UM} µm "
              f"-> {resultats[axe]:+.3f} px/µm", flush=True)

    axe = max(resultats, key=lambda a: abs(resultats[a]))
    if abs(resultats[axe]) < 0.05:
        raise RuntimeError("Aucun axe ne déplace la fibre dans l'image : vérifier le montage.")
    print(f"[stepper] axe asservi : {axe} ({resultats[axe]:+.3f} px/µm, "
          f"soit {1 / abs(resultats[axe]):.4f} µm/px)", flush=True)
    return axe, resultats[axe]


def ouvrir_journal():
    """Crée stepper/journal/journal_<date>.csv et renvoie le fichier ouvert."""
    dossier = os.path.join(os.path.dirname(os.path.abspath(__file__)), "journal")
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, time.strftime("journal_%Y%m%d_%H%M%S.csv"))
    print(f"Journal du stepper : {chemin}")
    return open(chemin, "w", newline="", encoding="utf-8")


# BOUCLE FERMÉE

def boucle(platines):
    """Étalonnage puis asservissement de la position de la fibre, jusqu'à CTRL+C."""
    publier_position(platines)

    axe, px_par_um = etalonner(platines)
    depart_um = platines.position(axe)

    fichier = ouvrir_journal()
    colonnes = ["t", "position_px", "cible_px", "erreur_um", "commande_um",
                "position_platine_um", "duree_cycle_ms", "duree_commande_ms"]
    journal = csv.DictWriter(fichier, fieldnames=colonnes, delimiter=";")
    journal.writeheader()

    try:
        while True:
            debut = time.time()
            y, hauteur = mesurer()
            if y is None:
                print("[stepper] pas de mesure fiable, aucun mouvement", flush=True)
                continue

            cible = CIBLE_PX if CIBLE_PX is not None else hauteur / 2
            erreur_um = (y - cible) / px_par_um          # déplacement qui a amené la fibre là
            commande_um = 0.0
            duree_commande_ms = None

            if abs(erreur_um) >= ZONE_MORTE_UM:
                commande_um = -GAIN_BOUCLE * erreur_um
                commande_um = max(-PAS_MAX_UM, min(PAS_MAX_UM, commande_um))

                total = platines.position(axe) + commande_um - depart_um
                if abs(total) > DEPLACEMENT_MAX_UM:
                    raise RuntimeError(f"Sécurité : la correction emmènerait la platine à {total:+.1f} µm "
                                       f"du départ (max {DEPLACEMENT_MAX_UM} µm). Arrêt.")

                deplacer(platines, axe, commande_um)
                duree_commande_ms = shm.get("etat_stepper")["duree_commande_ms"]

            position_platine = platines.position(axe)
            duree_cycle_ms = (time.time() - debut) * 1000
            journal.writerow({
                "t": debut, "position_px": y, "cible_px": cible, "erreur_um": erreur_um,
                "commande_um": commande_um, "position_platine_um": position_platine,
                "duree_cycle_ms": duree_cycle_ms, "duree_commande_ms": duree_commande_ms,
            })
            fichier.flush()
            print(f"[stepper] erreur {erreur_um:+7.2f} µm | commande {commande_um:+7.2f} µm | "
                  f"cycle {duree_cycle_ms:6.0f} ms", flush=True)

            if commande_um == 0.0:
                time.sleep(ATTENTE_CYCLE_S)
    finally:
        fichier.close()


def main():
    print("Lancement du controle platine")
    platines = Platines()
    try:
        boucle(platines)
    finally:
        platines.close()


if __name__ == "__main__":
    main()
