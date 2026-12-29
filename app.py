"""Interface : interpolation d'images sans perte de résolution."""
import os, re, sys, time, traceback
from fractions import Fraction
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox,
                               QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

import moteur

STYLE = """
* { font-family: "Segoe UI Variable Text", "Segoe UI", "Inter", sans-serif; font-size: 14px; color: #1d1d1f; }
QWidget#fond, QScrollArea { background: #f5f5f7; border: none; }
QFrame#carte { background: white; border-radius: 16px; }
QLabel#titre { font-size: 21px; font-weight: 700; }
QLabel#section { font-size: 15px; font-weight: 600; }
QLabel#discret { color: #6e6e73; font-size: 13px; }
QLabel#valeur { font-size: 18px; font-weight: 600; }
QPushButton { background: #e8e8ed; border: none; border-radius: 10px; padding: 9px 16px; }
QPushButton:hover { background: #dedee3; }
QPushButton:checked { background: #007aff; color: white; }
QPushButton#principal { background: #007aff; color: white; font-weight: 600; padding: 12px 28px; }
QPushButton#principal:hover { background: #0a6fe0; }
QPushButton:disabled, QPushButton#principal:disabled { background: #e8e8ed; color: #a1a1a6; }
QLineEdit, QComboBox, QDoubleSpinBox { background: #f5f5f7; border: 1px solid #e0e0e5;
  border-radius: 9px; padding: 7px 10px; }
QLineEdit:focus, QDoubleSpinBox:focus { border: 1px solid #007aff; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url(CHEVRON); width: 12px; height: 8px; }
QPlainTextEdit { background: white; border: none; border-radius: 12px; padding: 8px;
  font-family: "Cascadia Mono", "Consolas", monospace; font-size: 12px; }
QToolTip { background: #1d1d1f; color: white; border: none; padding: 6px 8px; }
QLineEdit:disabled { color: #a1a1a6; }
QCheckBox::indicator { width: 36px; height: 20px; border-radius: 10px; background: #d1d1d6; }
QCheckBox::indicator:checked { background: #34c759; }
QProgressBar { background: #e8e8ed; border: none; border-radius: 4px; max-height: 8px; }
QProgressBar::chunk { background: #007aff; border-radius: 4px; }
"""


def texte_duree(s):
    h, reste = divmod(int(s), 3600)
    m, s = divmod(reste, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def secondes(texte):
    total = 0.0
    for partie in texte.strip().replace(",", ".").split(":"):
        total = total * 60 + float(partie)
    return total


def vitesses_trt():
    """Vitesses mesurées par l'essai TensorRT (images calculées par seconde)."""
    f = moteur.ROOT / "bench_trt.txt"
    texte = f.read_text(encoding="utf-8", errors="replace") if f.exists() else ""
    return [float(x) for x in re.findall(r": ([\d.]+) images calculées/s", texte)]


class Tache(QThread):
    progres = Signal(int, int)
    fini = Signal(bool, str)
    message = Signal(str)

    def __init__(self, conversion):
        super().__init__()
        self.conversion = conversion

    def noter(self, texte):
        self.message.emit(moteur.consigner(texte))

    def run(self):
        try:
            if self.conversion.job["gpu"] is None:
                self.noter("Recherche de la carte graphique…")
                gpu = moteur.carte_graphique()
                if gpu is None:
                    raise RuntimeError("Aucune carte graphique compatible trouvée (NVIDIA, AMD ou Intel avec Vulkan).")
                self.conversion.job["gpu"] = gpu
                self.noter(f"Carte graphique : n° {gpu}")
            if not self.conversion.annule:
                ok = self.conversion.executer(self.progres.emit, self.noter)
            else:
                ok = False
            self.fini.emit(ok, "")
        except Exception as e:
            self.noter("ERREUR\n" + traceback.format_exc())
            self.fini.emit(False, str(e))


class Fenetre(QWidget):
    def __init__(self):
        super().__init__()
        self.info, self.tache, self.depart = None, None, None
        self.setWindowTitle("Interpolation vidéo")
        self.setAcceptDrops(True)
        ecran = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1060, ecran.width() - 20), min(700, ecran.height() - 50))
        self.setObjectName("fond")
        self.setAttribute(Qt.WA_StyledBackground, True)
        dehors = QVBoxLayout(self)
        dehors.setContentsMargins(0, 0, 0, 0)
        zone = QScrollArea(widgetResizable=True)
        dehors.addWidget(zone)
        fond = QWidget(objectName="fond")
        zone.setWidget(fond)
        page = QVBoxLayout(fond)
        page.setContentsMargins(20, 14, 20, 14)
        page.setSpacing(10)
        page.addWidget(QLabel("Interpolation vidéo", objectName="titre"))
        colonnes = QHBoxLayout()
        colonnes.setSpacing(12)
        gauche, droite = QVBoxLayout(), QVBoxLayout()
        for colonne in (gauche, droite):
            colonne.setSpacing(10)
            colonnes.addLayout(colonne, 1)
        page.addLayout(colonnes)

        c = self.carte(gauche, "Vidéo source")
        ligne = QHBoxLayout()
        self.nom = QLabel("Glissez un fichier ici ou cliquez sur Choisir", objectName="discret")
        self.nom.setWordWrap(True)
        self.b_source = self.bouton("Choisir…", self.choisir_source)
        ligne.addWidget(self.nom, 1)
        ligne.addWidget(self.b_source)
        c.addLayout(ligne)
        grille = QGridLayout()
        self.valeurs = {}
        for i, (cle, titre) in enumerate((("res", "Résolution"), ("fps", "Images / s"),
                                          ("duree", "Durée"), ("format", "Format"))):
            grille.addWidget(QLabel(titre, objectName="discret"), 0, i)
            self.valeurs[cle] = QLabel("—", objectName="valeur")
            grille.addWidget(self.valeurs[cle], 1, i)
        c.addLayout(grille)

        c = self.carte(gauche, "Fluidité")
        ligne = QHBoxLayout()
        self.groupe = QButtonGroup(self)
        for texte, facteur in (("×2", 2.0), ("×2,5", 2.5), ("×4", 4.0)):
            b = QPushButton(texte, checkable=True)
            b.clicked.connect(lambda _, f=facteur: self.multiplier(f))
            self.groupe.addButton(b)
            ligne.addWidget(b)
        ligne.addStretch()
        self.cible = QDoubleSpinBox(decimals=3, minimum=1, maximum=480, value=50, suffix=" i/s")
        self.cible.setMinimumWidth(130)
        self.cible.setButtonSymbols(QDoubleSpinBox.NoButtons)
        ligne.addWidget(self.cible)
        c.addLayout(ligne)
        self.note = QLabel("", objectName="discret")
        c.addWidget(self.note)
        ligne = QHBoxLayout()
        self.moteur_rife = QComboBox()
        self.moteur_rife.addItem("Moteur Vulkan (standard)", "vulkan")
        self.moteur_rife.addItem("Moteur TensorRT (NVIDIA, 8 Go conseillés)", "tensorrt")
        ligne.addWidget(self.moteur_rife, 1)
        c.addLayout(ligne)
        ligne = QHBoxLayout()
        self.modele = QComboBox()
        self.modele.addItems(moteur.MODELES)
        self.modele.setCurrentIndex(1)
        self.encodeur = QComboBox()
        disponibles = moteur.encodeurs_disponibles()
        for cle, (nom, lib, _) in moteur.ENCODEURS.items():
            if cle not in disponibles and lib.endswith(("_amf", "_qsv")):
                continue  # encodeurs AMD ou Intel : masqués quand la carte ne les a pas
            self.encodeur.addItem(nom, cle)
            if cle not in disponibles:  # grisé, avec la raison au survol
                element = self.encodeur.model().item(self.encodeur.count() - 1)
                element.setEnabled(False)
                element.setToolTip("Indisponible avec cette carte graphique ou ce FFmpeg.")
        defaut = next((c for c in moteur.PAR_DEFAUT if c in disponibles), None)
        if defaut:
            self.encodeur.setCurrentIndex(self.encodeur.findData(defaut))
        for liste in (self.modele, self.encodeur):
            liste.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            liste.setMinimumContentsLength(16)
        ligne.addWidget(self.modele)
        ligne.addWidget(self.encodeur, 1)
        c.addLayout(ligne)
        ligne = QHBoxLayout()
        self.qualite, self.vitesse = QComboBox(), QComboBox()
        for liste, choix, defaut in ((self.qualite, moteur.QUALITES, "maximale"),
                                     (self.vitesse, moteur.VITESSES, "normale")):
            for cle, nom in choix.items():
                liste.addItem(nom, cle)
            liste.setCurrentIndex(liste.findData(defaut))
            liste.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            liste.setMinimumContentsLength(16)
            ligne.addWidget(liste, 1)
        c.addLayout(ligne)
        self.compatible = QCheckBox("Ajouter une piste son AAC (lecteur Windows)")
        self.compatible.setChecked(True)
        self.compatible.setToolTip("Si le son d'origine n'est pas lu partout (Opus, DTS, TrueHD…), ajoute une "
                                   "piste AAC placée en premier. Les pistes d'origine restent intactes.")
        c.addWidget(self.compatible)
        self.rogner = QCheckBox("Retirer les bandes noires")
        self.rogner.setChecked(True)
        self.rogner.setToolTip("Parcourt tout le film avant la conversion. Seules les bandes noires présentes "
                               "du début à la fin sont retirées (haut, bas, côtés). Décochez pour garder "
                               "l'image d'origine.")
        c.addWidget(self.rogner)
        self.explication = QLabel("", objectName="discret")
        self.explication.setWordWrap(True)
        c.addWidget(self.explication)
        ligne = QHBoxLayout()
        ligne.addWidget(self.bouton("Conseils d'utilisation", self.conseils))
        ligne.addStretch()
        c.addLayout(ligne)

        c = self.carte(droite, "Essai sur un extrait")
        ligne = QHBoxLayout()
        self.essai = QCheckBox("Seulement un segment")
        self.debut, self.fin = QLineEdit("0:00"), QLineEdit("0:20")
        ligne.addWidget(self.essai, 1)
        for titre, champ in (("de", self.debut), ("à", self.fin)):
            champ.setFixedWidth(90)
            champ.setEnabled(False)
            ligne.addWidget(QLabel(titre, objectName="discret"))
            ligne.addWidget(champ)
        self.essai.toggled.connect(self.basculer_essai)
        c.addLayout(ligne)

        c = self.carte(droite, "Destination")
        ligne = QHBoxLayout()
        self.destination = QLineEdit(placeholderText="Fichier à créer (.mkv ou .mp4)")
        ligne.addWidget(self.destination, 1)
        ligne.addWidget(self.bouton("Enregistrer sous…", self.choisir_destination))
        c.addLayout(ligne)
        c.addWidget(QLabel("Audio copié tel quel. Sous-titres gardés en .mkv seulement.",
                           objectName="discret"))

        c = self.carte(droite, "Progression")
        self.barre = QProgressBar(textVisible=False, maximum=1000)
        c.addWidget(self.barre)
        self.etat = QLabel("En attente", objectName="discret")
        self.etat.setWordWrap(True)
        c.addWidget(self.etat)
        self.vignette = QLabel(alignment=Qt.AlignCenter)
        self.vignette.hide()
        c.addWidget(self.vignette)
        self.legende = QLabel("Dernière image créée (aperçu réduit)", objectName="discret",
                              alignment=Qt.AlignCenter)
        self.legende.hide()
        c.addWidget(self.legende)
        self.date_apercu = 0
        self.minuteur = QTimer(self, interval=1000)
        self.minuteur.timeout.connect(self.actualiser_apercu)

        ligne = QHBoxLayout()
        ligne.addStretch()
        self.b_annuler = self.bouton("Annuler", self.annuler)
        self.b_annuler.setEnabled(False)
        self.b_lancer = self.bouton("Lancer l'interpolation", self.lancer)
        self.b_lancer.setObjectName("principal")
        self.b_lancer.setEnabled(False)
        ligne.addWidget(self.b_annuler)
        ligne.addWidget(self.b_lancer)
        droite.addLayout(ligne)
        gauche.addStretch()
        droite.addStretch()
        ligne = QHBoxLayout()
        self.b_journal = self.bouton("Journal", self.ouvrir_journal)
        ligne.addWidget(self.b_journal)
        ligne.addWidget(self.bouton("Ouvrir log.txt", self.ouvrir_log))
        ligne.addStretch()
        page.addLayout(ligne)
        # le journal a sa propre fenêtre, fermable, qu'on peut agrandir et placer à côté
        self.fenetre_journal = QWidget(self, Qt.Window, objectName="fond")
        self.fenetre_journal.setAttribute(Qt.WA_StyledBackground, True)
        self.fenetre_journal.setWindowTitle("Journal")
        self.fenetre_journal.resize(min(900, ecran.width() - 40), min(520, ecran.height() - 80))
        boite = QVBoxLayout(self.fenetre_journal)
        self.journal = QPlainTextEdit(readOnly=True)
        self.journal.setMaximumBlockCount(3000)
        boite.addWidget(self.journal, 1)
        bas = QHBoxLayout()
        bas.addWidget(self.bouton("Copier tout", lambda: QApplication.clipboard().setText(
            self.journal.toPlainText())))
        bas.addStretch()
        bas.addWidget(self.bouton("Fermer", self.fenetre_journal.close))
        boite.addLayout(bas)
        page.addStretch()
        self.dernier_point = 0
        self.cible.valueChanged.connect(self.actualiser_note)
        for liste in (self.moteur_rife, self.modele, self.encodeur, self.qualite, self.vitesse):
            liste.currentIndexChanged.connect(lambda _: self.expliquer())
        self.cible.valueChanged.connect(lambda _: self.expliquer())
        self.expliquer()
        self.poser_infobulles()

    # ----- infobulles -----
    def poser_infobulles(self):
        def bulle(widget, texte):
            widget.setToolTip(f"<p style='white-space:normal'>{texte}</p>")

        boutons = {b.text(): b for b in self.findChildren(QPushButton)}
        for texte, aide in (
            ("×2", "Double le nombre d'images : une image créée entre deux d'origine. Recommandé."),
            ("×2,5", "Multiplie la cadence par 2,5 (ex. 24 vers 60). Moins d'images d'origine sont gardées."),
            ("×4", "Quadruple la cadence : trois images créées pour une d'origine. Bien plus long que ×2."),
            ("Choisir…", "Ouvre la vidéo à traiter. Vous pouvez aussi la glisser dans la fenêtre."),
            ("Enregistrer sous…", "Choisit le dossier, le nom et le format du fichier à créer."),
            ("Lancer l'interpolation", "Crée le nouveau fichier. La vidéo source n'est pas modifiée."),
            ("Annuler", "Arrête la conversion. La partie déjà calculée est indexée et gardée "
                        "dans un fichier « _incomplet »."),
            ("Conseils d'utilisation", "Les recommandations pour bien régler le programme."),
            ("Journal", "Ouvre, dans une fenêtre à part, le détail de ce que fait le programme."),
            ("Ouvrir log.txt", "Ouvre le journal enregistré, utile en cas de problème."),
        ):
            bulle(boutons[texte], aide)
        bulle(self.valeurs["res"], "Largeur × hauteur de la source. Elle est conservée à l'identique.")
        bulle(self.valeurs["fps"], "Images par seconde de la source.")
        bulle(self.valeurs["duree"], "Durée de la vidéo source.")
        bulle(self.valeurs["format"], "Codec vidéo de la source, avec HDR ou Dolby Vision s'il y en a.")
        bulle(self.cible, "Images par seconde du fichier créé. Saisissez une valeur ou utilisez ×2, ×2,5, ×4.")
        bulle(self.moteur_rife, "Ce qui exécute RIFE sur la carte graphique. Vulkan est conseillé sur ce PC.")
        bulle(self.modele, "Rapide 4.6 : gagne du temps. Qualité 4.26 : image plus propre, plus lent.")
        bulle(self.encodeur, "Format de la vidéo produite. AV1 proposé par défaut ; HEVC est plus rapide. Les choix grisés ne sont "
                             "pas possibles sur ce PC.")
        bulle(self.qualite, "Maximale : fichier le plus gros. Compacte : nettement plus petit, avec une légère "
                            "perte visible surtout dans les détails et le grain.")
        bulle(self.vitesse, "Un encodage plus poussé donne un fichier un peu plus petit ou plus propre, "
                            "mais prend plus de temps.")
        bulle(self.essai, "Ne traite qu'un passage, pour juger le résultat avant de faire tout le film.")
        bulle(self.debut, "Début du passage, en secondes, minutes:secondes ou heures:minutes:secondes.")
        bulle(self.fin, "Fin du passage, en secondes, minutes:secondes ou heures:minutes:secondes.")
        bulle(self.destination, "Fichier à créer. .mkv : garde les sous-titres et se lit dans VLC pendant "
                                "la conversion (fichier « .partiel »).")
        bulle(self.barre, "Avancement de la conversion.")
        bulle(self.etat, "Image en cours, vitesse (images par seconde) et temps restant estimé.")
        bulle(self.vignette, "Aperçu réduit d'une image créée, renouvelé toutes les 10 images.")

    # ----- explications -----
    def expliquer(self):
        if self.moteur_rife.currentData() == "vulkan":
            texte = ["<b>Vulkan</b> : le moteur éprouvé, peu gourmand en mémoire vidéo."]
        elif vitesses_trt() and max(vitesses_trt()) < 1:
            v = " à ".join(f"{x:.2f}".replace(".", ",") for x in sorted(vitesses_trt()))
            texte = [f"<b>TensorRT : déconseillé sur ce PC.</b> L'essai a donné {v} image calculée/s, "
                     "bien moins que Vulkan, sans doute faute de mémoire vidéo. Gardez <b>Vulkan</b>."]
        elif moteur.modeles_trt():
            texte = ["<b>TensorRT</b> : même modèle RIFE, souvent plus rapide. La première conversion "
                     "d'une nouvelle résolution commence par une longue préparation."]
        else:
            texte = ["<b>TensorRT</b> : pas encore disponible. Fermez ce programme puis lancez "
                     "<b>installer_tensorrt.bat</b>, qui l'installe et l'essaie sur votre carte."]
        texte.append("<b>Rapide 4.6</b> : plus vite, un peu moins propre sur les mouvements complexes."
                     if self.modele.currentIndex() == 0 else
                     "<b>Qualité 4.26</b> : meilleure image, plus lent.")
        texte.append(moteur.ENCODEURS[self.encodeur.currentData()][2])
        if self.info and self.info["transfert"] in ("smpte2084", "arib-std-b67") \
                and self.encodeur.currentData() in moteur.SANS_HDR:
            texte.append("<b>Vidéo HDR</b> : choisissez HEVC ou AV1, H.264 délaverait les couleurs.")
        if self.info and self.cible.value() > 2.6 * float(Fraction(self.info["fps"])):
            texte.append("<b>Attention</b> : ×4 demande environ trois fois plus de calculs que ×2.")
        self.explication.setText("<br>".join(texte))

    def conseils(self):
        QMessageBox.information(self, "Conseils d'utilisation", """<ol>
<li><b>Faites d'abord un essai</b> sur 20 à 60 secondes avec du mouvement, et regardez le résultat.</li>
<li><b>×2</b> suffit le plus souvent. ×4 est bien plus long.</li>
<li><b>Moteur</b> : Vulkan fonctionne partout. TensorRT utilise le même RIFE, optimisé pour NVIDIA ;
il demande plus de mémoire vidéo : avec 4 Go en 4K, il est beaucoup plus lent.</li>
<li><b>Modèle</b> : Qualité 4.26 pour le résultat final, Rapide 4.6 si le temps compte.</li>
<li><b>Encodeur</b> (du plus lu au plus compact) :<br>
<b>H.264</b> : lu partout, gros fichier, pas de HDR.<br>
<b>HEVC</b> : conseillé. x265 est très lent mais garde les infos HDR10.<br>
<b>AV1</b> : plus petit, appareils récents. Lent sans carte RTX 40 ou plus.<br>
<b>H.266/VVC</b> : très compact, presque aucun lecteur (pas VLC actuel), extrêmement lent.<br>
<b>AV2</b> : expérimental (version d'essai de SVT-AV2). Image seule en .ivf, son à part,
peu de lecteurs la lisent (certaines versions récentes de VLC). À essayer sur un court extrait.</li>
<li><b>Qualité</b> et <b>vitesse</b> : comparez sur un extrait d'une minute (taille du fichier et image).</li>
<li>Pendant une conversion, <b>branchez le PC</b>, désactivez la mise en veille et fermez les jeux
et lecteurs vidéo.</li>
<li>La couche <b>Dolby Vision</b> est toujours perdue.</li>
<li><b>Annuler</b> garde la partie déjà calculée dans un fichier « _incomplet ».</li>
<li>En cas de problème, ouvrez <b>log.txt</b>.</li></ol>""")

    # ----- journal -----
    def noter(self, texte):
        self.journal.appendPlainText(moteur.consigner(texte))

    def ouvrir_journal(self):
        self.fenetre_journal.showNormal()
        self.fenetre_journal.raise_()
        self.fenetre_journal.activateWindow()

    def ouvrir_log(self):
        moteur.consigner("Ouverture de log.txt")
        if hasattr(os, "startfile"):
            os.startfile(moteur.JOURNAL)
        elif moteur.MAC:
            subprocess.run(["open", str(moteur.JOURNAL)])

    def carte(self, page, titre):
        cadre = QFrame(objectName="carte")
        v = QVBoxLayout(cadre)
        v.setContentsMargins(16, 11, 16, 12)
        v.setSpacing(8)
        v.addWidget(QLabel(titre, objectName="section"))
        page.addWidget(cadre)
        return v

    def bouton(self, texte, action):
        b = QPushButton(texte)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(lambda _: action())
        return b

    # ----- source et destination -----
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and not self.tache:
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.charger(e.mimeData().urls()[0].toLocalFile())

    def choisir_source(self):
        chemin, _ = QFileDialog.getOpenFileName(
            self, "Choisir une vidéo", "", "Vidéos (*.mp4 *.mkv *.mov *.avi *.webm *.ts *.m2ts);;Tous (*)")
        if chemin:
            self.charger(chemin)

    def charger(self, chemin):
        self.noter(f"Analyse de {chemin}")
        try:
            info = moteur.analyser(chemin)
            self.noter("Résultat : " + ", ".join(
                f"{k}={info[k]}" for k in ("largeur", "hauteur", "fps", "variable", "duree", "codec",
                                           "matrice", "transfert", "dovi", "audio", "decalage")))
        except Exception as e:
            self.noter("ERREUR d'analyse\n" + traceback.format_exc())
            QMessageBox.warning(self, "Lecture impossible", str(e))
            return
        self.info = info
        p, fps = Path(chemin), float(Fraction(info["fps"]))
        self.nom.setText(p.name)
        self.valeurs["res"].setText(f"{info['largeur']} × {info['hauteur']}")
        self.valeurs["fps"].setText(f"{fps:.3f}".rstrip("0").rstrip(".") + (" (var.)" if info["variable"] else ""))
        self.valeurs["duree"].setText(texte_duree(info["duree"]))
        hdr = " Dolby Vision" if info["dovi"] is not None else (" HDR" if info["hdr"] else "")
        self.valeurs["format"].setText(info["codec"].upper() + hdr)
        self.groupe.buttons()[0].setChecked(True)
        self.multiplier(2.0)
        self.destination.setText(str(p.with_name(p.stem + "_fluide.mkv")))
        self.b_lancer.setEnabled(True)
        if info["dovi"] is not None:
            QMessageBox.information(
                self, "Dolby Vision",
                "La couche Dolby Vision sera perdue. " +
                ("Ce profil 5 n'a pas de base HDR10 : les couleurs seront fausses."
                 if info["dovi"] == 5 else "Le résultat sera en HDR (base du fichier)."))

    def choisir_destination(self):
        chemin, filtre = QFileDialog.getSaveFileName(
            self, "Destination", self.destination.text(), "MKV (*.mkv);;MP4 (*.mp4)")
        if chemin:
            if Path(chemin).suffix.lower() not in (".mp4", ".mkv"):
                chemin += ".mkv" if "mkv" in filtre else ".mp4"
            self.destination.setText(chemin)

    def multiplier(self, facteur):
        if self.info:
            self.cible.setValue(float(Fraction(self.info["fps"])) * facteur)

    def cible_exacte(self):
        """Les boutons × donnent une fraction exacte (ex. 48000/1001)."""
        fps, v = Fraction(self.info["fps"]), self.cible.value()
        for f in (Fraction(2), Fraction(5, 2), Fraction(4)):
            if abs(float(fps * f) - v) < 0.001:
                return fps * f
        return Fraction(v).limit_denominator(1001)

    def actualiser_note(self):
        if self.info:
            f = self.cible_exacte() / Fraction(self.info["fps"])
            conseil = "" if f.denominator == 1 else " — un multiple entier garde les images d'origine"
            self.note.setText(f"Facteur ×{float(f):.3g}{conseil}" if f > 1 else
                              "Choisissez plus que la cadence actuelle.")

    def basculer_essai(self, actif):
        self.debut.setEnabled(actif)
        self.fin.setEnabled(actif)
        if self.info:
            p = Path(self.destination.text())
            stem = p.stem.removesuffix("_essai") + ("_essai" if actif else "")
            self.destination.setText(str(p.with_name(stem + p.suffix)))

    # ----- aperçu -----
    def actualiser_apercu(self):
        try:
            date = moteur.APERCU.stat().st_mtime_ns
            if date == self.date_apercu:
                return
            image = QPixmap()
            if not image.loadFromData(moteur.APERCU.read_bytes()):
                return
        except OSError:  # pas encore créée, ou en cours de remplacement
            return
        self.date_apercu = date
        self.vignette.setPixmap(image.scaled(320, 180, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.vignette.show()
        self.legende.show()

    # ----- conversion -----
    def lancer(self):
        try:
            cible = self.cible_exacte()
            if cible <= Fraction(self.info["fps"]):
                raise ValueError("Choisissez plus d'images par seconde que l'original.")
            a, b = (moteur.plan(self.info, secondes(self.debut.text()), secondes(self.fin.text()))
                    if self.essai.isChecked() else (None, None))
            dest = Path(self.destination.text().strip())
            av2 = self.encodeur.currentData() == "av2"
            if av2:
                dest = dest.with_suffix(".ivf")
            elif dest.suffix.lower() == ".ivf":
                dest = dest.with_suffix(".mkv")
            if dest.suffix.lower() not in (".mp4", ".mkv", ".ivf") or not dest.parent.is_dir():
                raise ValueError("Indiquez une destination .mp4 ou .mkv dans un dossier existant.")
            self.destination.setText(str(dest))
        except ValueError as e:
            QMessageBox.warning(self, "Réglage à corriger", str(e))
            return
        if dest.exists() and QMessageBox.question(
                self, "Remplacer ?", f"{dest.name} existe déjà. Le remplacer ?") != QMessageBox.Yes:
            return
        if self.info["transfert"] in ("smpte2084", "arib-std-b67") \
                and self.encodeur.currentData() in moteur.SANS_HDR:
            QMessageBox.warning(self, "Vidéo HDR", "H.264 ne convient pas à une vidéo HDR (couleurs délavées). "
                                                   "Choisissez HEVC ou AV1.")
            return
        if av2 and QMessageBox.warning(
                self, "AV2 expérimental",
                "<b>À lire avant de continuer :</b><ul>"
                "<li>La vidéo produite (.ivf) <b>n'a pas de son</b> ; le son et les sous-titres sont copiés "
                "dans un fichier .mka à part.</li>"
                "<li><b>Peu de lecteurs la lisent</b> : certaines versions récentes de VLC le font, pas VLC 3.0, "
                "ni en général Windows, les téléviseurs et les téléphones.</li>"
                "<li>Encodeur en version d'essai : un échec ou un fichier illisible est possible.</li>"
                "<li>Extrêmement lent : commencez par un extrait de quelques secondes.</li>"
                "<li>Les informations HDR ne sont pas conservées.</li></ul>"
                "Lancer quand même ?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        if av2 and dest.with_suffix(".mka").exists() and QMessageBox.question(
                self, "Remplacer ?", f"{dest.stem}.mka existe déjà. Le remplacer ?") != QMessageBox.Yes:
            return
        choix = self.moteur_rife.currentData()
        if choix == "tensorrt" and moteur.MODELES[self.modele.currentText()] not in moteur.modeles_trt():
            QMessageBox.warning(self, "TensorRT indisponible",
                                "L'essai de TensorRT n'a pas réussi avec ce modèle sur cette machine. "
                                "Lancez installer_tensorrt.bat ou choisissez Vulkan.")
            return
        job = {"moteur": choix, "info": self.info, "premiere": a, "derniere": b, "fps_cible": str(cible), "gpu": 0 if choix == "tensorrt" else None,
               "modele": moteur.MODELES[self.modele.currentText()], "encodeur": self.encodeur.currentData(),
               "compatible": self.compatible.isChecked(), "rogner": self.rogner.isChecked(),
               "qualite": self.qualite.currentData(), "vitesse": self.vitesse.currentData()}
        self.tache = Tache(moteur.Conversion(job, dest))
        self.tache.progres.connect(self.avancer)
        self.tache.fini.connect(self.terminer)
        self.tache.message.connect(self.journal.appendPlainText)
        self.tache.message.connect(self.suivre_etape)
        self.depart = None
        self.occupe(True)
        self.barre.setRange(0, 0)
        self.etat.setText("Préparation et indexation du fichier (plusieurs minutes pour un gros film)…")
        self.vignette.hide()
        self.legende.hide()
        self.date_apercu = 0
        moteur.APERCU.unlink(missing_ok=True)
        self.minuteur.start()
        self.tache.start()

    def occupe(self, oui):
        for w in (self.b_source, self.b_lancer):
            w.setEnabled(not oui)
        self.b_annuler.setEnabled(oui)

    def suivre_etape(self, texte):
        if "bandes noires :" in texte.lower() or "Réglage de la carte :" in texte:  # avancement de la recherche, avant le calcul
            self.etat.setText(texte.split("  ", 1)[-1])

    def avancer(self, fait, total):
        maintenant = time.monotonic()
        if self.depart is None:
            self.depart = (maintenant, fait)
        self.barre.setRange(0, 1000)
        self.barre.setValue(int(1000 * fait / max(total, 1)))
        texte = f"{100 * fait / max(total, 1):.1f} %   ·   image {fait:,} / {total:,}".replace(",", " ")
        t, n = self.depart
        if maintenant - t > 3 and fait > n:
            vitesse = (fait - n) / (maintenant - t)
            texte += f"   ·   {vitesse:.1f} i/s   ·   reste {texte_duree((total - fait) / vitesse)}"
        self.etat.setText(texte)
        if maintenant - self.dernier_point > 5 or fait == total:
            self.dernier_point = maintenant
            self.noter("Progression : " + texte)

    def annuler(self):
        if self.tache:
            self.noter("Annulation demandée")
            self.etat.setText("Annulation… création de l'index de la partie calculée.")
            self.b_annuler.setEnabled(False)
            self.tache.conversion.annuler()

    def terminer(self, ok, erreur):
        self.tache.wait()
        self.minuteur.stop()
        self.actualiser_apercu()
        annule, dest = self.tache.conversion.annule, self.tache.conversion.destination
        conserve = self.tache.conversion.conserve
        self.tache = None
        self.occupe(False)
        self.barre.setRange(0, 1000)
        self.barre.setValue(1000 if ok else 0)
        self.noter("Terminé avec succès" if ok else ("Annulé" if annule else "Échec : " + erreur[-600:]))
        if ok:
            self.etat.setText(f"Terminé : {dest}")
        elif annule and not erreur:
            self.etat.setText(f"Annulé. Partie calculée gardée : {conserve}" if conserve
                              else "Annulé. Rien n'avait encore été enregistré.")
        else:
            self.etat.setText("Échec. Détails dans le journal (log.txt).")
            QMessageBox.critical(self, "Échec", erreur[-1500:])

    def closeEvent(self, e):
        if self.tache:
            if QMessageBox.question(self, "Quitter ?", "Arrêter la conversion en cours ?") != QMessageBox.Yes:
                e.ignore()
                return
            self.tache.conversion.annuler()
            self.tache.wait()  # le temps d'écrire l'index du fichier incomplet
        e.accept()


if __name__ == "__main__":
    if moteur.JOURNAL.exists() and moteur.JOURNAL.stat().st_size > 5_000_000:
        os.replace(moteur.JOURNAL, moteur.ROOT / "log_ancien.txt")
    moteur.consigner(f"===== Démarrage {time.strftime('%Y-%m-%d')} · Python {sys.version.split()[0]} =====")
    sys.excepthook = lambda *e: moteur.consigner("ERREUR\n" + "".join(traceback.format_exception(*e)))
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE.replace("CHEVRON", (moteur.ROOT / "chevron.svg").as_posix()))
    f = Fenetre()
    f.show()
    sys.exit(app.exec())
