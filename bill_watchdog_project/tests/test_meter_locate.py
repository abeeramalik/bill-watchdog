"""Locator, blob labelling and the comparison with the billed reading."""
import numpy as np
from PIL import Image

from bill_watchdog.meter.locate import find_digit_strip, label_components
from bill_watchdog.meter.reading import compare_with_billed
from bill_watchdog.meter.synth import make_sample


def test_labelling_separates_blobs_and_joins_touching_ones():
    mask = np.zeros((20, 30), bool)
    mask[2:6, 2:8] = True            # blob 1
    mask[10:15, 10:14] = True        # blob 2
    mask[14:18, 13:20] = True        # touches blob 2 -> same blob
    labels, n = label_components(mask)
    assert n == 2 and labels[3, 3] != labels[12, 11] and labels[12, 11] == labels[16, 15]


def test_the_locator_finds_a_digit_row_on_a_cluttered_picture():
    strip, _, _ = make_sample(21, 0.1)
    row = Image.fromarray((strip * 255).astype(np.uint8)).resize((768, 192), Image.LANCZOS).convert("RGB")
    canvas = Image.new("RGB", (1100, 800), (190, 190, 190))
    canvas.paste(row, (200, 320))
    found = find_digit_strip(canvas, min_digits=3)
    assert found is not None
    _, (x0, y0, x1, y1), _ = found
    assert x0 < 584 < x1 and y0 < 416 < y1          # the middle of the pasted display is inside the located box


def test_the_locator_returns_nothing_on_an_empty_picture():
    assert find_digit_strip(Image.new("RGB", (600, 400), (200, 200, 200))) is None


def test_comparison_with_the_billed_reading():
    assert compare_with_billed("3032423", 30324) == {"display": 30324, "billed": 30324, "difference": 0}
    r = compare_with_billed("16187357", 16175)         # pro-rata bill: meter shows 12 units more than billed
    assert r["difference"] == -12
    assert compare_with_billed("1618", 16175) is None  # fewer digits than the billed reading: cannot compare


def test_black_print_on_white_paper_is_not_mistaken_for_a_display():
    """A bill with no meter photo has black text and graphics on white: no display must be reported."""
    page = Image.new("RGB", (1000, 700), "white")
    px = page.load()
    for k in range(7):                                    # seven solid black 'digits' in a row, like big print
        for x in range(120 + k * 90, 120 + k * 90 + 50):
            for y in range(300, 400):
                px[x, y] = (0, 0, 0)
    assert find_digit_strip(page, min_digits=3) is None
