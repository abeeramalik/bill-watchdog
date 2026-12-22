"""Sample data used by the demo and the tests. Name, address and IDs are NOT included."""

# Real MEPCO bill, Sep 2026 (name/address/IDs intentionally left out)
REAL_MEPCO_SEP26 = {
    "month": "2026-09", "prev_reading": 10716, "curr_reading": 11103, "mf": 1, "units": 387, "load_kw": 1,
    "fpa_units": 211,     # bill note: FPA is for July's 211 units
    "printed": {"net_charges": 15250, "taxes": 2986, "current_bill": 18235,
                "fpa": 521, "other": 0, "grand_total": 18756},
}


# Three more real MEPCO bills (Oct 2026). Numbers only; names, addresses and IDs are left out.
# These must NEVER produce a "complain" verdict (nothing in them is known to be wrong).
REAL_MEPCO_OCT26_CREDIT = {      # 191 units, pro-rata, subsidy, W.E credit of -1,065
    "month": "2026-10", "prev_reading": 15984, "curr_reading": 16175, "mf": 1, "units": 191,
    "load_kw": 1, "fpa_units": 1039, "prorata": True,
    "printed": {"total_charges": 7619, "subsidies": 1081, "net_charges": 6538, "taxes": 1276,
                "current_bill": 7814, "fpa": 1483, "other": -1065, "grand_total": 8232},
}
REAL_MEPCO_OCT26_219 = {         # 219 units, 1 kW
    "month": "2026-10", "prev_reading": 30105, "curr_reading": 30324, "mf": 1, "units": 219,
    "load_kw": 1, "fpa_units": 268,
    "printed": {"total_charges": 8554, "subsidies": 134, "net_charges": 8420, "taxes": 1645,
                "current_bill": 10065, "fpa": 357, "other": 0, "grand_total": 10422},
}
REAL_MEPCO_OCT26_207 = {         # 207 units, 2 kW
    "month": "2026-10", "prev_reading": 18875, "curr_reading": 19082, "mf": 1, "units": 207,
    "load_kw": 2, "fpa_units": 185,
    "printed": {"total_charges": 8454, "subsidies": 126, "net_charges": 8328, "taxes": 1622,
                "current_bill": 9950, "fpa": 245, "other": 0, "grand_total": 10195},
}
REAL_MEPCO_AUG26 = {             # from a PHOTO of the paper bill (397 units; FPA 177.03 printed)
    "month": "2026-08", "prev_reading": 10319, "curr_reading": 10716, "mf": 1, "units": 397,
    "load_kw": 1, "fpa_units": 197,
    "printed": {"total_charges": 15376, "subsidies": 0, "net_charges": 15376, "taxes": 3010,
                "current_bill": 18386, "fpa": 177, "other": 0, "grand_total": 18563},
}
ALL_REAL_BILLS = [REAL_MEPCO_SEP26, REAL_MEPCO_OCT26_CREDIT, REAL_MEPCO_OCT26_219,
                  REAL_MEPCO_OCT26_207, REAL_MEPCO_AUG26]
