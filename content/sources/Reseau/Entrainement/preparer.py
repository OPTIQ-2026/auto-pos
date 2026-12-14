"""Recrée donnees.npz depuis Suivi.csv et les MP4 d'origine (FFmpeg requis)."""
import argparse, csv, subprocess
import numpy as np
from profils import W,H,profil

def preparer(csv_suivi,videos,sortie):
    with open(csv_suivi,encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f,delimiter=';'))
    X=[]
    for i,nom in enumerate(videos,1):
        command=['ffmpeg','-v','error','-i',nom,'-vf',f'scale={W}:{H},format=gray',
                 '-fps_mode','passthrough','-f','rawvideo','-']
        frames=np.frombuffer(subprocess.check_output(command),dtype=np.uint8).reshape(-1,H,W)
        v=[r for r in rows if int(r['video'])==i]
        assert [int(r['image']) for r in v]==list(range(1,len(frames)+1))
        X.extend(profil(a) for a in frames)
    y=[float(r['axe_candidat_y_px']) if r['axe_candidat_y_px'] else np.nan for r in rows]
    top=[float(r['bord_haut_y_px']) if r['bord_haut_y_px'] else np.nan for r in rows]
    np.savez_compressed(sortie,X=np.stack(X),y=y,top=top,
      video=[int(r['video']) for r in rows],image=[int(r['image']) for r in rows],
      temps=[float(r['temps_s']) for r in rows])
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv');p.add_argument('videos',nargs=2)
    p.add_argument('--sortie',default='donnees.npz')
    q=p.parse_args();preparer(q.csv,q.videos,q.sortie)
