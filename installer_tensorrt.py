"""Installe le second moteur (RIFE par TensorRT) dans venv_trt, puis l'essaie sur votre carte.
Le moteur Vulkan et son venv ne sont pas modifiés."""
import os, shutil, subprocess, sys, traceback, venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / "venv_trt"
PY = VENV / "Scripts" / "python.exe"
TMP = ROOT / "telechargements" / "tmp"
JOURNAL = ROOT / "installation_trt.log"
TORCH = "https://download.pytorch.org/whl/cu132"
NVIDIA = "https://pypi.nvidia.com"


def noter(texte):
    print(texte, flush=True)
    with open(JOURNAL, "a", encoding="utf-8") as f:
        f.write(texte + "\n")


def lancer(cmd):
    """Exécute en affichant la sortie et en la gardant dans le journal."""
    noter("> " + subprocess.list2cmdline(cmd))
    env = dict(os.environ, TEMP=str(TMP), TMP=str(TMP), PYTHONUTF8="1", PYTHONUNBUFFERED="1")
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace")
    for ligne in p.stdout:
        noter(ligne.rstrip())
    if p.wait():
        sys.exit("Échec : voir installation_trt.log")


def main():
    if sys.version_info < (3, 12):
        sys.exit("Python 3.12 ou plus récent est nécessaire.")
    libre = shutil.disk_usage(ROOT).free / 1e9
    if libre < 15:
        sys.exit(f"Il faut environ 15 Go libres sur ce disque ({libre:.0f} Go disponibles).")
    smi = shutil.which("nvidia-smi")
    if smi:
        r = subprocess.run([smi, "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
                           capture_output=True, text=True)
        noter("Carte : " + r.stdout.strip())
        version = r.stdout.split(",")[1].strip() if r.returncode == 0 and "," in r.stdout else ""
        if version and int(version.split(".")[0]) < 580:
            sys.exit(f"Pilote NVIDIA {version} trop ancien : installez la version 580 ou plus récente, "
                     "puis relancez.")
    TMP.mkdir(parents=True, exist_ok=True)

    noter("=== 1/3 bibliothèques (plusieurs Go à télécharger)")
    if not PY.exists():
        venv.create(VENV, with_pip=True)
    if subprocess.run([str(PY), "-m", "pip", "--version"], capture_output=True).returncode:
        lancer([str(PY), "-m", "ensurepip", "--upgrade", "--default-pip"])
    pip = [str(PY), "-m", "pip", "install", "--no-cache-dir", "--progress-bar", "off"]
    lancer(pip + ["--upgrade", "pip", "setuptools", "wheel", "packaging"])
    lancer(pip + ["torch==2.15.*", "torch_tensorrt==2.15.0",
                  "--extra-index-url", TORCH, "--extra-index-url", NVIDIA])
    lancer(pip + ["vsrife==5.7.0", "vapoursynth", "vapoursynth-bestsource",
                  "torch==2.15.*", "--extra-index-url", TORCH])

    noter("=== 2/3 vérification de CUDA")
    lancer([str(PY), "-c", "import torch, torch_tensorrt, tensorrt; print(torch.__version__, "
            "tensorrt.__version__); assert torch.cuda.is_available(), 'CUDA indisponible'; "
            "print(torch.cuda.get_device_name(0))"])

    noter("=== 3/3 essai en 3840×1740 (la préparation de chaque modèle est longue : laissez faire)")
    lancer([str(PY), str(ROOT / "bench_trt.py")])
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    JOURNAL.unlink(missing_ok=True)
    try:
        main()
    except SystemExit as e:
        noter(str(e))
        raise
    except BaseException:
        noter(traceback.format_exc())
        raise
