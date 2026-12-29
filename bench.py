"""Mesure la vitesse de RIFE sur votre carte, en 3840×1740. Résultats dans bench.txt."""
import subprocess, sys, time
import moteur

SORTIE = moteur.ROOT / "bench.txt"


def mesurer(modele, fils, gpu):
    import vapoursynth as vs
    core = vs.core
    clip = core.std.BlankClip(format=vs.RGBS, width=3840, height=1740, length=40, color=[0.3, 0.5, 0.7])
    r = moteur.appliquer_rife(core, clip, model_path=str(moteur.ROOT / "rife" / "models" / modele),
                              gpu_id=gpu, gpu_thread=fils, uhd=True, factor_num=2, factor_den=1)
    r.get_frame(1)  # chargement, hors chronomètre
    images = [n for n in range(3, 63, 2)]  # uniquement des images calculées
    t = time.perf_counter()
    for f in [r.get_frame_async(n) for n in images]:
        f.result()
    print(f"{len(images) / (time.perf_counter() - t):.2f}")


def noter(texte):
    print(texte, flush=True)
    with open(SORTIE, "a", encoding="utf-8") as f:
        f.write(texte + "\n")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        mesurer(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
        sys.exit()
    SORTIE.unlink(missing_ok=True)
    gpu = moteur.carte_graphique()
    noter(f"Carte NVIDIA : {gpu}")
    for modele in ("rife-v4.26", "rife-v4.6"):
        for fils in (1, 2, 3):
            r = subprocess.run([sys.executable, __file__, modele, str(fils), str(gpu)],
                               capture_output=True, text=True, errors="replace")
            lignes = r.stdout.split()
            noter(f"{modele}, {fils} tâche(s) : " + (f"{lignes[-1]} images calculées/s" if not r.returncode and lignes
                  else "échec (mémoire insuffisante ?) " + r.stderr.strip()[-200:]))
    noter("Terminé.")
