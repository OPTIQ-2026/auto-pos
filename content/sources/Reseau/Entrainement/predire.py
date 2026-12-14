"""Test sur une capture brute : python predire.py capture.png"""
from pathlib import Path
import argparse
import numpy as np
if __package__:
    from .profils import profil_png, normaliser
else:
    from profils import profil_png, normaliser

def prediction(X, modele):
    h=normaliser(X)
    for i in range(3):
        h=h@modele[f'W{i}']+modele[f'b{i}']
        if i<2: h=np.maximum(h,0)
    return (modele['centre']+modele['echelle']*h).squeeze(axis=-1)

CHEMIN_MODELE = Path(__file__).resolve().parent / 'resultats' / 'modele_fibre.npz'


def charger_modele(chemin=CHEMIN_MODELE):
    """Charge une fois les mêmes poids pour la prédiction PNG et le direct."""
    with np.load(chemin, allow_pickle=False) as archive:
        return {nom: archive[nom] for nom in archive.files}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Estime la hauteur du cœur sur une image brute.')
    p.add_argument('capture')
    p.add_argument('--reference', help='PNG brut facultatif, pour afficher aussi un écart en pixels.')
    p.add_argument('--modele', type=Path, default=CHEMIN_MODELE)
    a = p.parse_args()
    modele = charger_modele(a.modele)
    y = float(prediction(profil_png(a.capture), modele))
    print(f'Axe prédit : y = {y:.1f} px (prototype, non validé physiquement)')
    if a.reference:
        y_ref = float(prediction(profil_png(a.reference), modele))
        print(f'Référence : {y_ref:.1f} px | Déplacement vertical estimé : {y-y_ref:+.1f} px')
