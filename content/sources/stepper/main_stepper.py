"""
main_stepper.py

Boucle fermée : garde la fibre au centre de l'image en déplaçant une platine Zaber.
L'écart à corriger est la variable decalage, écrite par le filtrage.

Déroulement :
    1. Connexion aux platines (mêmes appels que "platine zaber test 1.py").
    2. Attente de l'autorisation de bouger (platine_active) ; le centrage part alors tout seul
       (ou à la commande "start" de l'interface si ASSERVISSEMENT_AU_DEMARRAGE = False).
    3. Étalonnage automatique : chaque axe est déplacé de PAS_ETALONNAGE_UM puis ramené.
       L'axe qui fait le plus bouger la fibre dans l'image est retenu, avec son sens
       et son rapport (déplacement de la fibre dans l'image / déplacement de la platine).
    4. Boucle pas à pas, jusqu'à CTRL+C :
         - erreur = médiane de decalage sur NB_MESURES images prises après stabilisation,
         - si |erreur| < ZONE_MORTE_UM : on ne bouge pas,
         - sinon déplacement de GAIN_BOUCLE x erreur (limité à PAS_MAX_UM),
         - chaque déplacement est encadré par shm.mouvement() (publie etat_stepper).

Sécurités : pas maximal par correction, déplacement total limité à DEPLACEMENT_MAX_UM
depuis la position de départ, aucun mouvement si la mesure n'est pas fiable
ou si platine_active est False.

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
PORT = "COM8"                # adaptateur FTDI de la Zaber (le numéro change selon le port USB)
VITESSE_MM_S = 1.5
AXES = {"x": 0, "y": 1}      # nom -> indice dans detect_devices() (échanger 0 et 1 si besoin)
HOMING = False               # True : homing au démarrage (la platine part à 0, la fibre sort de l'image !)

# étalonnage automatique
PAS_ETALONNAGE_UM = 10
RAPPORT_MIN = 0.2            # en dessous, l'axe ne déplace pas la fibre dans l'image (normal : environ 1)
AXE_IMPOSE = "y"             # seul axe qui déplace la fibre dans l'image ; None : tester les deux

# boucle
NB_MESURES = 3               # images moyennées par cycle (médiane)
STABILISATION_S = 0.2        # attente après un mouvement avant d'accepter une image (à mesurer sur le banc)
ZONE_MORTE_UM = 0.5          # en dessous, on ne corrige pas (bruit de mesure)
GAIN_BOUCLE = 0.6            # fraction de l'erreur corrigée à chaque pas (< 1 pour ne pas dépasser)
PAS_MAX_UM = 50              # déplacement maximal par correction
DEPLACEMENT_MAX_UM = 2000     # déplacement total maximal depuis le départ (sécurité)
TIMEOUT_MESURE_S = 5         # sans mesure valide pendant ce temps : on ne bouge pas et on réessaie
ATTENTE_CYCLE_S = 0.05       # pause entre deux cycles quand la fibre est dans la zone morte

# pilotage par l'interface
ATTENDRE_AUTORISATION = True         # False : bouge sans attendre platine_active
ASSERVISSEMENT_AU_DEMARRAGE = True   # True : dès l'autorisation ; False : on attend la commande "start"
PAS_MANUEL_MAX_UM = 500              # déplacement manuel maximal par clic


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

        self.attendre_libres()
        for p in self.utiles().values():
            p.settings.set(BinarySettings.TARGET_SPEED, VITESSE_MM_S, Units.VELOCITY_MILLIMETRES_PER_SECOND)
        if HOMING:
            print("Homing en cours...")
            for p in self.platines.values():
                p.home()

        # course de chaque platine (25,4 mm pour une T-LSM025A) : la Zaber refuse d'aller au-delà
        self.course_um = {nom: p.settings.get(BinarySettings.MAXIMUM_POSITION, Units.LENGTH_MILLIMETRES) * 1000
                          for nom, p in self.platines.items()}
        for nom in self.platines:
            print(f"  platine {nom} : position {self.position(nom):.1f} µm sur {self.course_um[nom]:.1f} µm")

    def utiles(self):
        """Platines utilisées : celle de AXE_IMPOSE, ou toutes."""
        return {AXE_IMPOSE: self.platines[AXE_IMPOSE]} if AXE_IMPOSE else self.platines

    def attendre_libres(self):
        """Attend que les platines soient libres (bouton manuel tourné : elles refusent les commandes)."""
        annonce = None
        while True:
            occupees = [nom for nom, p in self.utiles().items() if p.is_busy()]
            if occupees != annonce and (occupees or annonce):
                message = (f"platine {', '.join(occupees)} occupée : remettre sa molette au centre" if occupees
                           else "platines libres")
                print(f"[stepper] {message}", flush=True)
                shm.set("etat_asservissement", {"actif": False, "axe": None, "message": message})
            if not occupees:
                return
            annonce = occupees
            time.sleep(0.5)

    def dans_la_course(self, axe, um):
        """True si un déplacement relatif de um reste entre 0 et la course de la platine."""
        return 0 <= self.position(axe) + um <= self.course_um[axe]

    def deplacer(self, axe, um):
        """Déplacement relatif bloquant (rend la main une fois le mouvement fini)."""
        self.platines[axe].move_relative(um / 1000, self.Units.LENGTH_MILLIMETRES)

    def position(self, axe):
        """Position actuelle (µm)."""
        return self.platines[axe].get_position(self.Units.LENGTH_MILLIMETRES) * 1000

    def close(self):
        self.connexion.close()


# OUTILS

def autorise():
    """True si l'utilisateur autorise les déplacements."""
    return not ATTENDRE_AUTORISATION or bool(shm.get("platine_active"))


def verifier_autorisation():
    if not autorise():
        raise RuntimeError("déplacements non autorisés (platine_active)")


def publier_position(platines):
    """Écrit current_position (µm), POS_x et POS_y (mm) dans la SHM, et garde platines.positions (µm)."""
    platines.positions = {axe: platines.position(axe) for axe in AXES}
    shm.set("current_position", platines.positions)
    shm.set("POS_x", platines.positions["x"] / 1000)
    shm.set("POS_y", platines.positions["y"] / 1000)


class TableMouvements:
    """
    stepper/journal/mouvements_<date>.csv (séparateur ;) : une ligne par déplacement du moteur,
    étalonnage compris, écrite tout de suite.

    Colonnes : n, heure, axe, commande_um (demandé), deplacement_um (position après - avant, relu sur
    la platine), position_avant_um, position_apres_um, cumul_um (depuis le lancement), duree_ms.
    """

    def __init__(self, positions_depart):
        dossier = os.path.join(os.path.dirname(os.path.abspath(__file__)), "journal")
        os.makedirs(dossier, exist_ok=True)
        chemin = os.path.join(dossier, time.strftime("mouvements_%Y%m%d_%H%M%S.csv"))
        print(f"Tableau des mouvements du moteur : {chemin}", flush=True)
        self.depart = dict(positions_depart)
        self.n = 0
        self.fichier = open(chemin, "w", newline="", encoding="utf-8")
        self.ecrivain = csv.writer(self.fichier, delimiter=";")
        self.ecrivain.writerow(["n", "heure", "axe", "commande_um", "deplacement_um", "position_avant_um",
                                "position_apres_um", "cumul_um", "duree_ms"])

    def ecrire(self, axe, commande_um, avant, apres, duree_ms):
        self.n += 1
        heure = time.strftime("%H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}"
        self.ecrivain.writerow([self.n, heure, axe, f"{commande_um:.3f}", f"{apres - avant:.3f}", f"{avant:.3f}",
                                f"{apres:.3f}", f"{apres - self.depart[axe]:.3f}", f"{duree_ms:.1f}"])
        self.fichier.flush()

    def close(self):
        self.fichier.close()


def deplacer(platines, axe, um):
    """
    Déplacement encadré par shm.mouvement() (etat_stepper), puis publication de la position
    et une ligne dans le tableau des mouvements (platines.table, s'il existe).

    Returns:
        dict: etat_stepper après le mouvement (t_debut_mouvement, t_fin_mouvement, duree_commande_ms).
    """
    verifier_autorisation()
    avant = platines.positions[axe]
    with shm.mouvement():
        platines.deplacer(axe, um)
    publier_position(platines)
    etat = shm.get("etat_stepper")
    if getattr(platines, "table", None) is not None:
        platines.table.ecrire(axe, um, avant, platines.positions[axe], etat["duree_commande_ms"])
    return etat


def mesurer(n=NB_MESURES, timeout_s=TIMEOUT_MESURE_S):
    """
    Médiane de decalage sur n images différentes, prises après le dernier mouvement + STABILISATION_S.

    Returns:
        tuple: (décalage en µm, infos), ou (None, None) si pas assez de mesures à temps.
            infos = t_capture de la première et de la dernière image, t_mesures_pretes (time.time()).
    """
    etat = shm.get("etat_stepper")
    t_min = etat["t_fin_mouvement"] + STABILISATION_S if etat else 0
    temps, decalages_um = [], []
    debut = time.time()
    while len(temps) < n:
        if time.time() - debut > timeout_s:
            return None, None
        t = shm.get("t_decalage")   # avant decalage : il ne peut être que plus récent
        decalage = shm.get("decalage")
        if t is None or decalage is None or t <= t_min or t in temps:
            time.sleep(0.005)
            continue
        temps.append(t)
        decalages_um.append(decalage * 1000)

    infos = {
        "t_capture_premiere": temps[0],
        "t_capture_derniere": temps[-1],
        "t_mesures_pretes": time.time(),
    }
    return statistics.median(decalages_um), infos


class Journal:
    """
    stepper/journal/journal_<date>.csv (séparateur ;), une ligne par cycle, écrite tout de suite.
    Tous les temps t_... sont en time.time(), la même horloge que les CSV du filtrage.

    Colonnes de temps, dans l'ordre de la chaîne de rétroaction :
        t_debut_cycle       début de l'attente des mesures
        t_capture_premiere  capture de la première image utilisée
        t_capture_derniere  capture de la dernière image utilisée (l'information la plus récente)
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
        "decalage_um", "erreur_um", "commande_um", "position_platine_um",
        "t_debut_cycle", "t_capture_premiere", "t_capture_derniere",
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
        tuple: (axe, rapport) de l'axe qui déplace la fibre dans l'image. rapport (signé) =
            déplacement de la fibre dans l'image / déplacement de la platine.
    """
    axes = [AXE_IMPOSE] if AXE_IMPOSE else list(AXES)
    resultats = {}
    for axe in axes:
        # premier pas vers le milieu de la course : une platine en butée refuserait d'aller plus loin
        aller = -PAS_ETALONNAGE_UM if platines.position(axe) > platines.course_um[axe] / 2 else PAS_ETALONNAGE_UM
        for pas in (aller, -aller):
            debut = time.time()
            decalage_um, infos = mesurer(timeout_s=30)
            if decalage_um is None:
                raise RuntimeError(f"Pas de mesure valide pendant l'étalonnage de l'axe {axe} "
                                   "(fibre visible ? filtrage lancé ?)")
            if pas == aller:
                depart_um = decalage_um
            else:
                resultats[axe] = (decalage_um - depart_um) / aller
            etat = deplacer(platines, axe, pas)
            journal.ecrire(debut, infos, etat, type="etalonnage", axe=axe, decalage_um=decalage_um,
                           commande_um=pas, position_platine_um=platines.position(axe))
        print(f"[stepper] étalonnage axe {axe} : {resultats[axe] * PAS_ETALONNAGE_UM:+.1f} µm "
              f"dans l'image pour {PAS_ETALONNAGE_UM} µm", flush=True)

    axe = max(resultats, key=lambda a: abs(resultats[a]))
    if abs(resultats[axe]) < RAPPORT_MIN:
        raise RuntimeError("Aucun axe ne déplace la fibre dans l'image : vérifier le montage.")
    print(f"[stepper] axe asservi : {axe} (rapport {resultats[axe]:+.2f})", flush=True)
    return axe, resultats[axe]


# BOUCLE FERMÉE

class Controle:
    """
    Asservissement piloté par l'interface (ou tout seul si ASSERVISSEMENT_AU_DEMARRAGE).

    Lit commande_stepper dans la SHM, écrite par l'interface :
        {"id": n, "action": "start"}                 étalonnage si besoin, puis asservissement
        {"id": n, "action": "stop"}                  arrêt de l'asservissement (la platine reste où elle est)
        {"id": n, "action": "jog", "axe": "y", "um": 10}   déplacement manuel relatif (arrête l'asservissement)
        {"id": n, "action": "goto", "axe": "y", "um": 13000}   déplacement manuel absolu (arrête l'asservissement)
        {"id": n, "action": "home", "axe": "y"}      homing de la platine (arrête l'asservissement)
    Une commande n'est exécutée qu'une fois (id différent du précédent).

    Publie etat_asservissement : actif, etalonne, axe, rapport, zone_morte_um,
    decalage_um, erreur_um, message.
    Une sécurité déclenchée ou un étalonnage raté met l'asservissement en pause au lieu d'arrêter le programme.
    """

    def __init__(self, platines, journal):
        self.platines, self.journal = platines, journal
        self.actif = False
        self.axe, self.rapport, self.depart_um = None, None, None
        self.decalage_um, self.erreur_um = None, None
        self.message = "en attente"
        commande = shm.get("commande_stepper")
        self.derniere_commande = commande["id"] if commande else None

    def publier(self):
        shm.set("etat_asservissement", {
            "actif": self.actif, "etalonne": self.axe is not None, "axe": self.axe,
            "rapport": self.rapport, "zone_morte_um": ZONE_MORTE_UM,
            "decalage_um": self.decalage_um, "erreur_um": self.erreur_um,
            "message": self.message, "t": time.time(),
        })

    def signaler(self, message):
        self.message = message
        print(f"[stepper] {message}", flush=True)
        self.publier()

    def demarrer(self):
        if self.axe is None:
            self.signaler("étalonnage en cours...")
            try:
                self.axe, self.rapport = etalonner(self.platines, self.journal)
            except RuntimeError as erreur:
                self.actif = False
                self.signaler(f"étalonnage impossible : {erreur}")
                return
        self.depart_um = self.platines.position(self.axe)
        self.actif = True
        self.signaler(f"asservissement en marche (axe {self.axe}, rapport {self.rapport:+.2f})")

    def traiter_commandes(self):
        commande = shm.get("commande_stepper")
        if commande is None or commande["id"] == self.derniere_commande:
            return
        self.derniere_commande = commande["id"]
        action = commande.get("action")
        try:
            if action == "start":
                verifier_autorisation()
                self.demarrer()
            elif action == "stop":
                self.actif = False
                self.signaler("asservissement arrêté")
            elif action == "jog":
                self.actif = False
                axe, um = commande["axe"], float(commande["um"])
                if abs(um) > PAS_MANUEL_MAX_UM:
                    raise RuntimeError(f"pas manuel de {um:+.1f} µm trop grand (max {PAS_MANUEL_MAX_UM} µm)")
                if not self.platines.dans_la_course(axe, um):
                    raise RuntimeError(f"le déplacement de {um:+.1f} µm sortirait de la course de la platine {axe}")
                deplacer(self.platines, axe, um)
                self.signaler(f"déplacement manuel {axe} {um:+.1f} µm -> {self.platines.positions[axe]:.1f} µm")
            elif action == "goto":
                self.actif = False
                axe = commande["axe"]
                um = float(commande["um"]) - self.platines.position(axe)
                if not self.platines.dans_la_course(axe, um):
                    raise RuntimeError(f"{float(commande['um']):.1f} µm est hors de la course de la platine {axe}")
                deplacer(self.platines, axe, um)
                self.signaler(f"platine {axe} amenée à {self.platines.positions[axe]:.1f} µm")
            elif action == "home":
                self.actif = False
                verifier_autorisation()
                axe = commande["axe"]
                avant = self.platines.position(axe)
                self.signaler(f"homing de la platine {axe}...")
                with shm.mouvement():
                    self.platines.platines[axe].home()
                publier_position(self.platines)
                if getattr(self.platines, "table", None) is not None:
                    etat = shm.get("etat_stepper")
                    self.platines.table.ecrire(axe, 0.0, avant, self.platines.positions[axe], etat["duree_commande_ms"])
                self.signaler(f"homing terminé : platine {axe} à {self.platines.positions[axe]:.1f} µm")
        except Exception as erreur:
            self.signaler(f"commande {action} refusée : {erreur}")

    def cycle(self):
        """Un pas de l'asservissement (comme avant). Une sécurité met en pause."""
        debut = time.time()
        decalage_um, infos = mesurer()
        if decalage_um is None:
            self.decalage_um, self.erreur_um = None, None
            self.message = "pas de mesure fiable, aucun mouvement"
            self.publier()
            return

        erreur_um = decalage_um / self.rapport          # déplacement de platine qui a amené la fibre là
        commande_um = 0.0
        etat = None
        axe = self.axe

        if abs(erreur_um) >= ZONE_MORTE_UM:
            commande_um = -GAIN_BOUCLE * erreur_um
            commande_um = max(-PAS_MAX_UM, min(PAS_MAX_UM, commande_um))

            total = self.platines.position(axe) + commande_um - self.depart_um
            if abs(total) > DEPLACEMENT_MAX_UM:
                self.actif = False
                self.signaler(f"sécurité : la correction emmènerait la platine à {total:+.1f} µm du départ "
                              f"(max {DEPLACEMENT_MAX_UM} µm), asservissement en pause")
                return
            if not self.platines.dans_la_course(axe, commande_um):
                self.actif = False
                self.signaler(f"la correction de {commande_um:+.1f} µm sortirait de la course de la platine {axe}, "
                              "asservissement en pause")
                return

            etat = deplacer(self.platines, axe, commande_um)

        self.journal.ecrire(debut, infos, etat, type="correction" if etat else "zone_morte", axe=axe,
                            decalage_um=decalage_um, erreur_um=erreur_um, commande_um=commande_um,
                            position_platine_um=self.platines.position(axe))
        retard = f" | retard capture->correction {(etat['t_fin_mouvement'] - infos['t_capture_derniere']) * 1000:5.0f} ms" if etat else ""
        print(f"[stepper] erreur {erreur_um:+7.2f} µm | commande {commande_um:+7.2f} µm | "
              f"cycle {(time.time() - debut) * 1000:5.0f} ms{retard}", flush=True)

        self.decalage_um, self.erreur_um = decalage_um, erreur_um
        self.message = "correction" if etat else "dans la zone morte"
        self.publier()
        if etat is None:
            time.sleep(ATTENTE_CYCLE_S)


def boucle(platines):
    """Asservissement de la position de la fibre, piloté par l'interface, jusqu'à CTRL+C."""
    publier_position(platines)
    journal = Journal()
    platines.table = TableMouvements(platines.positions)
    controle = Controle(platines, journal)
    try:
        controle.signaler("en attente de platine_active" if not autorise() else "prêt")
        autorise_avant = False
        while True:
            controle.traiter_commandes()
            autorise_maintenant = autorise()
            if autorise_maintenant and not autorise_avant and ASSERVISSEMENT_AU_DEMARRAGE:
                controle.demarrer()
            if autorise_avant and not autorise_maintenant:
                controle.actif = False
                controle.signaler("déplacements non autorisés, asservissement arrêté")
            elif autorise_maintenant and not autorise_avant and not ASSERVISSEMENT_AU_DEMARRAGE:
                controle.signaler("prêt, en attente de Start")
            autorise_avant = autorise_maintenant
            if controle.actif:
                try:
                    controle.cycle()
                except RuntimeError as erreur:
                    controle.actif = False
                    controle.signaler(f"asservissement en pause : {erreur}")
            else:
                time.sleep(0.05)
    finally:
        journal.close()
        platines.table.close()


def main():
    print("Lancement du controle platine")
    platines = Platines()
    try:
        shm.set("connecte", True)
        boucle(platines)
    finally:
        shm.set("connecte", False)
        platines.close()


if __name__ == "__main__":
    main()
