"""Train the meter-reading CNN (TensorFlow/Keras) on synthetic LCD digits and export NumPy weights.

Run on Google Colab or any machine that has TensorFlow (the app itself does not need it):

    pip install tensorflow pillow numpy
    python -m bill_watchdog.meter.train --train-samples 30000 --epochs 20

It can be stopped and re-run: generated data and the latest checkpoint are cached in --cache.
Real bill photos are NEVER used for training; they are only a test set (--real-dir, optional).
"""
import argparse
import json
import os
import re
import time

import numpy as np

from . import cnn
from .synth import BLANK, H, W, make_dataset

CHUNK = 3000


def _tf():
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
    import tensorflow as tf
    return tf


def build_model():
    tf = _tf()
    L = tf.keras.layers
    inp = L.Input((H, W, 1))
    x = inp
    for ch, pool in zip((16, 32, 64, 64), cnn.POOLS):
        x = L.Conv2D(ch, 3, padding="same", use_bias=False)(x)
        x = L.BatchNormalization()(x)
        x = L.ReLU()(x)
        x = L.MaxPool2D(pool)(x)
    x = L.Permute((2, 1, 3))(x)                                   # columns become the "time" axis
    x = L.Reshape((W // 4, -1))(x)
    x = L.Dropout(0.15)(x)
    out = L.Dense(BLANK + 1)(x)                                   # digit scores + CTC blank, per column
    return tf.keras.Model(inp, out)


def ctc_loss(y_true, y_pred):
    tf = _tf()
    y_true = tf.cast(y_true, tf.int32)
    label_len = tf.reduce_sum(tf.cast(y_true >= 0, tf.int32), axis=1)
    labels = tf.where(y_true < 0, 0, y_true)
    logit_len = tf.fill([tf.shape(y_pred)[0]], tf.shape(y_pred)[1])
    return tf.reduce_mean(tf.nn.ctc_loss(labels, y_pred, label_len, logit_len,
                                         logits_time_major=False, blank_index=BLANK))


def export_numpy(model, path):
    """Fold every BatchNorm into its convolution and save plain arrays for cnn.py."""
    out, convs, bns = {}, [l for l in model.layers if l.__class__.__name__ == "Conv2D"], \
        [l for l in model.layers if l.__class__.__name__ == "BatchNormalization"]
    for i, (c, bn) in enumerate(zip(convs, bns), 1):
        w = c.get_weights()[0]
        gamma, beta, mean, var = bn.get_weights()
        scale = gamma / np.sqrt(var + bn.epsilon)
        out[f"w{i}"] = (w * scale).astype(np.float32)
        out[f"b{i}"] = (beta - mean * scale).astype(np.float32)
    dense = [l for l in model.layers if l.__class__.__name__ == "Dense"][0]
    out["wd"], out["bd"] = [a.astype(np.float32) for a in dense.get_weights()]
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    np.savez_compressed(path, **out)
    return out


def edit_distance(a, b):
    d = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, cb in enumerate(b, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (ca != cb))
    return d[-1]


def evaluate(images, labels, weights):
    """Sequence accuracy (whole number right) and character accuracy, using the NumPy network."""
    seq = chars = total = 0
    preds = []
    for img, lab in zip(images, labels):
        pred, _, _ = cnn.decode(cnn.logits(cnn.normalize(img.reshape(H, W)), weights))
        preds.append(pred)
        seq += pred == lab
        chars += max(len(lab) - edit_distance(pred, lab), 0)
        total += len(lab)
    return {"sequence_accuracy": seq / len(labels), "character_accuracy": chars / total, "n": len(labels)}, preds


class OutOfTime(Exception):
    pass


def load_chunks(cache, name, n, seed0, deadline=None, wide=False):
    """Generate (or load) n samples in cached chunks, so an interrupted run can resume."""
    os.makedirs(cache, exist_ok=True)
    X, Y, labs, hard = [], [], [], []
    for k in range(0, n, CHUNK):
        f = os.path.join(cache, f"{name}_{seed0 + k}.npz")
        if not os.path.exists(f):
            if deadline and time.time() > deadline:
                raise OutOfTime
            x, y, l, h = make_dataset(min(CHUNK, n - k), seed0 + k, wide=wide)
            np.savez_compressed(f, x=x, y=y, l=np.array(l), h=h)
            print(f"generated {name} chunk {k // CHUNK + 1}/{-(-n // CHUNK)}", flush=True)
        z = np.load(f)
        X.append(z["x"]); Y.append(z["y"]); labs += list(z["l"]); hard.append(z["h"])
    return np.concatenate(X), np.concatenate(Y), labs, np.concatenate(hard)


def report_for(Xv, Lv, Hv, weights):
    out = {"overall": evaluate(Xv, Lv, weights)[0], "by_hardness": {}}
    for h in sorted(set(Hv.tolist())):
        idx = [i for i, v in enumerate(Hv) if v == h]
        out["by_hardness"][str(round(h, 2))] = evaluate(Xv[idx], [Lv[i] for i in idx], weights)[0]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--train-samples", type=int, default=30000)
    ap.add_argument("--val-samples", type=int, default=3000)
    ap.add_argument("--wide-samples", type=int, default=0, help="extra training images in the broader 'wide' style")
    ap.add_argument("--wide-val", type=int, default=1500)
    ap.add_argument("--old-samples", type=int, default=None, help="use only this many original-style training images")
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--init-from", default=None, help="Keras weights (.h5) to start from (fine-tuning)")
    ap.add_argument("--tag", default="", help="name of this run (keeps its checkpoint apart from other runs)")
    ap.add_argument("--cache", default="meter_cache")
    ap.add_argument("--out", default=cnn.WEIGHTS)
    ap.add_argument("--max-seconds", type=float, default=1e9, help="stop after this long (re-run to continue)")
    a = ap.parse_args(argv)
    t0 = time.time()
    tf = _tf()
    deadline = t0 + a.max_seconds
    suffix = f"_{a.tag}" if a.tag else ""

    # training seeds 0.., validation 10_000_000.., wide training 40_000_000.., wide validation 50_000_000.. (never overlap)
    try:
        Xtr, Ytr, _, _ = load_chunks(a.cache, "train", a.old_samples or a.train_samples, 0, deadline)
        Xva, Yva, Lva, Hva = load_chunks(a.cache, "val", a.val_samples, 10_000_000, deadline)
        if a.wide_samples:
            Xw, Yw, _, _ = load_chunks(a.cache, "trainwide", a.wide_samples, 40_000_000, deadline, wide=True)
            Xtr, Ytr = np.concatenate([Xtr, Xw]), np.concatenate([Ytr, Yw])
        Xvw = Yvw = Lvw = Hvw = None
        if a.wide_samples:
            Xvw, Yvw, Lvw, Hvw = load_chunks(a.cache, "valwide", a.wide_val, 50_000_000, deadline, wide=True)
    except OutOfTime:
        print("time budget reached while generating data; re-run the same command to continue")
        return
    Xval = np.concatenate([Xva, Xvw]) if Xvw is not None else Xva
    Yval = np.concatenate([Yva, Yvw]) if Xvw is not None else Yva
    Xtr_n, Xval_n = cnn.normalize(Xtr), cnn.normalize(Xval)

    ckpt = os.path.join(a.cache, f"model{suffix}.weights.h5")
    state = os.path.join(a.cache, f"state{suffix}.json")
    model = build_model()
    done = 0
    if os.path.exists(ckpt) and os.path.exists(state):
        model.load_weights(ckpt)
        done = json.load(open(state))["epochs_done"]
        print(f"resuming after {done} epochs")
    elif a.init_from:
        model.load_weights(a.init_from)
        print(f"starting from {a.init_from}")
    steps = -(-len(Xtr) // a.batch)
    lr = tf.keras.optimizers.schedules.CosineDecay(a.lr, a.epochs * steps, alpha=0.02)
    model.compile(tf.keras.optimizers.Adam(lr), loss=ctc_loss)
    model.optimizer.iterations.assign(done * steps)
    history = json.load(open(state))["history"] if done else []
    for ep in range(done, a.epochs):
        if time.time() - t0 > a.max_seconds:
            print("time budget reached; re-run the same command to continue")
            break
        h = model.fit(Xtr_n, Ytr, batch_size=a.batch, epochs=1, validation_data=(Xval_n, Yval), verbose=0)
        history.append({"epoch": ep + 1, "loss": float(h.history["loss"][0]), "val_loss": float(h.history["val_loss"][0])})
        model.save_weights(ckpt)
        json.dump({"epochs_done": ep + 1, "history": history}, open(state, "w"))
        print(f"epoch {ep + 1}/{a.epochs}  loss {history[-1]['loss']:.3f}  val_loss {history[-1]['val_loss']:.3f}", flush=True)
    else:
        weights = export_numpy(model, a.out)
        report = {"settings": vars(a), "original_style_validation": report_for(Xva, Lva, Hva, weights)}
        if Xvw is not None:
            report["wide_style_validation"] = report_for(Xvw, Lvw, Hvw, weights)
        report["history"] = history
        k = model.predict(Xval_n[:8], verbose=0)
        report["numpy_vs_keras_max_difference"] = max(
            float(np.abs(k[i] - cnn.logits(Xval_n[i].reshape(H, W), weights)).max()) for i in range(8))
        json.dump(report, open(os.path.join(os.path.dirname(a.out), f"training_report{suffix}.json"), "w"), indent=2)
        print(json.dumps({k: v for k, v in report.items() if k not in ("history", "settings")}, indent=2))


if __name__ == "__main__":
    main()
