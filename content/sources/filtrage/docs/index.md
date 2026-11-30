# Mesure du diamètre d'une fibre optique

On mesure le diamètre d'une fibre optique et la position de son cœur à partir d'images
de microscope (caméra IDS ou vidéo `.avi`).

## Utilisation

```bash
python filtrage.py
```

`q` pour arrêter. Le programme écrit :

- `fibre.png` : la première image
- `positions.csv` : les mesures de chaque image (séparateur `;`)

Pour l'échelle, lancer `python etalonnage.py` avec une image de mire.

## Code

- [filtrage.py](filtrage.md) : les fonctions principales de la mesure
- [etalonnage.py](etalonnage.md) : l'étalonnage de l'échelle
