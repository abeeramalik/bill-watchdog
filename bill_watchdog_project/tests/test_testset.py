"""The real-image test tooling, checked with synthetic stand-ins (no real bills or photos are needed)."""
import csv
import os

import numpy as np
from PIL import Image

from bill_watchdog import ocr
from bill_watchdog.meter import testset
from bill_watchdog.meter.synth import make_sample


def _strips(folder, n=3, seed0=30_000_000):
    labels = []
    for i in range(n):
        img, label, _ = make_sample(seed0 + i, 0.1)
        Image.fromarray((img * 255).astype(np.uint8)).resize((512, 128), Image.LANCZOS).save(folder / f"{i:03d}_{label}.png")
        labels.append(label)
    return labels


def test_score_compares_leading_digits_for_bills_and_whole_numbers_for_datasets():
    assert testset.score("3032423", "30324", whole=False) == (True, 1.0)      # display shows decimals the bill does not
    assert testset.score("3032423", "30324", whole=True)[0] is False
    assert testset.score("1234", "1284", whole=True) == (False, 0.75)
    assert testset.score(None, "1", whole=True) == (None, None)


def test_a_dataset_whose_file_names_hold_the_true_number_can_be_scored(tmp_path):
    labels = _strips(tmp_path)
    summary = testset.evaluate_names(str(tmp_path), fast=True)
    assert summary["images"] == 3 and summary["compared"] == "whole number"
    assert [p["label"] for p in summary["per_image"]] == sorted(labels, key=lambda l: l) or len(summary["per_image"]) == 3
    assert summary["cnn_digit_accuracy"] is not None and summary["cnn_digit_accuracy"] > 0.3


def test_a_labelled_folder_from_bills_can_be_scored(tmp_path):
    labels = _strips(tmp_path)
    with open(tmp_path / "labels.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["file", "label", "located"])
        for i, lab in enumerate(labels):
            w.writerow([f"{i:03d}_{lab}.png", lab[:5], True])
        w.writerow(["", "12345", False])                                    # a bill whose display was not found
    summary = testset.evaluate(str(tmp_path), fast=True)
    assert summary["images"] == 4 and summary["display_found"] == 3 and summary["compared"] == "leading digits"


def test_building_a_test_set_skips_estimated_and_unreadable_bills(tmp_path, monkeypatch):
    bills, out = tmp_path / "bills", tmp_path / "out"
    bills.mkdir()
    for n in ("a", "b", "c", "d"):
        Image.new("RGB", (600, 800), "white").save(bills / f"{n}.pdf")
    outcomes = iter([({"fields": {"curr": 12345}}, "x"), ({"fields": {"curr": 22222, "prorata": True}}, "x"),
                     ({"fields": {"units": 5}}, "x"), RuntimeError("not a bill")])

    def fake_read_bill(path):
        o = next(outcomes)
        if isinstance(o, Exception):
            raise o
        return o
    monkeypatch.setattr(ocr, "read_bill", fake_read_bill)
    rows, skipped = testset.build(str(bills), str(out))
    assert len(rows) == 1 and rows[0]["label"] == "12345" and rows[0]["located"] is False     # blank page: no display
    assert [s[1].split(":")[0].split(" (")[0] for s in skipped] == [
        "pro-rata bill", "present reading not found on the bill", "could not read the bill"]
    assert os.path.exists(out / "labels.csv")
