"""Prépare et mesure RIFE TensorRT en 3840×1740. Résultats dans bench_trt.txt."""
import subprocess, sys, time
from fractions import Fraction
import moteur

SORTIE = moteur.ROOT / "bench_trt.txt"


def mesurer(modele):
    import torch
    import vapoursynth as vs
    core = vs.core
    clip = core.std.BlankClip(format=vs.RGBH, width=3840, height=1740, length=40, color=[0.3, 0.5, 0.7])
    r = moteur.appliquer_trt(clip, modele, Fraction(2), 3840, False)
    r.get_frame(1)  # préparation et chargement, hors chronomètre
    images = list(range(3, 63, 2))  # uniquement des images calculées
    t = time.perf_counter()
    for f in [r.get_frame_async(n) for n in images]:
        f.result()
    print(f"VITESSE {len(images) / (time.perf_counter() - t):.2f}", flush=True)


def noter(texte):
    print(texte, flush=True)
    with open(SORTIE, "a", encoding="utf-8") as f:
        f.write(texte + "\n")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        mesurer(sys.argv[1])
        sys.exit()
    SORTIE.unlink(missing_ok=True)
    moteur.TRT_OK.unlink(missing_ok=True)
    reussis = []
    for modele in ("rife-v4.6", "rife-v4.26"):
        noter(f"{modele} : préparation puis mesure…")
        vitesse, fin = None, []
        p = subprocess.Popen([sys.executable, __file__, modele], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        for ligne in p.stdout:
            print(ligne.rstrip(), flush=True)
            fin = (fin + [ligne.rstrip()])[-25:]
            if ligne.startswith("VITESSE "):
                vitesse = ligne.split()[1]
        if p.wait() == 0 and vitesse:
            reussis.append(modele)
            noter(f"{modele} : {vitesse} images calculées/s")
        else:
            noter(f"{modele} : échec\n" + "\n".join(fin))
    if reussis:
        moteur.TRT_OK.write_text("\n".join(reussis), encoding="utf-8")
    noter("Terminé. " + ("TensorRT est disponible dans le programme." if reussis else
                         "TensorRT ne fonctionne pas sur cette machine : gardez Vulkan."))
