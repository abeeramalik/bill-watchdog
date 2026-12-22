"""Newer MEPCO layout: fuel charge is called FFCA and arrears print as amount/months."""
import bill_watchdog as bw

TEXT = """ELECTRICITY CONSUMER BILL
Total Electricity Charges 1943  Arrears 6527/1
Subsidies 367
Net Electricity Charges 83.87 % 1576
Taxes 16.13 % 303
Current Bill 1878
Total FFCA 168
Grand Total 8573
"""


def test_ffca_and_arrears():
    f = bw.parse_mepco_text(TEXT)["fields"]
    assert (f["fpa"], f["other"], f["grand"]) == (168, 6527, 8573)
