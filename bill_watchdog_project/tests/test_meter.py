"""Tests for the meter-reading CNN (NumPy inference) and its synthetic data generator."""
import json
import os

import numpy as np

from bill_watchdog.meter import cnn
from bill_watchdog.meter.synth import H, W, make_sample

REPORT = os.path.join(cnn.WEIGHTS_DIR, "training_report.json")


def test_synthetic_sample_has_the_right_shape_and_a_digit_label():
    img, label, hard = make_sample(5, 0.1)
    assert img.shape == (H, W) and img.min() >= 0 and img.max() <= 1
    assert label.isdigit() and 4 <= len(label) <= 9


def test_the_same_seed_gives_the_same_sample():
    a, b = make_sample(42, 0.35), make_sample(42, 0.35)
    assert np.array_equal(a[0], b[0]) and a[1] == b[1]


def test_ctc_decoding_merges_repeats_and_drops_blanks():
    cols = [3, 3, 10, 3, 7, 7]                       # 3,3 -> one 3; blank; 3 again; 7,7 -> one 7
    scores = np.full((len(cols), 11), -5.0)
    for t, c in enumerate(cols):
        scores[t, c] = 5.0
    digits, conf, per_digit = cnn.decode(scores)
    assert digits == "337" and len(per_digit) == 3 and conf > 0.9


def test_the_numpy_cnn_reads_clean_synthetic_displays():
    """Seeds 20,000,000+ were never used for training (0..) or validation (10,000,000..)."""
    right = sum(cnn.read_strip(img)[0] == label
                for img, label, _ in (make_sample(s, 0.1) for s in range(20_000_000, 20_000_060)))
    assert right / 60 >= 0.9


def test_the_training_report_is_consistent_with_the_first_model():
    rep = json.load(open(REPORT))
    assert rep["overall"]["sequence_accuracy"] > 0.9
    assert rep["numpy_vs_keras_max_difference"] < 1e-3      # the NumPy network matches Keras
    assert len(rep["history"]) >= 10                        # the training curve is kept


def test_the_wide_style_is_harder_but_still_labelled_correctly():
    img, label, _ = make_sample(3, 0.35, wide=True)
    assert img.shape == (H, W) and label.isdigit()
    assert np.array_equal(img, make_sample(3, 0.35, wide=True)[0])           # reproducible


def test_fine_tuning_on_the_wide_style_helped_without_hurting_the_original_style():
    rep = json.load(open(os.path.join(cnn.WEIGHTS_DIR, "v1_vs_v2_report.json")))
    v1, v2 = rep["v1"], rep["v2"]
    assert v2["wide_val"]["overall"]["sequence_accuracy"] > v1["wide_val"]["overall"]["sequence_accuracy"] + 0.05
    assert v2["original_val"]["overall"]["sequence_accuracy"] >= v1["original_val"]["overall"]["sequence_accuracy"] - 0.01


def test_the_default_weights_load_and_match_the_first_models_layout():
    w1, w2 = cnn.load_weights(cnn.WEIGHTS_V1), cnn.load_weights(cnn.WEIGHTS)
    assert set(w1) == set(w2) and all(w1[k].shape == w2[k].shape for k in w1)
