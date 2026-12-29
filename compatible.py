"""Pour un film déjà converti : ajoute une piste son AAC (lecteur Windows) et cherche les bords noirs.

Glissez un fichier sur compatible.bat, ou lancez-le seul pour reprendre le dernier film converti."""
import re, shutil, subprocess, sys
from pathlib import Path

import moteur

RAPPORT = moteur.ROOT / "verification.txt"


def dire(texte=""):
    print(texte, flush=True)
    with open(RAPPORT, "a", encoding="utf-8") as f:
        f.write(texte + "\n")


def dernier_film():
    journal = moteur.JOURNAL.read_text(encoding="utf-8", errors="replace")
    for chemin in reversed(re.findall(r"Destination : (.+)", journal)):
        chemin = Path(chemin.strip())
        corrige = chemin.with_name(chemin.stem + "_corrige" + chemin.suffix)
        for candidat in (corrige, chemin):
            if candidat.exists():
                return candidat
    sys.exit("Aucun film converti trouvé : glissez le fichier sur compatible.bat")


def bords(chemin, duree):
    """Zone réellement occupée par l'image, mesurée à cinq endroits du film."""
    largeur = hauteur = 0
    for part in (0.15, 0.3, 0.45, 0.6, 0.75):
        r = subprocess.run([str(moteur.FFMPEG), "-hide_banner", "-ss", f"{duree * part:.1f}", "-i", str(chemin),
                            "-map", "0:v:0", "-frames:v", "60", "-vf", "cropdetect=24:2:0", "-f", "null", "-"],
                           capture_output=True, text=True, errors="replace")
        for w, h in re.findall(r"crop=(\d+):(\d+):", r.stderr):
            largeur, hauteur = max(largeur, int(w)), max(hauteur, int(h))
    return largeur, hauteur


def main():
    RAPPORT.write_text("", encoding="utf-8")
    film = Path(sys.argv[1]) if len(sys.argv) > 1 else dernier_film()
    info = moteur.analyser(film)
    dire(f"Film : {film}")
    dire(f"Image enregistrée : {info['largeur']}×{info['hauteur']}")
    dire("Recherche des bords noirs…")
    w, h = bords(film, info["duree"])
    dire(f"Partie réellement occupée par l'image : {w}×{h}")

    if info["codec_son"] in moteur.SONS_LUS_PARTOUT:
        dire("Le son est déjà compatible : rien à ajouter.")
        return
    sortie = film.with_name(film.stem.removesuffix("_corrige") + "_windows.mkv")
    if shutil.disk_usage(sortie.parent).free < film.stat().st_size * 1.1:
        sys.exit("Pas assez de place sur le disque (il faut autant que la taille du film).")
    dire(f"Ajout d'une piste AAC (quelques minutes) : {sortie.name}")
    piste, reglages = moteur.son_compatible({"info": info, "compatible": True})
    r = subprocess.run([str(moteur.FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-stats",
                        "-i", str(film), "-i", str(film), "-i", str(film),  # voir moteur.commande_ffmpeg
                        "-map", "0:v", *[p.format(1) for p in piste], "-map", "1:a?",
                        "-map", "2:s?", "-map", "2:t?", "-map_metadata", "1", "-map_chapters", "1",
                        "-c", "copy", *reglages, str(sortie)])
    dire("Terminé." if r.returncode == 0 else "ÉCHEC : voyez le message ci-dessus.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        dire(str(e))
