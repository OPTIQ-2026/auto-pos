RÉSEAU FIBRE • prototype v0
Objectif : estimer la hauteur verticale y de l’axe candidat du cœur dans
une image du montage. Entrée : 150 valeurs d’un profil vertical. Sortie :
une hauteur en pixels dans l’image source 1920 × 1200, origine en haut.

DANS VS CODE
1. Dans le terminal du dossier, avec Python 3.11 :
       python -m pip install -r requirements.txt
2. Le modèle est déjà entraîné. Pour l’essayer sur une image brute :
       python predire.py "ma_capture.png"
3. Pour refaire l’entraînement avec les profils déjà fournis :
       python entrainer.py

Le fichier donnees.npz contient les profils, les pseudo-annotations et les
métadonnées des 272 images. Pour le reconstruire depuis les vidéos originales
et leur CSV inclus, FFmpeg doit être installé et accessible dans le terminal :
       python preparer.py Suivi.csv "test-video-1_cut.mp4" "test-video-1_cut.mp4"
Le réseau est un MLP : 150 entrées, deux couches ReLU (24 et 8 neurones),
et une sortie. Les données augmentées sont des décalages verticaux et des
variations d’éclairage appliqués aux seules images d’entraînement.
59 images sources de V1 entraînent le modèle, 11 autres (bloc temporel
séparé) règlent l’arrêt. V2 ne sert pas au réglage du réseau. Le suivi
qui fournit les pseudo-annotations a toutefois été initialisé sur une
image de V2. Celle-ci et ses voisines dans un rayon de 1s sont exclues de
la comparaison, mais V2 n’est pas une validation physique indépendante.

RÉSULTAT SUR 61 PSEUDO-ANNOTATIONS DE V2
Écart absolu moyen : réseau 9,1 px ; hauteur fixe (médiane V1) 10,5 px ;
bord supérieur et décalage constant appris sur V1 5,6 px.

La référence est le suivi classique, pas l’axe mesuré du cœur. Le réseau
n’est pas meilleur que la méthode simple « bord + décalage » sur ce test.
Il fournit toujours un nombre, même si le cœur est ambigu : ne pas traiter
ces valeurs comme des mesures et ne pas les convertir en micromètres sans
étalonnage. Avant de viser une meilleure précision, obtenir des positions
d’axe vérifiables ou des déplacements connus sur une nouvelle acquisition.
