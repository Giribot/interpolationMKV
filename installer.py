"""Crée le venv dans ce dossier et télécharge ffmpeg, le filtre RIFE et ses modèles."""
import hashlib, json, platform, re, shutil, subprocess, sys, traceback, urllib.request, venv, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / "venv"
MAC = sys.platform == "darwin"  # version macOS : expérimentale
PY = VENV / "bin" / "python" if MAC else VENV / "Scripts" / "python.exe"
DL = ROOT / "telechargements"
API = "https://api.github.com/repos/"
RIFE_DEPOT = "styler00dollar/VapourSynth-RIFE-ncnn-Vulkan"


def ouvrir(url):
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "installateur-interpolation"}), timeout=120)


def lire_json(url):
    with ouvrir(url) as r:
        return json.load(r)


def telecharger(url, dest, digest=None):
    if dest.exists():
        return dest
    print("  ", url, flush=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    with ouvrir(url) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    if digest and digest.startswith("sha256:"):
        h = hashlib.sha256()
        with open(tmp, "rb") as f:
            for bloc in iter(lambda: f.read(1 << 20), b""):
                h.update(bloc)
        if h.hexdigest() != digest[7:]:
            sys.exit(f"Fichier corrompu : {dest.name}")
    tmp.replace(dest)
    return dest


def noter(texte):
    print(texte, flush=True)
    with open(ROOT / "installation.log", "a", encoding="utf-8") as f:
        f.write(texte + "\n")


def main():
    if sys.version_info < (3, 12):
        sys.exit("Python 3.12 ou plus récent est nécessaire.")
    print("=== 1/4 venv et bibliothèques", flush=True)
    if not PY.exists():
        venv.create(VENV, with_pip=True)
    if subprocess.run([str(PY), "-m", "pip", "--version"], capture_output=True).returncode:
        print("pip absent du venv : reparation", flush=True)
        subprocess.run([str(PY), "-m", "ensurepip", "--upgrade", "--default-pip"], check=True)
    subprocess.run([str(PY), "-m", "pip", "install", "--upgrade", "pip", "PySide6",
                    "vapoursynth", "vapoursynth-bestsource"], check=True)

    print("=== 2/4 ffmpeg", flush=True)
    bin_ = ROOT / "bin"
    if MAC:  # FFmpeg installé par Homebrew, relié dans bin/
        bin_.mkdir(exist_ok=True)
        for nom in ("ffmpeg", "ffprobe"):
            trouve = shutil.which(nom) or next((str(Path(d) / nom) for d in ("/opt/homebrew/bin", "/usr/local/bin")
                                                if (Path(d) / nom).exists()), None)
            if not trouve:
                sys.exit("FFmpeg introuvable : dans le Terminal, tapez  brew install ffmpeg  puis relancez.")
            (bin_ / nom).unlink(missing_ok=True)
            (bin_ / nom).symlink_to(trouve)
    elif not (bin_ / "ffmpeg.exe").exists() or not (bin_ / "ffprobe.exe").exists():
        fichiers = lire_json(API + "BtbN/FFmpeg-Builds/releases/tags/latest")["assets"]
        # Version stable la plus ancienne proposée : moins exigeante pour le pilote NVIDIA
        choix = sorted((a for a in fichiers if re.match(r"ffmpeg-n[\d.]+-latest-win64-gpl-[\d.]+\.zip$", a["name"])),
                       key=lambda a: [int(x) for x in re.findall(r"\d+", a["name"].split("-")[1])])
        if not choix:
            sys.exit("Aucune version de ffmpeg trouvée.")
        a = choix[0]
        archive = telecharger(a["browser_download_url"], DL / a["name"], a.get("digest"))
        bin_.mkdir(exist_ok=True)
        with zipfile.ZipFile(archive) as z:
            for n in z.namelist():
                if n.endswith(("/ffmpeg.exe", "/ffprobe.exe")):
                    (bin_ / Path(n).name).write_bytes(z.read(n))

    print("=== 3/4 filtre RIFE et modèles", flush=True)
    if MAC:
        filtre = f"librife_macos_{'arm64' if platform.machine() == 'arm64' else 'x86-64'}.dylib"
    else:
        filtre = "librife_windows_x86-64.dll"
    for a in lire_json(API + RIFE_DEPOT + "/releases/tags/r9_mod_v33")["assets"]:
        if a["name"] == filtre:
            telecharger(a["browser_download_url"], ROOT / "rife" / a["name"], a.get("digest"))
    for modele in ("rife-v4.6", "rife-v4.26"):
        for f in lire_json(f"{API}{RIFE_DEPOT}/contents/models/{modele}_ensembleFalse"):
            telecharger(f["download_url"], ROOT / "rife" / "models" / modele / f["name"])

    print("=== 4/4 vérifications", flush=True)
    code = """
import sys
sys.path.insert(0, sys.argv[1])
import moteur, vapoursynth as vs
core = vs.core
gpu = moteur.carte_graphique()
assert gpu is not None, "aucune carte graphique NVIDIA, AMD ou Intel compatible Vulkan"
print("Carte graphique n.", gpu)
core.bs  # lecteur video
noir = core.std.BlankClip(format=vs.RGBS, width=640, height=360, length=4)
for modele in moteur.MODELES.values():
    moteur.appliquer_rife(core, noir, model_path=str(moteur.ROOT / "rife" / "models" / modele),
                          gpu_id=gpu).get_frame(1)
    print("OK", modele)
"""
    r = subprocess.run([str(PY), "-X", "faulthandler", "-c", code, str(ROOT)], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    noter(r.stdout + r.stderr + f"code de sortie verification : {r.returncode}")
    if r.returncode:
        sys.exit("La verification a echoue : voir installation.log")
    ext = "" if MAC else ".exe"
    for encodeur in ["hevc_videotoolbox"] if MAC else ["hevc_nvenc", "hevc_amf", "hevc_qsv"]:
        r = subprocess.run([str(bin_ / ("ffmpeg" + ext)), "-v", "error", "-f", "lavfi", "-i",
                            "color=s=640x360:d=0.2", "-c:v", encodeur, "-pix_fmt", "p010le", "-f", "null", "-"],
                           capture_output=True)
        if r.returncode == 0:
            noter(f"Encodage materiel OK ({encodeur})")
            break
    else:
        noter("Encodage materiel indisponible (pilote a mettre a jour ?) : le programme utilisera x265.")
    print("\nTermine. " + ("Lancez : sh lancer_mac.command" if MAC else "Lancez lancer.bat"))


if __name__ == "__main__":
    (ROOT / "installation.log").unlink(missing_ok=True)
    try:
        main()
    except SystemExit as e:
        noter(str(e))
        raise
    except BaseException:
        noter(traceback.format_exc())
        raise
