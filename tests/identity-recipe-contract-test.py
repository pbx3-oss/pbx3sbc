#!/usr/bin/env python3
"""Default identity recipe must keep From, PAID, and Diversion distinct."""
from pathlib import Path

CONFIG = (Path(__file__).resolve().parents[1] / "config" / "opensips.cfg.template").read_text()

checks = [
    ("route[IDENTITY_APPLY_POLICY]" in CONFIG, "identity policy route exists"),
    ("$var(id_from_out)" in CONFIG and "$var(id_pai_out)" in CONFIG, "From and PAID chosen separately"),
    ("P-Asserted-Identity: <sip:\" + $var(pai_wire)" in CONFIG, "PAID uses the network identity"),
    ("sip:\" + $var(from_wire)" in CONFIG, "From uses the presentation identity"),
    ("X-PBX3-In-Carrier" in CONFIG, "inbound carrier is marked for hairpin classification"),
    ("pbx3_carrier_identity" in CONFIG, "carrier identity policy is loaded from the SBC table"),
    ("Gamma: PAID + From aligned" not in CONFIG, "dialect render no longer collapses From onto PAID"),
    ('$var(id_iso) == "FR"' in CONFIG and '$(var(cout){s.substr,0,3}) == "+33"' in CONFIG,
     "national identity format follows the carrier country"),
]
failed = 0
for ok, name in checks:
    print(("ok: " if ok else "FAIL: ") + name)
    if not ok:
        failed += 1
raise SystemExit(1 if failed else 0)
