"""Tesseract baseline against both CNN models. Run inside bill_watchdog_project: python experiments.py"""
import json
import numpy as np
from PIL import Image
from bill_watchdog.meter import cnn, synth
from bill_watchdog.meter.testset import _tesseract
from bill_watchdog.meter.train import edit_distance

N = 300
W = {k: cnn.load_weights(f"bill_watchdog/meter/weights/{f}.npz")
     for k, f in (("CNN v1", "meter_cnn"), ("CNN v2", "meter_cnn_v2"))}
results = []
for wide in (False, True):
    for level in (0.1, 0.35, 0.6, 0.9):
        score = {m: [0, 0.0] for m in ("Tesseract", "CNN v1", "CNN v2")}
        for i in range(N):
            arr, label, _ = synth.make_sample(9_000_000 + i, level, wide)     # seeds not used in training
            img = Image.fromarray((arr * 255).astype(np.uint8))
            read = {k: cnn.read_strip(img, w)[0] for k, w in W.items()}
            read["Tesseract"] = _tesseract(img.resize((img.width * 4, img.height * 4), Image.LANCZOS)) or ""
            for m, p in read.items():
                score[m][0] += p == label
                score[m][1] += max(len(label) - edit_distance(p, label), 0) / len(label)
        row = {"style": "broad" if wide else "original", "level": level, "n": N,
               **{m: {"whole": s[0] / N, "digit": s[1] / N} for m, s in score.items()}}
        results.append(row)
        print(row, flush=True)
json.dump(results, open("experiment_results.json", "w"), indent=1)
