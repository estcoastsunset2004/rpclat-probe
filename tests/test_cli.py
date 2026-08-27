import tempfile
import unittest
from pathlib import Path
from unittest import mock

import rpclat


class MainExitCodeTest(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.dir = Path(holder.name)
        self.endpoints = self.dir / "endpoints.txt"
        self.endpoints.write_text("local http://127.0.0.1:8545\n", encoding="utf-8")
        self.db = self.dir / "runs.sqlite3"

    def run_main(self, sample):
        with mock.patch.object(rpclat, "probe_endpoint", return_value=[sample]):
            return rpclat.main([str(self.endpoints), "--db", str(self.db)])

    def test_all_endpoints_answering_exits_zero(self):
        sample = rpclat.Sample(ok=True, latency_ms=4.0, block=10)
        self.assertEqual(self.run_main(sample), 0)

    def test_unreachable_endpoint_exits_one(self):
        sample = rpclat.Sample(ok=False, latency_ms=0.0, error="transport: boom")
        self.assertEqual(self.run_main(sample), 1)

    def test_missing_endpoint_file_exits_two(self):
        missing = self.dir / "absent.txt"
        code = rpclat.main([str(missing), "--db", str(self.db)])
        self.assertEqual(code, 2)

    def test_history_prints_stored_rows(self):
        sample = rpclat.Sample(ok=True, latency_ms=4.0, block=10)
        self.run_main(sample)
        with mock.patch("builtins.print") as printer:
            code = rpclat.main(["--history", "5", "--db", str(self.db)])
        self.assertEqual(code, 0)
        self.assertTrue(printer.called)
