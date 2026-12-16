"""Recrée donnees.npz depuis Suivi.csv et les MP4 d'origine (FFmpeg requis)."""

# On associe à chaque trame son profil de luminosité et les repères de Suivi.csv.
# L’archive obtenue, donnees.npz, sert ensuite d’entrée à entrainer.py.

import argparse, csv, subprocess
import numpy as np
from profils import W,H,profil

def preparer(csv_suivi,videos,sortie):
    # Le CSV regroupe d’abord les trames de V1, puis celles de V2.
    # Fournir les vidéos dans ce même ordre pour conserver les correspondances.
    with open(csv_suivi,encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f,delimiter=';'))
    X=[]

    # Les numéros des vidéos dans le CSV commencent à 1.
    for i,nom in enumerate(videos,1):
        # FFmpeg réduit chaque trame à 960 × 600 et la convertit en niveaux de gris.
        # Le mode passthrough évite d’ajouter ou de retirer des images pour
        # imposer une cadence différente.
        command=['ffmpeg','-v','error','-i',nom,'-vf',f'scale={W}:{H},format=gray',
                 '-fps_mode','passthrough','-f','rawvideo','-']
        # Un octet représente un pixel. NumPy déduit le nombre de trames grâce à -1.
        frames=np.frombuffer(subprocess.check_output(command),dtype=np.uint8).reshape(-1,H,W)

        # On vérifie que les numéros d’image vont de 1 à la dernière trame décodée.
        # Un numéro manquant ou en double décalerait les repères suivants.
        v=[r for r in rows if int(r['video'])==i]
        assert [int(r['image']) for r in v]==list(range(1,len(frames)+1))
        # Chaque image fournit une ligne de 150 valeurs dans la future matrice X.
        X.extend(profil(a) for a in frames)

    # Les deux hauteurs sont en pixels de l’image d’origine. y est l’axe proposé
    # par le suivi classique et top le bord supérieur. Une case vide devient NaN
    # pour distinguer une valeur manquante d’une position égale à zéro.
    y=[float(r['axe_candidat_y_px']) if r['axe_candidat_y_px'] else np.nan for r in rows]
    top=[float(r['bord_haut_y_px']) if r['bord_haut_y_px'] else np.nan for r in rows]

    # Le même indice relie un profil, ses repères et son origine dans la vidéo.
    np.savez_compressed(sortie,X=np.stack(X),y=y,top=top,
      video=[int(r['video']) for r in rows],image=[int(r['image']) for r in rows],
      temps=[float(r['temps_s']) for r in rows])

# On lit les arguments uniquement si le fichier est lancé comme un programme.
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv');p.add_argument('videos',nargs=2)
    p.add_argument('--sortie',default='donnees.npz')
    q=p.parse_args();preparer(q.csv,q.videos,q.sortie)
