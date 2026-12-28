#!/usr/bin/env python3
"""Check fleet emergency/service routing queries against simulated carriers.

Default: SQLite with compatible functions. Set PBX3_TEST_MARIADB_SOCKET to run
the original queries on a disposable MariaDB/MySQL server (creates a test DB).
This does not run OpenSIPS itself.
"""
import os
import re
import sqlite3
import subprocess
import unittest
from pathlib import Path

CONFIG = (Path(__file__).resolve().parents[1] / "config" / "opensips.cfg.template").read_text()


def block(name):
    start = CONFIG.index(name + " {")
    end = CONFIG.index("\n}", start)
    return CONFIG[start:end + 2]


ROUTE = block("route[FLEET_SHORT_CALL]")


def query(kind, values):
    lines = [line.strip() for line in ROUTE.splitlines() if line.strip().startswith("$var(query) =")]
    markers = {
        "parse": "SELECT SUBSTRING_INDEX",
        "tenant": "SELECT COUNT(DISTINCT d.id)",
        "gateway": "SELECT COALESCE(GROUP_CONCAT",
    }
    line = next(line for line in lines if '"' + markers[kind] in line)
    expression = line[len("$var(query) ="):].rstrip(";")
    out = []
    for token in re.split(r'\s+\+\s+(?="|\$)', expression):
        token = token.strip()
        if token.startswith('"') and token.endswith('"'):
            out.append(token[1:-1])
        else:
            m = re.match(r"\$\(?var\((\w+)\)", token)
            if m:
                value = values[m.group(1)]
            elif token == "$si":
                value = values["si"]
            else:
                raise AssertionError("Unknown expression: " + token)
            out.append(value.replace("'", "''"))
    sql = "".join(out)
    if kind == "gateway":
        condition = "emergency=no" if values["edge_kind"] == "emergency" else "emergency=only"
        suffix = next(
            re.search(r'\+ "(.+)";$', line.strip()).group(1)
            for line in ROUTE.splitlines()
            if line.strip().startswith("$var(query) = $var(query)") and condition in line
        )
        sql += suffix
    return sql


def substring_index(value, delimiter, count):
    if value is None:
        return None
    parts = value.split(delimiter)
    if count == 0:
        return ""
    if count > 0:
        return delimiter.join(parts[:count])
    return delimiter.join(parts[count:])


class FleetShortCallTest(unittest.TestCase):
    def setUp(self):
        self.socket = os.environ.get("PBX3_TEST_MARIADB_SOCKET")
        schema = [
            "CREATE TABLE domain (id INTEGER PRIMARY KEY, domain VARCHAR(64), setid INT, attrs VARCHAR(255))",
            "CREATE TABLE dispatcher (id INTEGER PRIMARY KEY, setid INT, destination VARCHAR(192), attrs VARCHAR(128))",
            "CREATE TABLE dr_gateways (id INTEGER PRIMARY KEY, gwid VARCHAR(64), state INT, attrs VARCHAR(255))",
            """INSERT INTO domain VALUES
               (1,'france01.example.com',1,'fleet=domain; tenant=france01; label=France Office; country=FR'),
               (2,'britain1.example.com',2,'fleet=domain;tenant=britain1;country=GB'),
               (3,'legacy01.example.com',1,'fleet=domain;tenant=legacy01')""",
            """INSERT INTO dispatcher VALUES
               (1,1,'sip:192.0.2.1:5060',NULL),
               (2,1,'sip:192.0.2.11:5060','source_ip=198.51.100.1'),
               (3,2,'sip:192.0.2.2:5060',NULL)""",
            """INSERT INTO dr_gateways VALUES
               (1,'fr-general',0,'role=outbound;country=FR'),
               (2,'fr-emergency',0,'role=outbound;country=FR;emergency=yes'),
               (3,'fr-only',0,'role=outbound;country=FR;emergency=only'),
               (4,'fr-service',0,'role=outbound;country=FR;emergency=no'),
               (5,'fr-disabled',1,'role=outbound;country=FR'),
               (6,'gb-general',0,'role=outbound;country=GB'),
               (7,'fr-node',0,'fleet=node;role=asterisk;country=FR'),
               (8,'fr-inbound',0,'role=inbound;country=FR'),
               (9,'untagged',0,'role=outbound')""",
        ]
        if self.socket:
            self.db_name = "pbx3_short_call_test_" + str(os.getpid())
            self.mysql("DROP DATABASE IF EXISTS " + self.db_name + "; CREATE DATABASE " + self.db_name, use=False)
            for statement in schema:
                self.mysql(statement)
        else:
            self.db = sqlite3.connect(":memory:")
            self.db.create_function("CONCAT", -1, lambda *a: None if None in a else "".join(str(x) for x in a))
            self.db.create_function("LOCATE", 2, lambda needle, hay: hay.find(needle) + 1)
            self.db.create_function("SUBSTRING_INDEX", 3, substring_index)
            for statement in schema:
                self.db.execute(statement)

    def tearDown(self):
        if self.socket:
            self.mysql("DROP DATABASE IF EXISTS " + self.db_name, use=False)
        else:
            self.db.close()

    def mysql(self, sql, use=True):
        cmd = ["mariadb", "--no-defaults", "-S", self.socket, "-u", os.environ.get("PBX3_TEST_MARIADB_USER", "root"), "-N", "-B"]
        if use:
            cmd.append(self.db_name)
        result = subprocess.run(cmd, input=sql, text=True, capture_output=True, check=True)
        return [tuple(line.split("\t")) for line in result.stdout.splitlines()]

    def run_query(self, kind, **overrides):
        values = {
            "edge_marker": "kind=emergency;tenant=france01;country=FR;number=15",
            "edge_tenant": "france01",
            "edge_origin": "FR",
            "edge_kind": "emergency",
            "si": "192.0.2.1",
        }
        values.update(overrides)
        sql = query(kind, values)
        if self.socket:
            return self.mysql(sql)[0]
        if kind == "gateway":
            # SQLite supports ordered aggregates with different syntax.
            prefix = "SELECT COALESCE(GROUP_CONCAT(gwid ORDER BY CASE WHEN "
            start = sql.index(prefix) + len("SELECT COALESCE(GROUP_CONCAT(")
            end = sql.index(" SEPARATOR ',')", start)
            order = sql[start:end].split(" ORDER BY ", 1)[1]
            sql = sql[:len("SELECT COALESCE(")] + "GROUP_CONCAT(gwid, ',' ORDER BY " + order + ")" + sql[end + len(" SEPARATOR ',')"):]
        return tuple(str(v) for v in self.db.execute(sql).fetchone())

    def test_marker_parsing(self):
        self.assertEqual(("emergency", "france01", "FR", "15"), self.run_query("parse"))
        self.assertEqual(
            ("service", "france01", "FR", "*31#"),
            self.run_query("parse", edge_marker="kind=service;tenant=france01;country=FR;number=*31#"),
        )

    def test_tenant_origin_requires_its_home_node(self):
        self.assertEqual(("1", "FR"), self.run_query("tenant"))
        self.assertEqual(("1", "FR"), self.run_query("tenant", si="198.51.100.1"))
        self.assertEqual(("0", ""), self.run_query("tenant", si="192.0.2.2"))
        self.assertEqual(("0", ""), self.run_query("tenant", edge_tenant="france"))
        self.assertEqual(("1", ""), self.run_query("tenant", edge_tenant="legacy01"))
        self.assertEqual(("1", "GB"), self.run_query("tenant", edge_tenant="britain1", si="192.0.2.2"))

    def test_carriers_are_selected_by_originating_country(self):
        self.assertEqual(("fr-emergency,fr-general,fr-only",), self.run_query("gateway"))
        self.assertEqual(
            ("fr-emergency,fr-general,fr-service",),
            self.run_query("gateway", edge_kind="service"),
        )
        self.assertEqual(("gb-general",), self.run_query("gateway", edge_origin="GB"))
        self.assertEqual(("",), self.run_query("gateway", edge_origin="DE"))

    def test_trusted_marker_is_handled_before_ordinary_routing(self):
        start = CONFIG.index("# ---- Peering: outbound PSTN from Asterisk")
        entry = CONFIG[start:CONFIG.index("# ---- Peering: inbound from carrier", start)]
        self.assertLess(entry.index("route(FLEET_SHORT_CALL)"), entry.index("$(rU{s.len}) > 7"))
        self.assertRegex(
            entry,
            r'if \(\$var\(is_from_asterisk\) == 1\) \{\s*route\(FLEET_SHORT_CALL\);\s*exit;\s*\}\s*'
            r'# Only trusted home nodes may mark emergency or service calls\.\s*remove_hf\("X-PBX3-Call"\)',
        )
        self.assertIn("$var(edge_duplicate) != NULL", ROUTE)
        self.assertIn('$var(edge_duplicate) != ""', ROUTE)
        self.assertIn('$var(edge_duplicate) != "<null>"', ROUTE)
        pattern = re.search(r'\$var\(edge_marker\) !~ "(.+)"\)', ROUTE).group(1)
        self.assertRegex("kind=emergency;tenant=france01;country=FR;number=15", pattern)
        self.assertRegex("kind=service;tenant=france01;country=FR;number=*31#", pattern)
        for bad in [
            "emergency;france01;FR;15",
            "kind=emergency;tenant=x' OR 1=1;country=FR;number=15",
            "kind=other;tenant=france01;country=FR;number=15",
        ]:
            self.assertIsNone(re.search(pattern, bad))

    def test_original_digits_are_restored_for_initial_and_failover_carriers(self):
        for name in ["route[DIALECT_OUTBOUND_RENDER]", "failure_route[DR_FAILOVER]"]:
            self.assertIn("$rU = $avp(tu:edge_short_number);", block(name))


if __name__ == "__main__":
    unittest.main(verbosity=2)
