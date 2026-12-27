from bill_watchdog.consumer import details_from_words, fill_letter


def test_details_are_read_under_their_labels_and_fill_the_letter():
    words = [(10, 10, 80, 10, "REFERENCE"), (75, 10, 20, 10, "NO"), (10, 25, 120, 10, "0" * 14),
             (10, 60, 40, 10, "NAME"), (10, 75, 40, 10, "Test"), (55, 75, 40, 10, "Person,"),
             (300, 10, 30, 10, "SUB"), (335, 10, 60, 10, "DIVISION"), (300, 25, 60, 10, "Central")]
    found = details_from_words(words, 1000)
    assert found == {"reference": "0" * 14, "name": "Test Person", "sub_division": "Central"}
    letter = fill_letter("[CONSUMER NAME] [REFERENCE NO] [CONSUMER ID]\n[PHONE]", found)
    assert letter == "Test Person " + "0" * 14 + " [CONSUMER ID]"