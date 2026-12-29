"""Analyse, interpolation (VapourSynth + RIFE) et encodage (ffmpeg)."""
import bisect, json, math, os, platform, re, subprocess, sys, threading, time
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXE = ".exe" if os.name == "nt" else ""
FFMPEG = ROOT / "bin" / ("ffmpeg" + EXE)
FFPROBE = ROOT / "bin" / ("ffprobe" + EXE)
SVTAV2 = ROOT / "bin" / ("svtav2" + EXE)  # encodeur AV2 expérimental (github.com/AOMediaCodec/SVT-AV2)
MAC = sys.platform == "darwin"  # version macOS : expérimentale
if MAC:
    DLL = ROOT / "rife" / f"librife_macos_{'arm64' if platform.machine() == 'arm64' else 'x86-64'}.dylib"
else:
    DLL = ROOT / "rife" / "librife_windows_x86-64.dll"
MODELES = {"Rapide (RIFE 4.6)": "rife-v4.6", "Qualité (RIFE 4.26)": "rife-v4.26"}
JOURNAL = ROOT / "log.txt"
APERCU = ROOT / "apercu.jpg"  # vignette de la dernière image créée
PY_TRT = ROOT / "venv_trt" / "Scripts" / "python.exe"  # second moteur (TensorRT)
# Calculs Vulkan en parallèle, d'après bench.txt (RTX 3050 Ti, 4 Go, 3840×1740)
FILS_GPU = {"rife-v4.6": 2, "rife-v4.26": 1}
TRT_OK = ROOT / "trt_ok.txt"  # modèles dont l'essai a réussi sur cette machine
MOTEURS_TRT = ROOT / "trt_moteurs"
SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CMD_TRAVAIL = [str(Path(sys.executable).with_name("python" + EXE)), str(Path(__file__).resolve())]


_verrou = threading.Lock()


def consigner(texte):
    """Ajoute des lignes horodatées à log.txt et les renvoie."""
    heure = time.strftime("%H:%M:%S")
    lignes = "\n".join(f"{heure}  {l}" for l in str(texte).splitlines() or [""])
    with _verrou, open(JOURNAL, "a", encoding="utf-8") as f:
        f.write(lignes + "\n")
    return lignes


def _sortie(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=SANS_FENETRE)


def _fraction(texte):
    try:
        return Fraction(texte)
    except (ValueError, ZeroDivisionError, TypeError):
        return Fraction(0)


def analyser(chemin):
    r = _sortie([str(FFPROBE), "-v", "error", "-print_format", "json",
                 "-show_format", "-show_streams", str(chemin)])
    if r.returncode:
        raise ValueError("Fichier illisible : " + r.stderr.strip()[-300:])
    data = json.loads(r.stdout)
    videos = [s for s in data["streams"] if s["codec_type"] == "video"
              and not s.get("disposition", {}).get("attached_pic")]
    if not videos:
        raise ValueError("Aucune piste vidéo dans ce fichier.")
    v, fmt = videos[0], data["format"]
    base, moyen = _fraction(v.get("r_frame_rate")), _fraction(v.get("avg_frame_rate"))
    fps = moyen or base
    variable = bool(base and moyen and abs(float(base / moyen) - 1) > 0.005)
    if not variable and base:
        fps = base
    if not fps:
        raise ValueError("Images par seconde introuvables.")
    r = _sortie([str(FFPROBE), "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+#1",
                 "-show_frames", "-show_entries", "frame=side_data_list",
                 "-print_format", "json", str(chemin)])
    donnees = []
    if not r.returncode:
        for f in json.loads(r.stdout).get("frames", []):
            donnees += f.get("side_data_list", [])
    dovi = next((d.get("dv_profile") for d in v.get("side_data_list", []) if "dv_profile" in d), None)
    return {
        "chemin": str(chemin), "largeur": v["width"], "hauteur": v["height"],
        "fps": str(fps.limit_denominator(1001)), "variable": variable,
        "duree": float(fmt.get("duration", 0)), "codec": v.get("codec_name", "?"),
        "matrice": v.get("color_space"), "primaires": v.get("color_primaries"),
        "transfert": v.get("color_transfer"), "plage": v.get("color_range"),
        "decalage": float(v.get("start_time", 0) or 0) - float(fmt.get("start_time", 0) or 0),
        "debut_video": float(v.get("start_time", 0) or 0),
        "chroma": v.get("chroma_location"),
        "hdr": v.get("color_transfer") in ("smpte2084", "arib-std-b67"),
        "dovi": dovi, "donnees_hdr": donnees,
        "st_texte_mp4": any(s.get("codec_name") == "mov_text" for s in data["streams"]),
        "audio": sum(s["codec_type"] == "audio" for s in data["streams"]),
        "codec_son": next((s.get("codec_name", "") for s in data["streams"] if s["codec_type"] == "audio"), ""),
    }


def plan(info, debut=None, fin=None):
    """Images de début et de fin du segment (None, None = tout le fichier)."""
    if debut is None:
        return None, None
    fps = Fraction(info["fps"])
    fin = min(fin, info["duree"]) if info["duree"] else fin
    a, b = round(debut * fps), round(fin * fps)
    if b - a < 2:
        raise ValueError("Le segment est vide : vérifiez le début et la fin.")
    return a, b


# ---------- encodeurs ----------

# clé : (nom affiché, encodeur FFmpeg, explication)
ENCODEURS = {
    "nvenc": ("HEVC · Apple (rapide)" if MAC else "HEVC · NVIDIA (rapide)",
              "hevc_videotoolbox" if MAC else "hevc_nvenc",
              "<b>HEVC</b> : rapide, bon compromis, lu par la plupart des appareils récents."),
    # encodeurs matériels AMD (AMF) et Intel (Quick Sync), proposés seulement si la carte les accepte
    "hevc_amf": ("HEVC · AMD (rapide)", "hevc_amf",
                 "<b>HEVC AMD</b> : encodage rapide par une carte Radeon."),
    "hevc_qsv": ("HEVC · Intel (rapide)", "hevc_qsv",
                 "<b>HEVC Intel</b> : encodage rapide par la puce graphique Intel (Quick Sync)."),
    "h264_amf": ("H.264 · AMD (rapide)", "h264_amf",
                 "<b>H.264 AMD</b> : lu pratiquement partout. 8 bits, pas de HDR."),
    "h264_qsv": ("H.264 · Intel (rapide)", "h264_qsv",
                 "<b>H.264 Intel</b> : lu pratiquement partout. 8 bits, pas de HDR."),
    "av1_amf": ("AV1 · AMD (RX 7000+)", "av1_amf",
                "<b>AV1 AMD</b> : petit et rapide ; demande une Radeon RX 7000 ou plus récente."),
    "av1_qsv": ("AV1 · Intel (Arc)", "av1_qsv",
                "<b>AV1 Intel</b> : petit et rapide ; demande une puce Intel récente (Arc)."),
    "x265": ("HEVC · x265 (très lent)", "libx265",
             "<b>x265</b> : HEVC calculé par le processeur. Très lent, garde les infos HDR10."),
    "h264_nvenc": ("H.264 · Apple (rapide)" if MAC else "H.264 · NVIDIA (rapide)",
                   "h264_videotoolbox" if MAC else "h264_nvenc",
                   "<b>H.264</b> : lu pratiquement partout, fichier plus gros. 8 bits, pas de HDR."),
    "x264": ("H.264 · x264 (lent)", "libx264",
             "<b>x264</b> : H.264 par le processeur, plus petit que la version carte. 8 bits, pas de HDR."),
    "av1_nvenc": ("AV1 · NVIDIA (RTX 40+)", "av1_nvenc",
                  "<b>AV1 NVIDIA</b> : fichier petit et rapide ; demande une carte RTX 40 ou plus récente."),
    "svtav1": ("AV1 · processeur (lent)", "libsvtav1",
               "<b>AV1</b> : plus petit que HEVC, lu par les appareils récents seulement. Lent."),
    "vvenc": ("H.266/VVC (extrêmement lent)", "libvvenc",
              "<b>H.266/VVC</b> : la plus forte compression, mais <b>VLC actuel et la plupart des appareils "
              "ne le lisent pas</b>. Extrêmement lent : à essayer sur un court extrait."),
    "av2": ("AV2 · expérimental (sans son)", "svtav2",
            "<b>AV2 : expérimental.</b> Vidéo <b>.ivf sans son</b> (son et sous-titres dans un .mka à part), "
            "<b>illisible dans la plupart des lecteurs</b>. Extrêmement lent."),
}
SANS_HDR = {"h264_nvenc", "h264_amf", "h264_qsv", "x264"}
# AV1 par défaut : par la carte si elle sait l'encoder, sinon par le processeur ; à défaut HEVC
PAR_DEFAUT = ("av1_nvenc", "av1_amf", "av1_qsv", "svtav1", "nvenc", "hevc_amf", "hevc_qsv", "x265")
MATERIELS = ("_nvenc", "_amf", "_qsv", "_videotoolbox")
QUALITES = {"maximale": "Qualité maximale", "haute": "Qualité haute", "compacte": "Fichier compact"}
VITESSES = {"rapide": "Encodage rapide", "normale": "Encodage soigné", "lente": "Encodage poussé (lent)"}
# Réglage de qualité de chaque encodeur (plus petit = meilleur) : maximale, haute, compacte
_NIVEAUX = {"nvenc": (16, 21, 27), "x265": (16, 20, 25), "h264_nvenc": (16, 21, 26), "x264": (16, 19, 23),
            "av1_nvenc": (20, 27, 34), "svtav1": (18, 25, 32), "vvenc": (22, 27, 32),
            "av2": (90, 120, 150),  # échelle AV2 : 0 à 255
            "hevc_amf": (18, 23, 28), "h264_amf": (18, 22, 27), "av1_amf": (70, 100, 130),  # AV1 : 0 à 255
            "hevc_qsv": (18, 22, 27), "h264_qsv": (18, 22, 27), "av1_qsv": (20, 27, 34)}
_PRESETS = {"x265": ("fast", "medium", "slow"), "x264": ("fast", "medium", "slow"),
            "svtav1": ("8", "6", "4"), "vvenc": ("faster", "fast", "medium")}


def encodeurs_disponibles():
    """Clés des encodeurs utilisables avec ce FFmpeg et cette carte (les encodeurs matériels sont essayés)."""
    if not FFMPEG.exists():
        return set(ENCODEURS)
    liste = _sortie([str(FFMPEG), "-hide_banner", "-encoders"]).stdout
    ok = set()
    for cle, (_, lib, _) in ENCODEURS.items():
        if cle == "av2":  # programme à part, pas dans FFmpeg
            try:
                if SVTAV2.exists() and not _sortie([str(SVTAV2), "--version"]).returncode:
                    ok.add(cle)
            except OSError:  # bloqué par Windows ou l'antivirus
                pass
            continue
        if not re.search(rf"\s{lib}\s", liste):
            continue
        if lib.endswith(MATERIELS):  # FFmpeg les contient tous : seul un essai dit si la carte les accepte
            pix = "nv12" if cle in SANS_HDR or lib.endswith(("_nvenc", "_videotoolbox")) else "p010le"
            if _sortie([str(FFMPEG), "-v", "error", "-f", "lavfi", "-i", "color=s=640x360:d=0.2", "-c:v", lib,
                        "-pix_fmt", pix, "-f", "null", "-"]).returncode:
                continue
        ok.add(cle)
    return ok


def options_video(job):
    cle = job["encodeur"]
    q = list(QUALITES).index(job.get("qualite", "maximale"))
    v = list(VITESSES).index(job.get("vitesse", "normale"))
    lib, niveau = ENCODEURS[cle][1], str(_NIVEAUX[cle][q])
    h264 = cle in SANS_HDR
    format_materiel = ["-profile:v", "high", "-pix_fmt", "yuv420p"] if h264 else ["-pix_fmt", "p010le"]
    if lib.endswith("_videotoolbox"):  # encodeurs matériels d'Apple
        if platform.machine() == "arm64":
            qualite = ["-q:v", ("65", "55", "45")[q]]
        else:  # Mac Intel : débit fixe
            qualite = ["-b:v", ("12M", "8M", "5M")[q]]
        profil = [] if h264 else ["-profile:v", "main10"]
        return ["-c:v", lib, *qualite, *profil, *format_materiel]
    if lib.endswith("_amf"):
        profil = ["-profile:v", "main10"] if cle == "hevc_amf" else ["-bitdepth", "10"] if cle == "av1_amf" else []
        return ["-c:v", lib, "-quality", ("speed", "balanced", "quality")[v], "-rc", "cqp", "-qp_i", niveau,
                "-qp_p", niveau, *profil, "-pix_fmt", "nv12" if h264 else "p010le"]
    if lib.endswith("_qsv"):
        profil = ["-profile:v", "main10"] if cle == "hevc_qsv" else []
        return ["-c:v", lib, "-preset", ("veryfast", "medium", "veryslow")[v], "-global_quality", niveau,
                *profil, "-pix_fmt", "nv12" if h264 else "p010le"]
    if lib.endswith("_nvenc"):
        profil = ["-profile:v", "main10"] if cle == "nvenc" else []
        passes = ["-multipass", "fullres"] if v == 2 else []
        return ["-c:v", lib, "-preset", "p4" if v == 0 else "p7", "-tune", "hq", "-rc", "vbr", "-cq", niveau,
                "-b:v", "0", "-spatial-aq", "1", *passes, *profil, *format_materiel]
    options = ["-c:v", lib, "-preset", _PRESETS[cle][v], "-qp" if cle == "vvenc" else "-crf", niveau,
               "-pix_fmt", "yuv420p" if h264 else "yuv420p10le"]
    if cle == "x265" and _x265_hdr(job["info"]):
        options += ["-x265-params", _x265_hdr(job["info"])]
    return options


def commande_av2(job, sortie):
    """L'AV2 n'est pas dans FFmpeg : les images vont directement à l'encodeur, qui écrit un .ivf."""
    q = list(QUALITES).index(job.get("qualite", "maximale"))
    v = list(VITESSES).index(job.get("vitesse", "normale"))
    return [str(SVTAV2), "-i", "stdin", "-b", str(sortie), "--crf", str(_NIVEAUX["av2"][q]),
            "--preset", ("5", "4", "2")[v], "--progress", "0"]


def extraire_son(source, sortie, noter):
    """Son et sous-titres d'origine dans un .mka, à côté de la vidéo AV2 qui n'en contient pas."""
    cmd = [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-i", str(source), "-i", str(source),
           "-map", "0:a?", "-map", "1:s?", "-c", "copy", str(sortie)]
    noter("Copie du son et des sous-titres dans " + str(sortie))
    r = _sortie(cmd)
    if r.returncode:
        raise RuntimeError("Copie du son :\n" + r.stderr.strip()[-800:])


def marque_hevc(chemin):
    """-tag hvc1 (exigé par les lecteurs Apple) seulement si la vidéo est en HEVC."""
    r = _sortie([str(FFPROBE), "-v", "error", "-select_streams", "v:0", "-show_entries",
                 "stream=codec_name", "-of", "csv=p=0", str(chemin)])
    return ["-tag:v", "hvc1"] if r.stdout.strip().startswith("hevc") else []


# ---------- bandes noires ----------

_bords_connus = {}  # résultat par fichier, pour ne pas reparcourir le film après un essai


def _parcourir(info, images_cles, noter, processus, annule):
    """Zone qui contient tout ce qui s'est affiché : (x1, x2, y1, y2), et nombre d'images examinées."""
    cmd = [str(FFMPEG), "-hide_banner", "-loglevel", "info", "-noautorotate"]
    if images_cles:
        cmd += ["-skip_frame", "nokey"]
    cmd += ["-i", info["chemin"], "-map", "0:v:0", "-an", "-sn", "-fps_mode", "passthrough",
            "-vf", "cropdetect=limit=0.094:round=2:reset=0", "-f", "null", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                         errors="replace", creationflags=SANS_FENETRE)
    processus[:] = [p]
    zone, images, palier, fin = None, 0, 10, []
    for ligne in p.stderr:  # le mode texte coupe aussi sur les retours chariot
        if annule():
            p.kill()
            break
        m = re.search(r"x1:(\d+) x2:(\d+) y1:(\d+) y2:(\d+) w:\d", ligne)
        if m:
            zone = tuple(map(int, m.groups()))  # cumulée depuis le début (reset=0)
            continue
        fin = (fin + [ligne.strip()])[-6:]
        m = re.search(r"frame= *(\d+)", ligne)
        if m:
            images = int(m.group(1))
        m = re.search(r"time=(\d+):(\d+):([\d.]+)", ligne)
        if m and info["duree"]:
            fait = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
            if 100 * fait / info["duree"] >= palier:
                noter(f"Recherche des bandes noires : {min(palier, 100)} %")
                palier += 10
    if p.wait() and not annule():
        raise RuntimeError("Recherche des bandes noires :\n" + "\n".join(fin))
    return zone, images


def detecter_bords(info, noter, processus, annule):
    """Lignes à retirer [gauche, droite, haut, bas] parce qu'elles sont noires dans TOUT le film
    (haut/bas, côtés, ou les deux), ou None s'il n'y a rien à retirer."""
    cle = (info["chemin"], os.path.getmtime(info["chemin"]))
    if cle not in _bords_connus:
        noter("Recherche des bandes noires sur tout le film…")
        zone, images = _parcourir(info, True, noter, processus, annule)
        if not annule() and images < info["duree"] / 15:  # trop peu d'images clés pour être sûr
            noter("Images clés trop espacées : examen de toutes les images (plus long).")
            zone, images = _parcourir(info, False, noter, processus, annule)
        if annule():
            return None
        rognage = None
        if zone:
            x1, x2, y1, y2 = zone
            l, h = info["largeur"], info["hauteur"]
            marges = [x1 // 2 * 2, max(l - 1 - x2, 0) // 2 * 2, y1 // 2 * 2, max(h - 1 - y2, 0) // 2 * 2]
            for a, b in ((0, 1), (2, 3)):  # moins de 8 lignes en tout : ce n'est pas une bande
                if marges[a] + marges[b] < 8:
                    marges[a] = marges[b] = 0
            # Une zone trop petite (film très sombre, mesure douteuse) n'est pas rognée.
            if any(marges) and l - marges[0] - marges[1] >= l / 2 and h - marges[2] - marges[3] >= h / 2:
                rognage = marges
        _bords_connus[cle] = rognage
    rognage = _bords_connus[cle]
    if rognage:
        g, d, haut, bas = rognage
        noter(f"Bandes noires présentes dans tout le film : retrait de {haut} lignes en haut, {bas} en bas, "
              f"{g} à gauche, {d} à droite. Image : {info['largeur'] - g - d}×{info['hauteur'] - haut - bas}.")
    else:
        noter("Aucune bande noire permanente : l'image est gardée entière.")
    return rognage


# ---------- réglage automatique de la carte ----------

REGLAGES_GPU = ROOT / "reglage_gpu.json"  # résultat des essais, gardé pour les fois suivantes

# Essai dans un processus à part : un manque de mémoire vidéo peut le faire planter sans danger.
_ESSAI = """
import sys, time
sys.path.insert(0, sys.argv[1])
import moteur, vapoursynth as vs
modele, gpu, largeur, hauteur, fils = sys.argv[2], *map(int, sys.argv[3:7])
core = vs.core
clip = core.std.BlankClip(format=vs.RGBS, width=largeur, height=hauteur, length=400, color=[0.4, 0.5, 0.6])
sortie = moteur.appliquer_rife(core, clip, model_path=str(moteur.ROOT / "rife" / "models" / modele),
                               gpu_id=gpu, gpu_thread=fils, uhd=largeur > 2560)
images = sortie.frames(prefetch=8)
for _ in range(9):  # mise en route, non comptée
    next(images)
debut, n = time.perf_counter(), 0
for _ in images:
    n += 1
    if n >= 16 and time.perf_counter() - debut > 6:
        break
print("VITESSE", n / (time.perf_counter() - debut), flush=True)
"""


def choisir_fils(job, noter, processus, annule):
    """Nombre de calculs RIFE en parallèle le plus rapide pour ce modèle et cette taille d'image."""
    info, modele = job["info"], job["modele"]
    g, d, haut, bas = job.get("rognage") or (0, 0, 0, 0)
    largeur, hauteur = info["largeur"] - g - d, info["hauteur"] - haut - bas
    cle = f"{modele}|{job['gpu']}|{largeur}x{hauteur}"
    try:
        connus = json.loads(REGLAGES_GPU.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        connus = {}
    if cle in connus:
        noter(f"Réglage de la carte : {connus[cle]} calcul(s) en parallèle (mesuré précédemment).")
        return connus[cle]
    noter(f"Réglage de la carte : essais en {largeur}×{hauteur}, une seule fois pour cette taille…")
    mesures = {}
    for fils in (1, 2, 3):
        if annule():
            return None
        p = subprocess.Popen([CMD_TRAVAIL[0], "-c", _ESSAI, str(ROOT), modele, str(job["gpu"]), str(largeur),
                              str(hauteur), str(fils)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             text=True, env=dict(os.environ, PYTHONUTF8="1"), creationflags=SANS_FENETRE)
        processus[:] = [p]
        try:
            sortie = p.communicate(timeout=150)[0]
        except subprocess.TimeoutExpired:
            p.kill()
            sortie = p.communicate()[0]
        m = re.search(r"VITESSE ([\d.]+)", sortie)
        if m and not p.returncode:
            mesures[fils] = float(m.group(1))
            # la sortie d'essai a deux fois plus d'images que la source : une sur deux est calculée
            noter(f"Réglage de la carte : {fils} calcul(s) → {mesures[fils] / 2:.2f} image(s) calculée(s)/s")
        elif not annule():
            noter(f"Réglage de la carte : {fils} calcul(s) → échec (mémoire vidéo insuffisante ?)")
            break
    if annule() or not mesures:
        return None
    meilleur = min(mesures)
    for fils in sorted(mesures):  # un calcul de plus seulement s'il apporte au moins 5 %
        if mesures[fils] > mesures[meilleur] * 1.05:
            meilleur = fils
    noter(f"Réglage de la carte : {meilleur} calcul(s) en parallèle retenu(s).")
    connus[cle] = meilleur
    REGLAGES_GPU.write_text(json.dumps(connus, indent=1), encoding="utf-8")
    return meilleur


def _x265_hdr(info):
    p = []
    if info["transfert"] == "smpte2084":
        p.append("hdr10=1:repeat-headers=1")
    for d in info["donnees_hdr"]:
        t = d.get("side_data_type", "")
        if "Mastering display" in t and "red_x" in d:
            c = lambda k: round(float(Fraction(d[k])) * 50000)
            l = lambda k: round(float(Fraction(d[k])) * 10000)
            p.append(f"master-display=G({c('green_x')},{c('green_y')})B({c('blue_x')},{c('blue_y')})"
                     f"R({c('red_x')},{c('red_y')})WP({c('white_point_x')},{c('white_point_y')})"
                     f"L({l('max_luminance')},{l('min_luminance')})")
        if "Content light" in t:
            p.append(f"max-cll={d.get('max_content', 0)},{d.get('max_average', 0)}")
    return ":".join(p)


MARGE = 15  # secondes lues avant le segment, pour tomber sur une image clé


def codec_st(info):
    """Les sous-titres texte des .mp4 doivent être convertis pour entrer dans un .mkv."""
    return "srt" if info.get("st_texte_mp4") else "copy"


# Formats que le lecteur multimédia de Windows lit sans module supplémentaire
SONS_LUS_PARTOUT = {"aac", "mp3", "flac", "pcm_s16le", "pcm_s24le"}


def son_compatible(job):
    """Options qui ajoutent en tête une piste AAC quand le son d'origine n'est pas lu partout
    (Opus, DTS, TrueHD…). Les pistes d'origine restent copiées telles quelles, à la suite."""
    info = job["info"]
    if not job.get("compatible") or not info["audio"] or info.get("codec_son") in SONS_LUS_PARTOUT:
        return [], []
    return (["-map", "{}:a:0"],
            ["-c:a:0", "aac", "-b:a:0", "384k", "-metadata:s:a:0", "title=Compatible (AAC)",
             "-disposition:a", "0", "-disposition:a:0", "default"])


def depart_segment(info, premiere):
    """Instant du segment dans la numérotation d'origine du fichier."""
    return info["debut_video"] + float(premiere / Fraction(info["fps"]))


def commande_prelevement(job, sortie):
    """Copie, sans réencodage, la seule zone utile du fichier : inutile d'indexer tout le reste."""
    info, fps = job["info"], Fraction(job["info"]["fps"])
    t = max(0.0, info["decalage"] + float(job["premiere"] / fps))
    ss = max(0.0, t - MARGE)
    duree = t - ss + float((job["derniere"] - job["premiere"]) / fps) + 5
    return [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{ss:.6f}", "-t", f"{duree:.6f}", "-i", info["chemin"],
            "-map", "0:v:0", "-map", "0:a?"] + (
            ["-map", "0:s?", "-map", "0:t?"] if job["sous_titres"] else []) + [
            "-c", "copy", "-c:s", codec_st(info), "-copyts", "-map_chapters", "-1", str(sortie)]


def debut_fichier(chemin):
    r = _sortie([str(FFPROBE), "-v", "error", "-show_entries", "format=start_time",
                 "-of", "csv=p=0", str(chemin)])
    return float(r.stdout.strip() or 0)


def commande_extrait(job, source, debut_source, sortie):
    """Audio et sous-titres du segment, copiés depuis le prélèvement. -ss placé après -i :
    placé avant, la copie repartirait de l'image clé précédente et le son serait décalé."""
    info, fps = job["info"], Fraction(job["info"]["fps"])
    t0 = max(0.0, depart_segment(info, job["premiere"]) - debut_source)
    duree = float((job["derniere"] - job["premiere"]) / fps)
    cmd = [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
           "-ss", f"{t0:.6f}", "-t", f"{duree:.6f}", "-map", "0:a?"]
    if Path(sortie).suffix == ".mkv" and job["sous_titres"]:
        cmd += ["-map", "0:s?", "-map", "0:t?"]
    return cmd + ["-c", "copy", "-map_chapters", "-1", str(sortie)]


def _filtre_apercu(info):
    filtre = r"select=not(mod(n-1\,10)),scale=384:-2"
    if info["transfert"] in ("smpte2084", "arib-std-b67"):  # HDR ramené en SDR pour l'affichage
        filtre += (f",zscale=tin={info['transfert']}:pin=bt2020:min=bt2020nc:rin=limited:t=linear:npl=100"
                   ":p=bt709:m=gbr:r=full,format=gbrpf32le,tonemap=hable,"
                   "zscale=tin=linear:pin=bt709:min=gbr:rin=full:t=bt709:m=bt709:r=full")
    return filtre + ",format=yuvj420p"


def sortie_apercu(info):
    """Seconde sortie de ffmpeg : une petite image créée sur dix, sans toucher à la vidéo.
    Le filtre est d'abord essayé à vide : un aperçu impossible ne doit pas bloquer la conversion."""
    filtre = _filtre_apercu(info)
    essai = _sortie([str(FFMPEG), "-v", "error", "-f", "lavfi", "-i",
                     "color=s=64x36:d=0.2,format=yuv420p10le", "-vf", filtre, "-f", "null", "-"])
    if essai.returncode:
        consigner("Aperçu désactivé : " + essai.stderr.strip()[-300:])
        return []
    return ["-map", "0:v:0", "-vf", filtre, "-fps_mode", "passthrough",
            "-c:v", "mjpeg", "-q:v", "4", "-threads", "1", "-f", "image2", "-update", "1",
            "-atomic_writing", "1", str(APERCU)]


def commande_ffmpeg(job, sortie, extrait=None):
    info, fps = job["info"], Fraction(job["info"]["fps"])
    mkv = Path(sortie).suffix.lower() == ".mkv"
    segment = job["premiere"] is not None
    cmd = [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "info", "-nostats"]
    if not segment and abs(info["decalage"]) > 0.001:
        cmd += ["-itsoffset", f"{info['decalage']:.6f}"]
    cmd += ["-f", "yuv4mpegpipe", "-i", "pipe:0"]
    origine = str(extrait) if segment and extrait else info["chemin"]
    cmd += ["-i", origine]
    if mkv and (not segment or extrait):
        # Sous-titres lus à part : très espacés, ils feraient avancer la lecture du son
        # loin devant l'image et le fichier serait illisible au début dans VLC.
        cmd += ["-i", origine]
    cmd += ["-map", "0:v:0"]
    piste, reglages = son_compatible(job) if not segment or extrait else ([], [])
    if not segment or extrait:
        cmd += [p.format(1) for p in piste] + ["-map", "1:a?"]
    if mkv and (not segment or extrait):
        cmd += ["-map", "2:s?", "-map", "2:t?"]
    cmd += ["-map_metadata", "1", "-map_chapters", "-1" if segment else "1",
            "-fps_mode", "passthrough", "-c:a", "copy", *reglages, "-c:s", codec_st(info),
            "-max_muxing_queue_size", "9999"]
    cmd += options_video(job)
    for option, cle in (("-color_primaries", "primaires"), ("-color_trc", "transfert"),
                        ("-colorspace", "matrice"), ("-color_range", "plage")):
        if info[cle] and info[cle] != "unknown":
            cmd += [option, info[cle]]
    if info.get("chroma") in ("left", "center", "topleft", "top", "bottomleft", "bottom"):
        cmd += ["-chroma_sample_location", info["chroma"]]
    if not mkv:
        # Écrit par fragments : lisible pendant la conversion et récupérable après un arrêt.
        # L'index complet est créé ensuite par finaliser().
        if ENCODEURS[job["encodeur"]][1].startswith(("hevc", "libx265")):
            cmd += ["-tag:v", "hvc1"]
        cmd += ["-movflags", "+frag_keyframe+empty_moov+delay_moov+default_base_moof",
                "-frag_duration", "2000000", "-strict", "experimental"]
    return cmd + [str(sortie)] + sortie_apercu(info)


# ---------- processus de calcul (VapourSynth) ----------

def appliquer_rife(core, clip, **options):
    if not hasattr(core, "rife"):  # un second chargement est refusé
        core.std.LoadPlugin(str(DLL))
    return core.rife.RIFE(clip, **options)


def modeles_trt():
    """Modèles utilisables avec TensorRT (vide tant que l'essai n'a pas réussi)."""
    if not (TRT_OK.exists() and PY_TRT.exists()):
        return set()
    return set(TRT_OK.read_text(encoding="utf-8").split())


def appliquer_trt(clip, modele, facteur, largeur, sc):
    from vsrife import rife
    MOTEURS_TRT.mkdir(exist_ok=True)
    return rife(clip, model=modele.removeprefix("rife-v"), auto_download=True, trt=True,
                trt_cache_dir=str(MOTEURS_TRT), trt_max_aux_streams=0,  # ménage la mémoire vidéo
                scale=0.5 if largeur > 2560 else 1.0, sc=sc, sc_threshold=None,
                factor_num=facteur.numerator, factor_den=facteur.denominator)


def flux_video():
    """Réserve la sortie standard à la vidéo : tout autre affichage part dans le journal."""
    video = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return video


def travail(job):
    video = flux_video()
    trt = job.get("moteur") == "tensorrt"
    if trt:
        import torch  # chargé avant VapourSynth pour ses bibliothèques CUDA
    import vapoursynth as vs
    core = vs.core
    core.max_cache_size = 4096

    def dire(texte):
        print(texte, file=sys.stderr, flush=True)

    core.add_log_handler(lambda niveau, message: dire(f"[VapourSynth] {message}"))
    dire(f"Calcul : VapourSynth {vs.__version__}, {core.num_threads} fils")
    info, fps = job["info"], Fraction(job["info"]["fps"])
    options = {"showprogress": 1}
    if info["variable"]:  # cadence variable : remise à cadence fixe sans changer la durée
        options.update(fpsnum=fps.numerator, fpsden=fps.denominator)
    source = job.get("prelevement") or info["chemin"]
    if job.get("prelevement"):
        options["cachemode"] = 0  # fichier temporaire : pas d'index à conserver
        horodatages = ROOT / "horodatages.txt"
        options["timecodes"] = str(horodatages)  # instant d'origine de chaque image
        dire("Indexation du seul prélèvement…")
    else:
        dire("Ouverture et indexation de la source (longue à la première lecture d'un gros fichier)…")
    clip = core.bs.VideoSource(source, **options)
    dire(f"Source prête : {clip.num_frames} images, {clip.width}×{clip.height}, {clip.format.name}")
    if job["premiere"] is not None:
        cible = depart_segment(info, job["premiere"]) - 0.5 / float(fps)
        instants = [float(l) / 1000 for l in horodatages.read_text().splitlines()
                    if l.strip() and not l.startswith("#")]
        horodatages.unlink(missing_ok=True)
        if info["variable"]:  # images régulières à partir du premier instant
            bas = max(0, math.ceil((cible - instants[0]) * float(fps)))
        else:  # première image à partir de l'instant demandé
            bas = bisect.bisect_left(instants, cible)
        nombre = job["derniere"] - job["premiere"]
        if bas >= clip.num_frames:
            raise RuntimeError("Segment introuvable dans le prélèvement.")
        dire(f"Début du segment : image {bas} du prélèvement")
        clip = clip[bas:bas + nombre]
    clip = core.std.AssumeFPS(clip, fpsnum=fps.numerator, fpsden=fps.denominator)
    if job.get("rognage") and (clip.width, clip.height) == (info["largeur"], info["hauteur"]):
        clip = core.std.Crop(clip, *job["rognage"])
        dire(f"Bandes noires retirées : image {clip.width}×{clip.height}")
    matrice = {"bt709": "709", "bt2020nc": "2020ncl", "bt470bg": "470bg", "smpte170m": "170m"}.get(
        info["matrice"], "709" if info["hauteur"] >= 720 else "170m")
    plage = "full" if info["plage"] == "pc" else "limited"
    rgb = core.resize.Bicubic(clip, format=vs.RGBH if trt else vs.RGBS, matrix_in_s=matrice, range_in_s=plage)

    # Changements de plan : RIFE ne doit pas mélanger deux scènes différentes.
    petit = core.resize.Bilinear(clip, 160, 90, format=vs.GRAY8)
    stats = core.std.PlaneStats(petit, petit[1:] + petit[-1:])

    def marquer(n, f):
        image = f[0].copy()
        image.props["_SceneChangeNext"] = int(f[1].props["PlaneStatsDiff"] > 0.12)
        return image

    rgb = core.std.ModifyFrame(rgb, [rgb, stats], marquer)
    facteur = Fraction(job["fps_cible"]) / fps
    if trt:
        dire(f"Chargement de RIFE TensorRT ({job['modele']}), facteur ×{float(facteur):.4g}. "
             "La première préparation d'une résolution est longue.")
        sortie = appliquer_trt(rgb, job["modele"], facteur, info["largeur"], True)
    else:
        fils = job.get("fils") or FILS_GPU.get(job["modele"], 1)
        dire(f"Chargement de RIFE ({job['modele']}), carte n° {job['gpu']}, facteur ×{float(facteur):.4g}, "
             f"{fils} calcul(s) en parallèle")
        sortie = appliquer_rife(core, rgb, model_path=str(ROOT / "rife" / "models" / job["modele"]),
                                gpu_id=job["gpu"], gpu_thread=fils, sc=True,
                                uhd=info["largeur"] > 2560,
                                factor_num=facteur.numerator, factor_den=facteur.denominator)
    # Les images d'origine sont reprises telles quelles (sans aller-retour en RVB) ; les images
    # calculées sont reconverties avec le même placement de la couleur.
    position = {"left": 0, "center": 1, "topleft": 2, "top": 3, "bottomleft": 4, "bottom": 5}.get(
        info.get("chroma"), 0)
    calculees = core.resize.Bicubic(sortie, format=vs.YUV420P10, matrix_s=matrice, range_s=plage,
                                    chromaloc=position)
    originales = core.resize.Bicubic(clip, format=vs.YUV420P10)
    num, den = facteur.numerator, facteur.denominator

    def choisir(n):
        if n * den % num == 0:
            return originales[min(n * den // num, originales.num_frames - 1)]
        return calculees

    sortie = core.std.FrameEval(calculees, choisir)
    dernier = [0.0]

    def progres(fait, total):
        if time.monotonic() - dernier[0] > 0.5 or fait == total:
            dernier[0] = time.monotonic()
            print(f"PROG {fait} {total}", file=sys.stderr, flush=True)

    dire(f"Calcul lancé : {sortie.num_frames} images à produire. La première peut se faire attendre.")
    sortie.output(video, y4m=True, progress_update=progres, prefetch=4)
    video.flush()


def choisir_carte(liste):
    """(numéro, fabricant) de la meilleure carte : NVIDIA, puis carte AMD dédiée, Intel Arc, AMD intégrée,
    Intel intégrée. None si aucune."""
    cartes = []
    for ligne in liste.splitlines():
        m = re.search(r"(\d+)\D{0,3}(NVIDIA|AMD|ATI |Radeon|Intel)", ligne)
        if not m or "Direct3D" in ligne or "Microsoft" in ligne:
            continue
        fabricant = {"Radeon": "AMD", "ATI ": "AMD"}.get(m.group(2), m.group(2))
        if fabricant == "NVIDIA":
            rang = 0
        elif fabricant == "AMD":  # « Radeon Graphics », « Vega 8 », « 780M » : puce intégrée au processeur
            rang = 3 if re.search(r"Radeon(\(TM\))? (Graphics|Vega|\d{3}M\b)", ligne) else 1
        else:
            rang = 2 if "Arc" in ligne else 4
        cartes.append((rang, int(m.group(1)), fabricant))
    return min(cartes)[1:] if cartes else None


def carte_graphique():
    """Numéro Vulkan de la carte qui calculera (la n° 0 est souvent la puce intégrée). Sur Mac : la n° 0."""
    if MAC:
        return 0
    code = ("import sys, vapoursynth as vs; c=vs.core; c.std.LoadPlugin(sys.argv[1]);"
            "b=c.std.BlankClip(format=vs.RGBS,width=64,height=64,length=2);"
            "c.rife.RIFE(b,model_path=sys.argv[2],list_gpu=True).get_frame(0)")
    r = _sortie([CMD_TRAVAIL[0], "-c", code, str(DLL), str(ROOT / "rife" / "models" / "rife-v4.6")])
    carte = choisir_carte(r.stderr + r.stdout)
    return carte[0] if carte else None


# ---------- finalisation ----------

def fin_video(chemin):
    """Instant de fin de la dernière image écrite (0 si le fichier est inexploitable)."""
    p = subprocess.Popen([str(FFPROBE), "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "packet=pts_time,duration_time", "-of", "csv=p=0", str(chemin)],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                         creationflags=SANS_FENETRE)
    fin = 0.0
    for ligne in p.stdout:
        v = ligne.strip().split(",")
        try:
            fin = max(fin, float(v[0]) + (float(v[1]) if len(v) > 1 and v[1] not in ("", "N/A") else 0))
        except ValueError:
            pass
    p.wait()
    return fin


def finaliser(partiel, destination, noter, duree=None, son=None, info=None, job=None):
    """Recopie sans réencodage pour écrire un index complet. son : fichier où reprendre l'audio et
    les sous-titres (ceux d'un fichier interrompu s'arrêtent avant l'image), coupés à duree."""
    temporaire = destination.with_name(destination.stem + ".index" + destination.suffix)
    cmd = [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-i", str(partiel)]
    a = "0"
    if son:
        cmd += ["-i", str(son), "-i", str(son)]  # 1 : son ; 2 : sous-titres (voir commande_ffmpeg)
        a = "1"
    st = "2" if son else "0"
    if duree:
        cmd += ["-t", f"{duree:.6f}"]
    piste, reglages = son_compatible(job) if son and job else ([], [])
    cmd += ["-map", "0:v", *[p.format(a) for p in piste], "-map", f"{a}:a?"]
    if not son or destination.suffix.lower() == ".mkv":
        cmd += ["-map", f"{st}:s?", "-map", f"{st}:t?"]
    cmd += ["-c", "copy", "-map_metadata", a, "-map_chapters", "-1" if son else "0"]
    if son:
        cmd += [*reglages, "-c:s", codec_st(info)]
    if destination.suffix.lower() == ".mp4":
        cmd += [*marque_hevc(partiel), "-movflags", "+faststart", "-strict", "experimental"]
    cmd.append(str(temporaire))
    noter("Création de l'index du fichier…")
    noter(subprocess.list2cmdline(cmd))
    r = _sortie(cmd)
    if r.returncode:
        temporaire.unlink(missing_ok=True)
        raise RuntimeError("Création de l'index :\n" + r.stderr.strip()[-800:])
    os.replace(temporaire, destination)


def effacer(chemin, noter):
    try:
        chemin.unlink(missing_ok=True)
    except OSError:  # encore ouvert dans un lecteur
        noter(f"Fichier temporaire encore ouvert ailleurs, à supprimer à la main : {chemin}")


# ---------- conversion complète ----------

class Conversion:
    def __init__(self, job, destination):
        self.job, self.destination = job, Path(destination)
        self.processus, self.annule = [], False
        self.conserve = None  # fichier incomplet gardé après une annulation

    def annuler(self):
        self.annule = True
        for p in self.processus:
            if p.poll() is None:
                p.kill()

    def executer(self, suivi, noter=consigner):
        """suivi(images_faites, images_totales) ; noter(texte) alimente le journal."""
        if self.destination.resolve() == Path(self.job["info"]["chemin"]).resolve():
            raise ValueError("La destination doit être différente de la source.")
        partiel = self.destination.with_name(self.destination.stem + ".partiel" + self.destination.suffix)
        fichier_job = ROOT / "job.json"
        fichier_job.write_text(json.dumps(self.job), encoding="utf-8")
        mkv = self.destination.suffix.lower() == ".mkv"
        extrait = ROOT / ("extrait.mkv" if mkv else "extrait.mka")
        self.job["sous_titres"] = mkv
        prelevement = ROOT / "prelevement.mkv"
        extrait_utile = self.job["premiere"] is not None and bool(self.job["info"]["audio"])
        env = dict(os.environ, PYTHONUTF8="1")
        dernieres = []
        garder_partiel = False

        def lire(flux, prefixe=""):
            for brute in flux:
                ligne = brute.decode("utf-8", "replace").rstrip().split("\r")[-1]
                m = re.match(r"PROG (\d+) (\d+)", ligne)
                if m:
                    suivi(int(m.group(1)), int(m.group(2)))
                elif ligne:
                    noter(prefixe + ligne)
                    dernieres.append(prefixe + ligne)
                    del dernieres[:-12]

        APERCU.unlink(missing_ok=True)
        noter(f"Destination : {self.destination}")
        noter("Réglages : " + json.dumps({k: v for k, v in self.job.items() if k != "info"}, ensure_ascii=False))
        def etape(cmd, titre):
            noter(titre)
            noter(subprocess.list2cmdline(cmd))
            p = subprocess.Popen(cmd, stderr=subprocess.PIPE, creationflags=SANS_FENETRE)
            self.processus = [p]
            lire(p.stderr, "[ffmpeg] ")
            if p.wait() and not self.annule:
                raise RuntimeError(titre + "\n" + "\n".join(dernieres))

        try:
            if self.job.get("rogner"):
                self.job["rognage"] = detecter_bords(self.job["info"], noter, self.processus,
                                                     lambda: self.annule)
                if self.annule:
                    return False
                fichier_job.write_text(json.dumps(self.job), encoding="utf-8")
            if self.job.get("moteur") != "tensorrt":
                self.job["fils"] = choisir_fils(self.job, noter, self.processus, lambda: self.annule)
                if self.annule:
                    return False
                fichier_job.write_text(json.dumps(self.job), encoding="utf-8")
            if self.job["premiere"] is not None:
                etape(commande_prelevement(self.job, prelevement), "Prélèvement de la zone du segment…")
                if self.annule:
                    return False
                self.job["prelevement"] = str(prelevement)
                fichier_job.write_text(json.dumps(self.job), encoding="utf-8")
                if extrait_utile:
                    etape(commande_extrait(self.job, prelevement, debut_fichier(prelevement), extrait),
                          "Découpe de l'audio du segment…")
            if self.annule:
                return False
            av2 = self.job["encodeur"] == "av2"
            cmd = (commande_av2(self.job, partiel) if av2
                   else commande_ffmpeg(self.job, partiel, extrait if extrait_utile else None))
            noter(subprocess.list2cmdline(cmd))
            programme = list(CMD_TRAVAIL)
            if self.job.get("moteur") == "tensorrt":
                programme[0] = str(PY_TRT)
            calcul = subprocess.Popen(programme + [str(fichier_job)], stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, env=env, creationflags=SANS_FENETRE)
            self.processus = [calcul]
            encodage = subprocess.Popen(cmd, stdin=calcul.stdout, stderr=subprocess.PIPE,
                                        creationflags=SANS_FENETRE)
            self.processus.append(encodage)
            calcul.stdout.close()
            lecteur = threading.Thread(target=lire, args=(encodage.stderr, "[AV2] " if av2 else "[ffmpeg] "),
                                       daemon=True)
            lecteur.start()
            lire(calcul.stderr)
            codes = (calcul.wait(), encodage.wait())
            lecteur.join(10)
            noter(f"Fin des processus : calcul={codes[0]}, ffmpeg={codes[1]}")
            if self.annule:
                self.garder(partiel, noter, extrait if extrait_utile else None)
                return False
            if any(codes):
                raise RuntimeError("\n".join(dernieres) or f"Échec (codes {codes})")
            if av2:
                os.replace(partiel, self.destination)
                if self.job["info"]["audio"]:
                    extraire_son(extrait if extrait_utile else self.job["info"]["chemin"],
                                 self.destination.with_suffix(".mka"), noter)
                return True
            if mkv:
                try:
                    os.replace(partiel, self.destination)
                except OSError:  # ouvert dans un lecteur : Windows refuse de le renommer
                    finaliser(partiel, self.destination, noter)
            else:
                try:
                    finaliser(partiel, self.destination, noter)
                except Exception:
                    garder_partiel = True  # la vidéo est complète : ne pas la perdre
                    raise
            return True
        finally:
            for p in self.processus:
                if p.poll() is None:
                    p.kill()
                    p.wait()
            if not garder_partiel:
                effacer(partiel, noter)
            extrait.unlink(missing_ok=True)
            prelevement.unlink(missing_ok=True)
            (ROOT / "horodatages.txt").unlink(missing_ok=True)

    def garder(self, partiel, noter, extrait):
        """Après une annulation : indexe ce qui a été calculé et le garde sous un autre nom."""
        av2 = self.job["encodeur"] == "av2"  # .ivf brut : rien à indexer
        duree = 0 if av2 else fin_video(partiel) if partiel.exists() else 0
        if duree <= 0 and not (av2 and partiel.exists() and partiel.stat().st_size > 32):
            noter("Rien à conserver : aucune image n'avait encore été enregistrée.")
            return
        cible = self.destination.with_name(self.destination.stem + "_incomplet" + self.destination.suffix)
        n = 2
        while cible.exists():
            cible = self.destination.with_name(
                f"{self.destination.stem}_incomplet_{n}{self.destination.suffix}")
            n += 1
        if av2:
            os.replace(partiel, cible)
            self.conserve = cible
            noter(f"Vidéo AV2 partielle conservée (sans son) : {cible}")
            return
        try:
            info = self.job["info"]
            son = extrait if self.job["premiere"] is not None else info["chemin"]
            finaliser(partiel, cible, noter, duree, son if info["audio"] else None, info, self.job)
        except (RuntimeError, OSError) as e:
            noter(f"Index impossible ({e}). Le fichier brut est conservé.")
            os.replace(partiel, cible)
        self.conserve = cible
        noter(f"Partie calculée conservée ({duree:.1f} s) : {cible}")


if __name__ == "__main__":
    travail(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
