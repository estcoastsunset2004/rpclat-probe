import tempfile
import unittest
from pathlib import Path
from unittest import mock

import rpclat
from rpclat_store import connect, recent_runs, save_run


class EndpointFileMixin(unittest.TestCase):
    def write_endpoints(self, text):
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        )
        handle.write(text)
        handle.close()
        self.addCleanup(Path(handle.name).unlink)
        return Path(handle.name)


class LoadEndpointsTest(EndpointFileMixin):
    def test_bare_url_and_named_entry(self):
        path = self.write_endpoints(
            "http://127.0.0.1:8545\nedge https://rpc-eu.node.local\n"
        )
        endpoints = rpclat.load_endpoints(path)
        self.assertEqual(
            [item.name for item in endpoints], ["http://127.0.0.1:8545", "edge"]
        )
        self.assertEqual(endpoints[1].url, "https://rpc-eu.node.local")

    def test_comments_and_blank_lines_are_skipped(self):
        path = self.write_endpoints("# note\n\nlocal http://127.0.0.1:8545\n")
        self.assertEqual(len(rpclat.load_endpoints(path)), 1)

    def test_duplicate_names_are_rejected(self):
        path = self.write_endpoints("a http://x.node\na http://y.node\n")
        with self.assertRaises(ValueError):
            rpclat.load_endpoints(path)

    def test_empty_file_is_rejected(self):
        path = self.write_endpoints("\n# only comments\n")
        with self.assertRaises(ValueError):
            rpclat.load_endpoints(path)


class ParseBlockTest(unittest.TestCase):
    def test_hex_quantity(self):
        self.assertEqual(rpclat.parse_block("0x14a1f3f"), 21634879)

    def test_rejects_decimal_string(self):
        with self.assertRaises(ValueError):
            rpclat.parse_block("21634879")


class ProbeOnceTest(unittest.TestCase):
    endpoint = rpclat.Endpoint("local", "http://127.0.0.1:8545")

    def test_success_reads_block(self):
        payload = {"jsonrpc": "2.0", "id": 1, "result": "0x10"}
        with mock.patch.object(rpclat, "post_json", return_value=payload):
            sample = rpclat.probe_once(self.endpoint, 1.0, 1)
        self.assertTrue(sample.ok)
        self.assertEqual(sample.block, 16)

    def test_transport_error_is_recorded(self):
        with mock.patch.object(rpclat, "post_json", side_effect=OSError("boom")):
            sample = rpclat.probe_once(self.endpoint, 1.0, 1)
        self.assertFalse(sample.ok)
        self.assertIn("boom", sample.error)

    def test_rpc_error_is_recorded(self):
        payload = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32000}}
        with mock.patch.object(rpclat, "post_json", return_value=payload):
            sample = rpclat.probe_once(self.endpoint, 1.0, 1)
        self.assertFalse(sample.ok)
        self.assertIsNone(sample.block)


class SummarizeTest(unittest.TestCase):
    endpoint = rpclat.Endpoint("local", "http://127.0.0.1:8545")

    def test_median_ignores_failed_samples(self):
        samples = [
            rpclat.Sample(ok=True, latency_ms=4.0, block=100),
            rpclat.Sample(ok=True, latency_ms=6.0, block=101),
            rpclat.Sample(ok=False, latency_ms=0.0, error="transport: boom"),
        ]
        row = rpclat.summarize(self.endpoint, samples)
        self.assertEqual(row["successes"], 2)
        self.assertEqual(row["median_ms"], 5.0)
        self.assertEqual(row["block"], 101)
        self.assertEqual(len(row["errors"]), 1)

    def test_all_failed_leaves_metrics_empty(self):
        samples = [rpclat.Sample(ok=False, latency_ms=0.0, error="transport: boom")]
        row = rpclat.summarize(self.endpoint, samples)
        self.assertIsNone(row["median_ms"])
        self.assertIsNone(row["block"])

    def test_lag_is_relative_to_freshest_endpoint(self):
        fresh = {"endpoint": "a", "block": 101, "lag": None}
        stale = {"endpoint": "b", "block": 99, "lag": None}
        dead = {"endpoint": "c", "block": None, "lag": None}
        best = rpclat.apply_lag([fresh, stale, dead])
        self.assertEqual(best, 101)
        self.assertEqual(fresh["lag"], 0)
        self.assertEqual(stale["lag"], 2)
        self.assertIsNone(dead["lag"])


class StoreTest(unittest.TestCase):
    def test_roundtrip(self):
        conn = connect(":memory:")
        self.addCleanup(conn.close)
        save_run(
            conn,
            {
                "endpoint": "local",
                "url": "http://127.0.0.1:8545",
                "samples": 3,
                "successes": 3,
                "median_ms": 4.5,
                "block": 10,
            },
        )
        rows = recent_runs(conn, 5)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["block"], 10)
        self.assertEqual(rows[0]["endpoint"], "local")
