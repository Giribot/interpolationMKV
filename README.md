# Interpolation vidéo

Logiciel Windows qui crée des images intermédiaires dans un fichier vidéo (par exemple 24 → 48 images/s)
avec le modèle d'IA **RIFE**, sur la carte graphique, **sans changer la résolution**. L'audio est recopié tel quel.

Le traitement est **différé** (fichier → fichier) : ce n'est pas un lecteur en temps réel.

![Interface](docs/interface.png)

## Fonctions

- Choix de la vidéo (bouton ou glisser-déposer), avec résolution, images/s, durée et format affichés
- Cadence ×2, ×2,5, ×4 ou valeur libre
- Essai sur un **segment** : seule la zone utile du fichier est lue et indexée
- Détection des changements de plan, pour ne pas mélanger deux scènes
- Sortie HEVC 10 bits (NVIDIA NVENC ou x265), `.mkv` par défaut ou `.mp4`, balises de couleur HDR conservées
- Toutes les pistes audio recopiées sans réencodage ; sous-titres gardés en `.mkv`
- Les images d'origine ne passent pas par la conversion en RVB
- Fichier `.partiel` lisible dans VLC pendant la conversion
- **Annuler** garde la partie calculée dans un fichier `_incomplet` indexé
- Vignette d'une image créée, progression, vitesse et temps restant
- Journal détaillé à l'écran et dans `log.txt` ; infobulles et conseils dans l'interface

## Configuration

- Windows 10 ou 11, 64 bits
- [Python](https://www.python.org/downloads/) 3.12 ou plus récent
- Carte NVIDIA compatible Vulkan (et NVENC HEVC pour l'encodage rapide), pilote à jour
- Connexion Internet à l'installation, et de la place pour les vidéos produites

Testé sur **un seul PC** : portable avec RTX 3050 Ti (4 Go), Python 3.13.

## Installation

1. Téléchargez le dépôt (**Code → Download ZIP**) et décompressez-le dans un dossier où vous pouvez écrire.
2. Double-cliquez sur `installer.bat`. Il crée l'environnement `venv` dans ce dossier, puis télécharge
   FFmpeg, le filtre RIFE et les modèles 4.6 et 4.26.
3. Lancez `lancer.bat`.

## Utilisation

1. Choisissez la vidéo.
2. Choisissez la cadence (**×2** conseillé), le modèle et l'encodeur.
3. Cochez « Seulement un segment » et essayez 20 à 60 secondes avec du mouvement.
4. Vérifiez le résultat, puis lancez le film entier. Branchez le PC et désactivez la mise en veille.

| Réglage | Conseil |
|---|---|
| Facteur | ×2 le plus souvent ; ×4 demande environ trois fois plus de calculs |
| Modèle | Qualité (4.26) pour l'image ; Rapide (4.6) pour gagner du temps |
| Encodeur | NVIDIA HEVC ; x265 est très lent mais transmet mieux les informations HDR10 |
| Format | `.mkv` pour garder les sous-titres |
| Moteur | Vulkan |

## Performances mesurées

RTX 3050 Ti 4 Go, source 3840×1740 HDR.

- Conversion réelle d'un extrait de 60 s en ×2, modèle 4.26, NVENC : environ 13 minutes (3,8 images produites/s).
- RIFE seul (`bench.bat`), en images calculées/s :

| Calculs en parallèle | 4.26 | 4.6 |
|---|---|---|
| 1 | 2,22 | 2,69 |
| 2 | 1,36 | 4,02 |
| 3 | 1,62 | 1,59 |

Le programme utilise donc 1 calcul avec le 4.26 et 2 avec le 4.6. Sur une autre carte, lancez `bench.bat`
et ajustez `FILS_GPU` dans `moteur.py`. Comptez plusieurs heures pour un film entier en 4K sur ce type de carte.

## Moteur TensorRT (facultatif, déconseillé avec 4 Go)

`installer_tensorrt.bat` installe un second moteur (environ 15 Go libres, pilote NVIDIA 580 ou plus récent)
et l'essaie. Sur la RTX 3050 Ti 4 Go, il a donné 0,25 à 0,45 image calculée/s, donc **bien plus lent** que Vulkan.
Il n'a pas été testé sur une carte disposant de plus de mémoire.

## Limites

- La couche **Dolby Vision** est perdue. Avec une base HDR10, le résultat reste en HDR ; un profil 5 donne des couleurs fausses.
- La vidéo est **réencodée** : haute qualité, mais pas identique au bit près.
- Les images inventées peuvent présenter des défauts sur les mouvements rapides ou complexes.
- Pas de reprise après une erreur, une coupure ou un plantage.
- En `.mp4`, la création finale de l'index demande temporairement deux fois la taille du fichier.

## Dépannage

- Installation : `installation.log` (ou `installation_trt.log`).
- Conversion : `log.txt`. **Il contient les chemins de vos fichiers** : relisez-le avant de le partager.
- « Encodage NVIDIA indisponible » : mettez le pilote à jour ou choisissez x265.

## Contenu

| Fichier | Rôle |
|---|---|
| `app.py` | interface (PySide6) |
| `moteur.py` | analyse, calcul (VapourSynth + RIFE), encodage (FFmpeg) |
| `installer.*`, `lancer.bat` | installation et lancement |
| `installer_tensorrt.*`, `bench_trt.py` | second moteur facultatif |
| `bench.*` | mesure de vitesse |

## Composants utilisés

Téléchargés à l'installation, non inclus dans ce dépôt, chacun sous sa propre licence :
[RIFE](https://github.com/hzwer/Practical-RIFE),
[VapourSynth-RIFE-ncnn-Vulkan](https://github.com/styler00dollar/VapourSynth-RIFE-ncnn-Vulkan),
[VapourSynth](https://github.com/vapoursynth/vapoursynth),
[BestSource](https://github.com/vapoursynth/bestsource),
[FFmpeg](https://ffmpeg.org) ([builds BtbN](https://github.com/BtbN/FFmpeg-Builds)),
[PySide6](https://pypi.org/project/PySide6/),
[vs-rife](https://github.com/HolyWu/vs-rife).

## Auteur

Gildas Ribot. Code écrit avec l'aide de Claude.

## Licence

Code de ce dépôt sous licence [MIT](LICENSE). Les composants téléchargés à l'installation gardent leur propre licence.
