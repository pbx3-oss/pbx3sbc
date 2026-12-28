#!/usr/bin/env python3
"""Fleet inbound caller ID must keep short service numbers as received."""
from pathlib import Path

CONFIG = (Path(__file__).resolve().parents[1] / "config" / "opensips.cfg.template").read_text()
start = CONFIG.index("route[DIALECT_INBOUND_CLI_NORMALIZE] {")
end = CONFIG.index("\n}", start)
block = CONFIG[start:end + 2]

checks = [
    ('$(var(fraw){s.len}) <= 6' in block, "short digit CLI is preserved"),
    ("+44" in block, "UK national fallback remains for longer 0-prefixed numbers"),
    ('$var(fplus) = "+" + $var(fraw);' in block, "longer digit CLI still gains a plus"),
]
failed = 0
for ok, name in checks:
    print(("ok: " if ok else "FAIL: ") + name)
    if not ok:
        failed += 1
if failed:
    print(block)
raise SystemExit(1 if failed else 0)
