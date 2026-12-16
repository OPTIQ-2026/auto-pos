"""Entraîne un petit réseau de régression à partir de pseudo-annotations."""

# Les pseudo-annotations sont les positions proposées par le suivi classique.
# On mesure donc à quel point le réseau reproduit ces positions. Pour évaluer
# sa précision sur le cœur, il faudrait connaître la position réelle du cœur.

import argparse,csv,json
from pathlib import Path
import numpy as np
from sklearn.neural_network import MLPRegressor
from profils import normaliser
from predire import prediction

def augmentation(X,y,seed=12):
    # Avec la même valeur de seed, on reproduit les mêmes variations aléatoires.
    rng=np.random.default_rng(seed)
    grille=np.arange(X.shape[1])
    # On conserve les profils d’origine et on ajoute 12 variantes de chacun.
    # Seul le lot d’entraînement est transmis à cette fonction.
    profils,cibles=[X],[y]
    for _ in range(12):
        bloc,positions=[],[]
        for p,c in zip(X,y):
            # On décale le profil de -12 à +12 lignes sur la grille réduite.
            # Un décalage positif déplace le signal vers le bas.
            d=rng.integers(-12,13)
            q=np.interp(grille-d,grille,p)
            # On fait varier le contraste et la luminosité, puis on ajoute du bruit.
            q=q*rng.uniform(.8,1.2)+rng.uniform(-8,8)+rng.normal(0,.35,len(q))
            # La cible c est en pixels de l’image d’origine. Par exemple,
            # un déplacement de 3 lignes du profil décale la cible de 6 pixels.
            bloc.append(q);positions.append(c+2*d)
        profils.append(np.array(bloc));cibles.append(np.array(positions))
    return normaliser(np.concatenate(profils)),np.concatenate(cibles)

def mesures(pred,y):
    # On compare les hauteurs prédites aux cibles, en pixels d’origine.
    # La MAE est la moyenne des écarts absolus. La RMSE donne plus de poids
    # aux grands écarts. Environ 90 % des écarts absolus sont inférieurs ou
    # égaux au P90.
    err=pred-y
    return {'MAE_px':float(np.mean(abs(err))),'RMSE_px':float(np.sqrt(np.mean(err**2))),
            'P90_abs_px':float(np.percentile(abs(err),90))}

def main(entree,sortie):
    d=np.load(entree,allow_pickle=False);out=Path(sortie);out.mkdir(exist_ok=True,parents=True)
    # X contient un profil par trame. y et top donnent les hauteurs proposées
    # pour l’axe et le bord supérieur. vid, t et img identifient la trame.
    X,y,top,vid,t,img=[d[k] for k in ('X','y','top','video','temps','image')]

    # On ne garde pour les trois lots que les trames avec une cible disponible.
    # Dans V1, on apprend avant 18 s et on valide à partir de 20 s.
    # On écarte les deux secondes intermédiaires pour éviter de valider le
    # réseau sur des images trop proches de celles de l’apprentissage.
    known=np.isfinite(y)
    train=(vid==1)&(t<18)&known
    valid=(vid==1)&(t>=20)&known
    # Les images de transition V1 sont ignorées ; le voisinage de l'image
    # utilisée pour initialiser le détecteur est exclu de la comparaison V2.
    # Concrètement, on écarte de V2 les trames de 1,8 s à 3,8 s incluses.
    test=(vid==2)&(abs(t-2.8)>1.00001)&known
    assert min(train.sum(),valid.sum(),test.sum())>0
    assert not np.any((train|valid)&(vid==2))

    # On crée les variantes après la séparation des lots pour éviter qu’une
    # variante d’une image d’apprentissage se retrouve dans la validation.
    Xt,yt=augmentation(X[train],y[train])
    # On soustrait la moyenne des cibles d’entraînement et on divise par 20.
    # On enregistrera ces deux paramètres pour revenir aux pixels en prédiction.
    centre=float(np.mean(y[train]));echelle=20.

    # Le réseau relie 150 entrées à deux couches de 24 et 8 neurones, puis
    # à une sortie. L’algorithme Adam ajuste les poids par lots de 64 exemples.
    m=MLPRegressor(hidden_layer_sizes=(24,8),activation='relu',solver='adam',alpha=.035,
        batch_size=64,learning_rate_init=.002,random_state=21)

    # On mémorise l’erreur de validation la plus faible, le numéro du passage
    # correspondant et une copie des paramètres du réseau à cet instant.
    meilleur=(float('inf'),0,None)
    courbe=[]
    for ep in range(1,151):
        # Un appel à partial_fit effectue un passage sur les exemples
        # d’entraînement en conservant les poids du passage précédent.
        m.partial_fit(Xt,(yt-centre)/echelle)

        # On remet les prédictions en pixels pour mesurer l’écart sur la validation.
        # Ce lot sert à choisir le modèle sans participer à la mise à jour des poids.
        pv=centre+echelle*m.predict(normaliser(X[valid]))
        va=float(np.mean(abs(pv-y[valid])))
        courbe.append([ep,va])

        # On copie les tableaux car les passages suivants vont modifier le modèle.
        if va<meilleur[0]:
            meilleur=(va,ep,dict(centre=centre,echelle=echelle,
                **{f'W{i}':w.copy() for i,w in enumerate(m.coefs_)},
                **{f'b{i}':b.copy() for i,b in enumerate(m.intercepts_)}))
        # On s’arrête après 25 passages sans amélioration, au plus tard au 150e.
        if ep-meilleur[1]>=25:break

    # On enregistre puis on relit les meilleurs poids avec le format utilisé
    # par predire.py. Relancer avec le même dossier de sortie remplace ses résultats.
    path=out/'modele_fibre.npz'
    np.savez(path,**meilleur[2]);model=np.load(path,allow_pickle=False);pred=prediction(X,model)

    # On compare le réseau à deux repères simples, calculés sur l’apprentissage.
    # Le premier suit le bord supérieur avec un décalage médian fixe.
    # Le second garde la même hauteur médiane pour toutes les images.
    bord=top+np.median((y-top)[train]);med=float(np.median(y[train]))
    # Les trois méthodes sont évaluées sur les mêmes trames de test de V2.
    val={'entrainement_n':int(train.sum()),'validation_n':int(valid.sum()),'test_n':int(test.sum()),
         'epoch':meilleur[1],'validation_reseau':mesures(pred[valid],y[valid]),
         'test_reseau':mesures(pred[test],y[test]),'test_mediane_V1':mesures(np.full(int(test.sum()),med),y[test]),
         'test_bord_plus_decalage_V1':mesures(bord[test],y[test])}

    # Le fichier JSON résume les scores. Le CSV détaille chaque trame, y compris
    # les images hors évaluation, pour retrouver un cas particulier dans la vidéo.
    (out/'Resultats.json').write_text(json.dumps(val,indent=2),encoding='utf-8')
    with (out/'Predictions.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,delimiter=';')
        w.writerow(['video','image','temps_s','lot','pseudo_annotation_y_px','reseau_y_px','bord_plus_decalage_y_px'])
        for i,k in enumerate(vid):
            lot='entrainement' if train[i] else 'validation' if valid[i] else 'test' if test[i] else 'hors_evaluation'
            w.writerow([k,img[i],t[i],lot,f'{y[i]:.0f}' if known[i] else '',
                        f'{pred[i]:.2f}',f'{bord[i]:.2f}' if np.isfinite(bord[i]) else ''])
    # La courbe permet de voir à quel passage la validation était la meilleure.
    np.savetxt(out/'Courbe_validation.csv',np.array(courbe),delimiter=';',header='epoch;mae_validation_px',comments='')
    print(json.dumps(val,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--donnees',default='donnees.npz');p.add_argument('--sortie',default='resultats')
    a=p.parse_args();main(a.donnees,a.sortie)
