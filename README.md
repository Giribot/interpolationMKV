# Interpolation vidéo

Logiciel Windows (version Mac expérimentale) qui crée des images intermédiaires dans un fichier vidéo (par exemple 24 → 48 images/s)
avec le modèle d'IA **RIFE**, sur la carte graphique, **sans changer la résolution**. Les pistes audio d'origine sont recopiées telles quelles.

Le traitement est **différé** (fichier → fichier) : ce n'est pas un lecteur en temps réel.

![Interface](docs/interface.png)

## Pourquoi les vidéos sont bien plus agréables à regarder

Un film est tourné à **24 images par seconde**. Dès que la caméra se déplace ou qu'un sujet traverse l'écran, le
mouvement avance par petits sauts : image saccadée, travellings qui « tremblent », détails difficiles à suivre.

- **Des images en plus.** RIFE analyse le mouvement entre deux images et fabrique celles qui manquent : 48, 60 ou
  96 images par seconde au lieu de 24. Les mouvements deviennent nettement plus **fluides** et plus lisibles.
- **Pas un simple fondu.** Les objets sont déplacés à leur position intermédiaire, au lieu de superposer deux images.
- **Mieux adapté aux écrans.** Sur un écran 60 Hz, 24 images/s ne tombent pas juste (une image dure plus longtemps que
  la suivante). Une cadence ×2,5 (60 images/s) supprime cette irrégularité ; ×4 convient bien aux écrans 100 Hz.
- **Calculé à l'avance.** Comme rien n'est fait en direct, le meilleur modèle peut être utilisé à pleine résolution,
  même sur une petite carte, et la lecture ne demande ensuite aucun calcul supplémentaire.

Ce que cela **ne fait pas** : l'interpolation n'ajoute ni détail ni résolution, et la vidéo est réencodée. Des défauts
peuvent apparaître sur les mouvements très rapides. Certaines personnes préfèrent aussi le rendu d'origine à 24 images/s,
plus « cinéma ». Essayez sur un extrait.

## Fonctions

- Choix de la vidéo (bouton ou glisser-déposer), avec résolution, images/s, durée et format affichés
- Cadence ×2, ×2,5, ×4 ou valeur libre
- Essai sur un **segment** : seule la zone utile du fichier est lue et indexée
- Détection des changements de plan, pour ne pas mélanger deux scènes
- Choix de l'encodeur (H.264, HEVC, AV1, H.266/VVC, AV2 expérimental), de la qualité et de la vitesse
- **Bandes noires** retirées automatiquement, seulement si elles sont présentes dans tout le film (désactivable)
- Sortie `.mkv` par défaut ou `.mp4`, balises de couleur HDR conservées en HEVC et AV1
- Toutes les pistes audio recopiées sans réencodage ; sous-titres gardés en `.mkv`
- Piste **AAC** ajoutée en premier si le son d'origine (Opus, DTS, TrueHD…) n'est pas lu par le lecteur Windows
- Les images d'origine ne passent pas par la conversion en RVB
- Fichier `.partiel` lisible dans VLC pendant la conversion
- **Annuler** garde la partie calculée dans un fichier `_incomplet` indexé
- Vignette d'une image créée, progression, vitesse et temps restant
- Réglage automatique de la carte : essai de 1, 2 puis 3 calculs en parallèle à la taille de votre film
- Journal détaillé dans une fenêtre à part (bouton « Journal ») et dans `log.txt` ; infobulles et conseils

## Configuration

| | Windows | macOS (expérimental, **jamais testé sur un Mac**) |
|---|---|---|
| Système | Windows 10 ou 11, 64 bits | macOS 15 (Sequoia) ou plus récent |
| Carte graphique | NVIDIA conseillée ; AMD ou Intel possibles (**jamais testées**) | puce Apple (M1 et suivantes) conseillée |
| Python | 3.13 conseillé (3.12 minimum) | 3.13 conseillé |
| FFmpeg | téléchargé automatiquement | à installer avec Homebrew |

Il faut aussi une connexion Internet et de la place pour les vidéos produites.
Testé sur **un seul PC** : portable Windows avec RTX 3050 Ti (4 Go), Python 3.13.

**Choix de la carte**, automatique : NVIDIA s'il y en a une, sinon carte AMD Radeon, puis Intel Arc, puis puce
intégrée AMD, puis puce intégrée Intel. Sur une puce intégrée, attendez-vous à une conversion très lente.
L'encodeur proposé par défaut est **AV1** : par la carte si elle sait l'encoder (RTX 40+, Radeon RX 7000+, Intel Arc),
sinon par le processeur (plus lent). Pour aller plus vite, choisissez le HEVC de votre carte.

## Installation pas à pas sur Windows

### 1. Mettre à jour le pilote de la carte graphique
**Vous avez une carte NVIDIA : mettez son pilote à jour avant d'installer.** Ouvrez l'application **NVIDIA App**
(ou allez sur <https://www.nvidia.com/fr-fr/drivers/>) et installez le dernier pilote.

**Vous n'avez pas de carte NVIDIA ? Ce n'est pas grave** : le programme peut fonctionner sans, avec une carte ou une
puce graphique AMD ou Intel, mais ce sera en général **plus lent** (très lent sur une puce intégrée). Mettez aussi son
pilote à jour depuis le site du fabricant. Ce cas n'a pas encore été testé sur un vrai PC.

### 2. Installer Python
1. Téléchargez l'installateur **Python 3.13 (64 bits)** :
   <https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe>
2. Ouvrez le fichier téléchargé.
3. En bas de la première fenêtre, **cochez « Add python.exe to PATH »**.
4. Cliquez sur **Install Now**, attendez, puis **Close**.

### 3. Télécharger le programme
1. En haut de cette page GitHub, cliquez sur le bouton vert **Code**, puis **Download ZIP**.
2. Dans le dossier Téléchargements, clic droit sur le fichier ZIP → **Extraire tout…**
3. Choisissez un emplacement simple, par exemple `D:\` ou `C:\Outils`. Évitez « Program Files ».

### 4. Installer
1. Ouvrez le dossier extrait et double-cliquez sur **`installer.bat`**.
2. Si Windows affiche « Windows a protégé votre ordinateur » : **Informations complémentaires** → **Exécuter quand même**.
3. Une fenêtre noire travaille plusieurs minutes. Attendez le message **« Termine. Lancez lancer.bat »**.

### 5. Lancer
Double-cliquez sur **`lancer.bat`**. Pour le retrouver facilement : clic droit → Envoyer vers → Bureau (créer un raccourci).

## Installation pas à pas sur Mac (expérimentale)

> Cette version a été préparée sans Mac à disposition : elle **n'a jamais été essayée**.
> Si une étape échoue, ouvrez un ticket (*Issues*) avec le message affiché.

### 1. Ouvrir le Terminal
Appuyez sur `Cmd` + `Espace`, tapez **Terminal**, validez. Les commandes ci-dessous se copient dans cette fenêtre,
une par une, suivies de la touche `Entrée`.

### 2. Installer Python
Sur <https://www.python.org/downloads/macos/>, prenez la version **3.13**, fichier « macOS 64-bit universal2 installer ».
Ouvrez le fichier `.pkg` et cliquez sur *Continuer* jusqu'à la fin.

### 3. Installer Homebrew puis FFmpeg
Homebrew est un installateur d'outils pour Mac (<https://brew.sh/fr/>).

```sh
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Le mot de passe de votre Mac est demandé (rien ne s'affiche pendant que vous le tapez, c'est normal).
À la fin, **recopiez les commandes affichées sous « Next steps »**, puis :

```sh
brew install ffmpeg
```

### 4. Télécharger le programme
Bouton vert **Code** → **Download ZIP**, puis double-clic sur le fichier pour le décompresser.

### 5. Installer
Tapez `cd ` (avec une espace après), faites glisser le dossier décompressé sur la fenêtre du Terminal, validez, puis :

```sh
sh installer_mac.command
```

### 6. Lancer
Dans le même dossier :

```sh
sh lancer_mac.command
```

Différences avec Windows : encodage par la puce Apple (VideoToolbox) au lieu de NVIDIA, pas de moteur TensorRT,
`compatible.bat` non disponible (utilisez `venv/bin/python compatible.py fichier.mkv`).

## Utilisation

1. Choisissez la vidéo.
2. Choisissez la cadence (**×2** conseillé), le modèle et l'encodeur.
3. Cochez « Seulement un segment » et essayez 20 à 60 secondes avec du mouvement.
4. Vérifiez le résultat, puis lancez le film entier. Branchez le PC et désactivez la mise en veille.

| Réglage | Conseil |
|---|---|
| Facteur | ×2 le plus souvent ; ×4 demande environ trois fois plus de calculs |
| Modèle | Qualité (4.26) pour l'image ; Rapide (4.6) pour gagner du temps |
| Encodeur | AV1 (par défaut) ; HEVC pour aller plus vite (voir ci-dessous) |
| Format | `.mkv` pour garder les sous-titres |
| Moteur | Vulkan |

## Encodeurs

| Encodeur | Intérêt | Remarques |
|---|---|---|
| HEVC NVIDIA | bon compromis | rapide |
| HEVC x265 | garde les informations HDR10 | très lent |
| H.264 NVIDIA ou x264 | lu pratiquement partout | fichier plus gros, 8 bits, refusé pour le HDR |
| **AV1 NVIDIA** (par défaut si possible) | petit fichier, rapide | carte RTX 40 ou plus récente |
| HEVC, H.264, AV1 AMD | rapide | Radeon ; AV1 à partir des RX 7000 ; jamais testés |
| HEVC, H.264, AV1 Intel | rapide | Quick Sync ; AV1 sur puces récentes ; jamais testés |
| **AV1 processeur** (SVT-AV1, par défaut sinon) | plus compact que HEVC | appareils récents, lent |
| H.266/VVC | très compact | peu de lecteurs (pas VLC 3.0), extrêmement lent |
| AV2 | expérimental | voir ci-dessous |

Les choix impossibles sur votre PC sont grisés (ceux d'AMD et d'Intel sont masqués). **Qualité** : maximale, haute ou compacte.
**Vitesse d'encodage** : rapide, soignée ou poussée. Comparez sur un extrait avant de convertir un film entier.

### AV2 (expérimental)

L'encodeur [SVT-AV2](https://github.com/AOMediaCodec/SVT-AV2) **n'est pas fourni** : le choix reste grisé tant que
`bin/svtav2.exe` n'existe pas. Il faut le compiler soi-même à partir de son dépôt et le placer dans ce dossier.
La sortie est une vidéo `.ivf` **sans son** (son et sous-titres copiés dans un `.mka`), sans informations HDR,
que peu de lecteurs savent lire.

## Bandes noires

Avant la conversion, le programme parcourt les images clés de tout le film et ne retire que ce qui reste noir
du début à la fin, en haut, en bas ou sur les côtés. Un plan plein cadre très bref entre deux images clés peut
échapper à la recherche. Les sous-titres en images (PGS) peuvent se retrouver mal placés : essayez d'abord un
segment, et décochez « Retirer les bandes noires » si besoin.

## Performances mesurées

RTX 3050 Ti 4 Go, source 3840×1740 HDR.

- Conversion réelle d'un extrait de 60 s en ×2, modèle 4.26, NVENC : environ 13 minutes (3,8 images produites/s).
- RIFE seul (`bench.bat`), en images calculées/s :

| Calculs en parallèle | 4.26 | 4.6 |
|---|---|---|
| 1 | 2,22 | 2,69 |
| 2 | 1,36 | 4,02 |
| 3 | 1,62 | 1,59 |

Le meilleur nombre dépend de la carte, du modèle et de la taille de l'image. Le programme le mesure donc au début
de la première conversion (quelques dizaines de secondes à quelques minutes), puis le garde dans `reglage_gpu.json` ;
supprimez ce fichier pour refaire la mesure. Si les essais échouent, il prend 1 calcul avec le 4.26 et 2 avec le 4.6.
Le moteur TensorRT n'est pas concerné. Comptez plusieurs heures pour un film entier en 4K sur ce type de carte.

## Moteur TensorRT (facultatif, déconseillé avec 4 Go)

`installer_tensorrt.bat` installe un second moteur (environ 15 Go libres, pilote NVIDIA 580 ou plus récent)
et l'essaie. Sur la RTX 3050 Ti 4 Go, il a donné 0,25 à 0,45 image calculée/s, donc **bien plus lent** que Vulkan.
Il n'a pas été testé sur une carte disposant de plus de mémoire.

## Limites

- La couche **Dolby Vision** est perdue. Avec une base HDR10, le résultat reste en HDR ; un profil 5 donne des couleurs fausses.
- La recherche des bandes noires allonge la préparation, puisqu'elle parcourt tout le film.
- La vidéo est **réencodée** : haute qualité, mais pas identique au bit près.
- Les images inventées peuvent présenter des défauts sur les mouvements rapides ou complexes.
- Pas de reprise après une erreur, une coupure ou un plantage.
- En `.mp4`, la création finale de l'index demande temporairement deux fois la taille du fichier.

## Dépannage

- Installation : `installation.log` (ou `installation_trt.log`).
- Conversion : `log.txt`. **Il contient les chemins de vos fichiers** : relisez-le avant de le partager.
- Un encodeur est grisé : votre carte graphique ou votre FFmpeg ne le permet pas.
- « Encodage materiel indisponible » : mettez le pilote à jour ou choisissez x265.
- « Python 3.12 ou plus recent introuvable » : réinstallez Python (étape 2).
- **Pas de son** dans le lecteur multimédia de Windows : glissez le film sur `compatible.bat`, qui crée une copie
  `_windows.mkv` avec une piste AAC (prévoir la place d'un second film).

## Contenu

| Fichier | Rôle |
|---|---|
| `app.py` | interface (PySide6) |
| `moteur.py` | analyse, calcul (VapourSynth + RIFE), encodage (FFmpeg) |
| `installer.*`, `lancer.bat` | installation et lancement |
| `*_mac.command` | installation et lancement sur Mac |
| `compatible.*` | ajoute une piste AAC à un film déjà converti et mesure les bords noirs |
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
[vs-rife](https://github.com/HolyWu/vs-rife),
[SVT-AV2](https://github.com/AOMediaCodec/SVT-AV2) (facultatif).

## Auteur

Gildas Ribot. Code écrit avec l'aide de Claude.

## Licence

Code de ce dépôt sous licence [MIT](LICENSE). Les composants téléchargés à l'installation gardent leur propre licence.
