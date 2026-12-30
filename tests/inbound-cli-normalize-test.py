#!/usr/bin/env python3
"""Fleet inbound caller ID follows the receiving tenant country."""
from pathlib import Path

CONFIG = (Path(__file__).resolve().parents[1] / "config" / "opensips.cfg.template").read_text()
cli_start = CONFIG.index("route[DIALECT_INBOUND_CLI_NORMALIZE] {")
cli_end = CONFIG.index("\n}", cli_start)
cli = CONFIG[cli_start:cli_end + 2]
country_start = CONFIG.index("route[DIALECT_INBOUND_TENANT_COUNTRY] {")
country_end = CONFIG.index("\n}", country_start)
country = CONFIG[country_start:country_end + 2]
from_carrier = CONFIG[CONFIG.index("route[FROM_CARRIER] {"):CONFIG.index("route[DIALECT_STRIP_PLUS_RURI]")]

checks = [
    ("route(DIALECT_INBOUND_TENANT_COUNTRY);" in from_carrier, "inbound path looks up the receiving tenant country"),
    (from_carrier.index("route(DIALECT_INBOUND_TENANT_COUNTRY);") <
     from_carrier.index("route(DIALECT_INBOUND_CLI_NORMALIZE);"),
     "tenant country is resolved before caller ID normalize"),
    ("$var(in_did) = $rU;" in from_carrier, "digit DID is saved for tenant lookup"),
    ('$var(in_iso) == "IE"' in country and '$var(in_cc) = "353"' in country,
     "Ireland maps to country code 353"),
    ('$var(in_iso) == "GB"' in country and '$var(in_cc) = "44"' in country,
     "United Kingdom maps to country code 44"),
    ('$var(fplus) = "+353" + $(var(fraw){s.substr,1,0});' in cli,
     "Irish national caller ID uses +353"),
    ('$var(fplus) = "+" + $var(in_cc) + $(var(fraw){s.substr,1,0});' in cli,
     "other national caller IDs use the tenant country code"),
    ('"+44" + $(var(fraw){s.substr,1,0})' not in cli,
     "inbound caller ID no longer hard-codes the UK fallback"),
    ('$(var(fraw){s.len}) <= 6' in cli, "short digit CLI is preserved"),
    ('$var(fplus) = "+1" + $var(fraw);' in cli, "NANP 10-digit caller ID gains +1"),
]
failed = 0
for ok, name in checks:
    print(("ok: " if ok else "FAIL: ") + name)
    if not ok:
        failed += 1
if failed:
    print(cli)
    print(country)
raise SystemExit(1 if failed else 0)
