"""Test sur une capture brute : python predire.py capture.png"""
from pathlib import Path
import argparse
import numpy as np

# Le direct importe ce fichier depuis le dossier Entrainement.
# Quand on lance predire.py seul, profils.py se trouve dans le même dossier.
if __package__:
    from .profils import profil_png, normaliser
else:
    from profils import profil_png, normaliser

def prediction(X, modele):
    # X contient un profil de 150 valeurs ou un lot de profils.
    # On applique la même normalisation que pendant l’apprentissage.
    h=normaliser(X)

    # Les deux couches cachées transforment les 150 valeurs en 24, puis en
    # 8 nombres. La troisième couche en déduit une seule hauteur par image.
    for i in range(3):
        # À chaque couche, le produit matriciel @ combine les entrées avec les poids W.
        # On ajoute ensuite un biais b pour chaque neurone.
        h=h@modele[f'W{i}']+modele[f'b{i}']
        # La fonction ReLU ramène les valeurs négatives à zéro dans les deux
        # couches cachées. On laisse la sortie libre de prendre les deux signes.
        if i<2: h=np.maximum(h,0)

    # On inverse la transformation appliquée à y pendant l’entraînement.
    # Le résultat est en pixels de l’image d’origine (1920 × 1200), depuis le haut.
    # squeeze retire la dernière dimension de taille 1 et conserve celle du lot.
    return (modele['centre']+modele['echelle']*h).squeeze(axis=-1)

# Le chemin part du fichier lui-même, quel que soit le dossier de lancement.
CHEMIN_MODELE = Path(__file__).resolve().parent / 'resultats' / 'modele_fibre.npz'


def charger_modele(chemin=CHEMIN_MODELE):
    """Charge une fois les mêmes poids pour la prédiction PNG et le direct."""
    # On récupère les trois couples de poids et de biais, ainsi que le centre
    # et l’échelle nécessaires pour retrouver la hauteur en pixels.
    with np.load(chemin, allow_pickle=False) as archive:
        return {nom: archive[nom] for nom in archive.files}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Estime la hauteur du cœur sur une image brute.')
    p.add_argument('capture')
    p.add_argument('--reference', help='PNG brut facultatif, pour afficher aussi un écart en pixels.')
    p.add_argument('--modele', type=Path, default=CHEMIN_MODELE)
    a = p.parse_args()

    # La capture et la référence éventuelle passent par le même modèle.
    modele = charger_modele(a.modele)
    y = float(prediction(profil_png(a.capture), modele))
    print(f'Axe prédit : y = {y:.1f} px (prototype, non validé physiquement)')

    # La hauteur augmente vers le bas. Si y vaut 610 et y_ref vaut 600,
    # le déplacement estimé est de +10 pixels vers le bas.
    if a.reference:
        y_ref = float(prediction(profil_png(a.reference), modele))
        print(f'Référence : {y_ref:.1f} px | Déplacement vertical estimé : {y-y_ref:+.1f} px')
