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

Chaque cycle (étalonnage compris) est enregistré dans stepper/journal/journal_<date>.csv (séparateur ;)
avec tous les temps de la chaîne de rétroaction : capture des images utilisées, fin du filtrage,
décision, début et fin du mouvement (voir la classe Journal). Avec filtrage/mesures/mesures_<date>.csv
(une ligne par image, même horloge time.time()), on peut reconstruire le retard et la réponse de la platine.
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
    """
    Déplacement encadré par shm.mouvement() (etat_stepper), puis publication de la position.

    Returns:
        dict: etat_stepper après le mouvement (t_debut_mouvement, t_fin_mouvement, duree_commande_ms).
    """
    with shm.mouvement():
        platines.deplacer(axe, um)
    publier_position(platines)
    return shm.get("etat_stepper")


def mesurer(n=NB_MESURES, timeout_s=TIMEOUT_MESURE_S):
    """
    Médiane de la position de la fibre sur n images différentes, prises après le dernier
    mouvement + STABILISATION_S, non saturées et avec une position fiable.

    Returns:
        tuple: (position px, hauteur de l'image, infos), ou (None, None, None) si pas assez
            de mesures à temps. infos = frame_ids utilisés, t_capture de la première et de la
            dernière image, t_mesure de la dernière, t_mesures_pretes (time.time()).
    """
    vues, utilisees, hauteur = set(), [], None
    debut = time.time()
    while len(utilisees) < n:
        if time.time() - debut > timeout_s:
            return None, None, None
        m = shm.get("mesure_fibre")
        if m is None or m["frame_id"] in vues:
            time.sleep(0.005)
            continue
        vues.add(m["frame_id"])
        if m["saturee"] or not shm.mesure_utilisable(m, STABILISATION_S):
            continue
        if m[POSITION_ASSERVIE] != m[POSITION_ASSERVIE]:     # nan : mesure pas fiable
            continue
        utilisees.append(m)
        hauteur = m["hauteur_image"]

    infos = {
        "frame_ids": "|".join(str(m["frame_id"]) for m in utilisees),
        "t_capture_premiere": utilisees[0]["t_capture"],
        "t_capture_derniere": utilisees[-1]["t_capture"],
        "t_mesure_derniere": utilisees[-1]["t_mesure"],
        "t_mesures_pretes": time.time(),
    }
    return statistics.median(m[POSITION_ASSERVIE] for m in utilisees), hauteur, infos


class Journal:
    """
    stepper/journal/journal_<date>.csv (séparateur ;), une ligne par cycle, écrite tout de suite.
    Tous les temps t_... sont en time.time(), la même horloge que les CSV du filtrage.

    Colonnes de temps, dans l'ordre de la chaîne de rétroaction :
        t_debut_cycle       début de l'attente des mesures
        t_capture_premiere  capture de la première image utilisée
        t_capture_derniere  capture de la dernière image utilisée (l'information la plus récente)
        t_mesure_derniere   fin du filtrage de cette image
        t_mesures_pretes    les NB_MESURES images sont là, on décide
        t_debut_mouvement   commande envoyée à la Zaber
        t_fin_mouvement     la Zaber rend la main (mouvement fini)

    Durées calculées (ms) :
        attente_mesures_ms    t_mesures_pretes - t_debut_cycle (stabilisation + cadence + filtrage)
        retard_info_ms        t_mesures_pretes - t_capture_derniere (âge de l'information à la décision)
        retard_correction_ms  t_fin_mouvement - t_capture_derniere (de la capture à la correction faite)
        duree_commande_ms     t_fin_mouvement - t_debut_mouvement (série + mouvement)
        duree_cycle_ms        fin du cycle - t_debut_cycle

    type : "etalonnage" (pas connu de l'étalonnage), "correction" ou "zone_morte" (pas de mouvement).
    """

    COLONNES = [
        "type", "axe",
        "position_px", "cible_px", "erreur_um", "commande_um", "position_platine_um",
        "frame_ids",
        "t_debut_cycle", "t_capture_premiere", "t_capture_derniere", "t_mesure_derniere",
        "t_mesures_pretes", "t_debut_mouvement", "t_fin_mouvement",
        "attente_mesures_ms", "retard_info_ms", "retard_correction_ms", "duree_commande_ms", "duree_cycle_ms",
    ]

    def __init__(self):
        dossier = os.path.join(os.path.dirname(os.path.abspath(__file__)), "journal")
        os.makedirs(dossier, exist_ok=True)
        chemin = os.path.join(dossier, time.strftime("journal_%Y%m%d_%H%M%S.csv"))
        print(f"Journal du stepper : {chemin}")
        self.fichier = open(chemin, "w", newline="", encoding="utf-8")
        self.ecrivain = csv.DictWriter(self.fichier, fieldnames=self.COLONNES, delimiter=";", restval="")
        self.ecrivain.writeheader()

    def ecrire(self, t_debut_cycle, infos=None, etat=None, **valeurs):
        """Écrit une ligne : valeurs + temps de la mesure (infos) et du mouvement (etat), durées calculées."""
        fin = time.time()
        ligne = dict(valeurs, t_debut_cycle=t_debut_cycle, duree_cycle_ms=(fin - t_debut_cycle) * 1000)
        if infos:
            ligne.update(infos)
            ligne["attente_mesures_ms"] = (infos["t_mesures_pretes"] - t_debut_cycle) * 1000
            ligne["retard_info_ms"] = (infos["t_mesures_pretes"] - infos["t_capture_derniere"]) * 1000
        if etat:
            ligne["t_debut_mouvement"] = etat["t_debut_mouvement"]
            ligne["t_fin_mouvement"] = etat["t_fin_mouvement"]
            ligne["duree_commande_ms"] = etat["duree_commande_ms"]
            if infos:
                ligne["retard_correction_ms"] = (etat["t_fin_mouvement"] - infos["t_capture_derniere"]) * 1000
        self.ecrivain.writerow(ligne)
        self.fichier.flush()

    def close(self):
        self.fichier.close()


def etalonner(platines, journal):
    """
    Déplace chaque axe de +PAS_ETALONNAGE_UM puis le ramène, et regarde de combien la fibre bouge.
    Les pas sont écrits dans le journal (type "etalonnage") : ce sont des échelons connus,
    utiles pour mesurer la réponse de la platine dans les CSV.

    Returns:
        tuple: (axe, px_par_um) de l'axe qui déplace la fibre dans l'image (px_par_um signé).
    """
    axes = [AXE_IMPOSE] if AXE_IMPOSE else list(AXES)
    resultats = {}
    for axe in axes:
        for pas in (PAS_ETALONNAGE_UM, -PAS_ETALONNAGE_UM):
            debut = time.time()
            y, _, infos = mesurer(timeout_s=30)
            if y is None:
                raise RuntimeError(f"Pas de mesure valide pendant l'étalonnage de l'axe {axe} "
                                   "(fibre visible ? filtrage lancé ?)")
            if pas > 0:
                y0 = y
            else:
                resultats[axe] = (y - y0) / PAS_ETALONNAGE_UM
            etat = deplacer(platines, axe, pas)
            journal.ecrire(debut, infos, etat, type="etalonnage", axe=axe, position_px=y,
                           commande_um=pas, position_platine_um=platines.position(axe))
        print(f"[stepper] étalonnage axe {axe} : {resultats[axe] * PAS_ETALONNAGE_UM:+.1f} px "
              f"pour {PAS_ETALONNAGE_UM} µm -> {resultats[axe]:+.3f} px/µm", flush=True)

    axe = max(resultats, key=lambda a: abs(resultats[a]))
    if abs(resultats[axe]) < 0.05:
        raise RuntimeError("Aucun axe ne déplace la fibre dans l'image : vérifier le montage.")
    print(f"[stepper] axe asservi : {axe} ({resultats[axe]:+.3f} px/µm, "
          f"soit {1 / abs(resultats[axe]):.4f} µm/px)", flush=True)
    return axe, resultats[axe]


# BOUCLE FERMÉE

def boucle(platines):
    """Étalonnage puis asservissement de la position de la fibre, jusqu'à CTRL+C."""
    publier_position(platines)
    journal = Journal()
    try:
        axe, px_par_um = etalonner(platines, journal)
        depart_um = platines.position(axe)

        while True:
            debut = time.time()
            y, hauteur, infos = mesurer()
            if y is None:
                print("[stepper] pas de mesure fiable, aucun mouvement", flush=True)
                continue

            cible = CIBLE_PX if CIBLE_PX is not None else hauteur / 2
            erreur_um = (y - cible) / px_par_um          # déplacement qui a amené la fibre là
            commande_um = 0.0
            etat = None

            if abs(erreur_um) >= ZONE_MORTE_UM:
                commande_um = -GAIN_BOUCLE * erreur_um
                commande_um = max(-PAS_MAX_UM, min(PAS_MAX_UM, commande_um))

                total = platines.position(axe) + commande_um - depart_um
                if abs(total) > DEPLACEMENT_MAX_UM:
                    raise RuntimeError(f"Sécurité : la correction emmènerait la platine à {total:+.1f} µm "
                                       f"du départ (max {DEPLACEMENT_MAX_UM} µm). Arrêt.")

                etat = deplacer(platines, axe, commande_um)

            journal.ecrire(debut, infos, etat, type="correction" if etat else "zone_morte", axe=axe,
                           position_px=y, cible_px=cible, erreur_um=erreur_um, commande_um=commande_um,
                           position_platine_um=platines.position(axe))
            retard = f" | retard capture->correction {(etat['t_fin_mouvement'] - infos['t_capture_derniere']) * 1000:5.0f} ms" if etat else ""
            print(f"[stepper] erreur {erreur_um:+7.2f} µm | commande {commande_um:+7.2f} µm | "
                  f"cycle {(time.time() - debut) * 1000:5.0f} ms{retard}", flush=True)

            if etat is None:
                time.sleep(ATTENTE_CYCLE_S)
    finally:
        journal.close()


def main():
    print("Lancement du controle platine")
    platines = Platines()
    try:
        boucle(platines)
    finally:
        platines.close()


if __name__ == "__main__":
    main()
