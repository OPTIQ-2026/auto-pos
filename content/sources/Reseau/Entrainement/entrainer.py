"""Entraîne un petit réseau de régression à partir de pseudo-annotations."""
import argparse,csv,json
from pathlib import Path
import numpy as np
from sklearn.neural_network import MLPRegressor
from profils import normaliser
from predire import prediction

def augmentation(X,y,seed=12):
    rng=np.random.default_rng(seed)
    grille=np.arange(X.shape[1])
    profils,cibles=[X],[y]
    for _ in range(12):
        bloc,positions=[],[]
        for p,c in zip(X,y):
            d=rng.integers(-12,13)
            q=np.interp(grille-d,grille,p)
            q=q*rng.uniform(.8,1.2)+rng.uniform(-8,8)+rng.normal(0,.35,len(q))
            bloc.append(q);positions.append(c+2*d)
        profils.append(np.array(bloc));cibles.append(np.array(positions))
    return normaliser(np.concatenate(profils)),np.concatenate(cibles)

def mesures(pred,y):
    err=pred-y
    return {'MAE_px':float(np.mean(abs(err))),'RMSE_px':float(np.sqrt(np.mean(err**2))),
            'P90_abs_px':float(np.percentile(abs(err),90))}

def main(entree,sortie):
    d=np.load(entree,allow_pickle=False);out=Path(sortie);out.mkdir(exist_ok=True,parents=True)
    X,y,top,vid,t,img=[d[k] for k in ('X','y','top','video','temps','image')]
    known=np.isfinite(y)
    train=(vid==1)&(t<18)&known
    valid=(vid==1)&(t>=20)&known
    # Les images de transition V1 sont ignorées ; le voisinage de l'image
    # utilisée pour initialiser le détecteur est exclu de la comparaison V2.
    test=(vid==2)&(abs(t-2.8)>1.00001)&known
    assert min(train.sum(),valid.sum(),test.sum())>0
    assert not np.any((train|valid)&(vid==2))
    Xt,yt=augmentation(X[train],y[train])
    centre=float(np.mean(y[train]));echelle=20.
    m=MLPRegressor(hidden_layer_sizes=(24,8),activation='relu',solver='adam',alpha=.035,
        batch_size=64,learning_rate_init=.002,random_state=21)
    meilleur=(float('inf'),0,None)
    courbe=[]
    for ep in range(1,151):
        m.partial_fit(Xt,(yt-centre)/echelle)
        pv=centre+echelle*m.predict(normaliser(X[valid]))
        va=float(np.mean(abs(pv-y[valid])))
        courbe.append([ep,va])
        if va<meilleur[0]:
            meilleur=(va,ep,dict(centre=centre,echelle=echelle,
                **{f'W{i}':w.copy() for i,w in enumerate(m.coefs_)},
                **{f'b{i}':b.copy() for i,b in enumerate(m.intercepts_)}))
        if ep-meilleur[1]>=25:break
    path=out/'modele_fibre.npz'
    np.savez(path,**meilleur[2]);model=np.load(path,allow_pickle=False);pred=prediction(X,model)
    bord=top+np.median((y-top)[train]);med=float(np.median(y[train]))
    val={'entrainement_n':int(train.sum()),'validation_n':int(valid.sum()),'test_n':int(test.sum()),
         'epoch':meilleur[1],'validation_reseau':mesures(pred[valid],y[valid]),
         'test_reseau':mesures(pred[test],y[test]),'test_mediane_V1':mesures(np.full(int(test.sum()),med),y[test]),
         'test_bord_plus_decalage_V1':mesures(bord[test],y[test])}
    (out/'Resultats.json').write_text(json.dumps(val,indent=2),encoding='utf-8')
    with (out/'Predictions.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,delimiter=';')
        w.writerow(['video','image','temps_s','lot','pseudo_annotation_y_px','reseau_y_px','bord_plus_decalage_y_px'])
        for i,k in enumerate(vid):
            lot='entrainement' if train[i] else 'validation' if valid[i] else 'test' if test[i] else 'hors_evaluation'
            w.writerow([k,img[i],t[i],lot,f'{y[i]:.0f}' if known[i] else '',
                        f'{pred[i]:.2f}',f'{bord[i]:.2f}' if np.isfinite(bord[i]) else ''])
    np.savetxt(out/'Courbe_validation.csv',np.array(courbe),delimiter=';',header='epoch;mae_validation_px',comments='')
    print(json.dumps(val,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--donnees',default='donnees.npz');p.add_argument('--sortie',default='resultats')
    a=p.parse_args();main(a.donnees,a.sortie)
