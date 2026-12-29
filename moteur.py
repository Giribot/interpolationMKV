"""Analyse, interpolation (VapourSynth + RIFE) et encodage (ffmpeg)."""
import bisect, json, math, os, platform, re, subprocess, sys, threading, time
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXE = ".exe" if os.name == "nt" else ""
FFMPEG = ROOT / "bin" / ("ffmpeg" + EXE)
FFPROBE = ROOT / "bin" / ("ffprobe" + EXE)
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
    if job["encodeur"] == "nvenc" and MAC:  # encodeur matériel d'Apple
        qualite = ["-q:v", "65"] if platform.machine() == "arm64" else ["-b:v", "12M"]  # Mac Intel : débit fixe
        cmd += ["-c:v", "hevc_videotoolbox", *qualite, "-profile:v", "main10", "-pix_fmt", "p010le"]
    elif job["encodeur"] == "nvenc":
        cmd += ["-c:v", "hevc_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-cq", "16",
                "-b:v", "0", "-spatial-aq", "1", "-profile:v", "main10", "-pix_fmt", "p010le"]
    else:
        cmd += ["-c:v", "libx265", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p10le"]
        hdr = _x265_hdr(info)
        if hdr:
            cmd += ["-x265-params", hdr]
    for option, cle in (("-color_primaries", "primaires"), ("-color_trc", "transfert"),
                        ("-colorspace", "matrice"), ("-color_range", "plage")):
        if info[cle] and info[cle] != "unknown":
            cmd += [option, info[cle]]
    if info.get("chroma") in ("left", "center", "topleft", "top", "bottomleft", "bottom"):
        cmd += ["-chroma_sample_location", info["chroma"]]
    if not mkv:
        # Écrit par fragments : lisible pendant la conversion et récupérable après un arrêt.
        # L'index complet est créé ensuite par finaliser().
        cmd += ["-tag:v", "hvc1", "-movflags", "+frag_keyframe+empty_moov+delay_moov+default_base_moof",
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
        dire(f"Chargement de RIFE ({job['modele']}), carte n° {job['gpu']}, facteur ×{float(facteur):.4g}, "
             f"{FILS_GPU.get(job['modele'], 1)} calcul(s) en parallèle")
        sortie = appliquer_rife(core, rgb, model_path=str(ROOT / "rife" / "models" / job["modele"]),
                                gpu_id=job["gpu"], gpu_thread=FILS_GPU.get(job["modele"], 1), sc=True,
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


def carte_nvidia():
    """Numéro Vulkan de la carte NVIDIA (la n° 0 est souvent la puce Intel). Sur Mac : la carte n° 0."""
    if MAC:
        return 0
    code = ("import sys, vapoursynth as vs; c=vs.core; c.std.LoadPlugin(sys.argv[1]);"
            "b=c.std.BlankClip(format=vs.RGBS,width=64,height=64,length=2);"
            "c.rife.RIFE(b,model_path=sys.argv[2],list_gpu=True).get_frame(0)")
    r = _sortie([CMD_TRAVAIL[0], "-c", code, str(DLL), str(ROOT / "rife" / "models" / "rife-v4.6")])
    for ligne in (r.stderr + r.stdout).splitlines():
        m = re.search(r"(\d+)\D{0,3}NVIDIA", ligne)
        if m and "Direct3D" not in ligne:
            return int(m.group(1))
    return None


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
        cmd += ["-tag:v", "hvc1", "-movflags", "+faststart", "-strict", "experimental"]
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
            cmd = commande_ffmpeg(self.job, partiel, extrait if extrait_utile else None)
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
            lecteur = threading.Thread(target=lire, args=(encodage.stderr, "[ffmpeg] "), daemon=True)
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
        duree = fin_video(partiel) if partiel.exists() else 0
        if duree <= 0:
            noter("Rien à conserver : aucune image n'avait encore été enregistrée.")
            return
        cible = self.destination.with_name(self.destination.stem + "_incomplet" + self.destination.suffix)
        n = 2
        while cible.exists():
            cible = self.destination.with_name(
                f"{self.destination.stem}_incomplet_{n}{self.destination.suffix}")
            n += 1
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
