"""Unit tests for the dependency-free French daily factor reader."""
from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyze_market_returns import analyze, parse_archive


class MarketReturnReaderTests(unittest.TestCase):
    def make_archive(self, text: str) -> Path:
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        archive_path = Path(temporary_directory.name) / "factors.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("factors.txt", text)
        return archive_path

    def test_header_units_and_daily_rows(self) -> None:
        path = self.make_archive(
            "metadata\n Mkt-RF SMB HML RF\n"
            "20240102 1.00 -0.20 0.30 0.01\n"
            "20240103 -1.00 0.20 -0.30 0.01\n"
            "20240104 0.50 0.10 -0.10 0.01\n\n"
            " Monthly Returns\n202401 0.5 0.0 0.0 0.1\n"
        )
        observations, member = parse_archive(path)
        self.assertEqual(member, "factors.txt")
        self.assertEqual(len(observations), 3)
        self.assertAlmostEqual(observations[0].market_excess, 0.01)
        self.assertAlmostEqual(observations[1].market_excess, -0.01)
        self.assertAlmostEqual(observations[0].smb, -0.002)
        self.assertAlmostEqual(observations[0].hml, 0.003)
        report = analyze(observations)
        self.assertEqual(report["observations"], 3)
        self.assertAlmostEqual(
            report["market_excess_return"]["volatility_daily_percent"],
            1.04083299973,
            places=8,
        )
        self.assertIn("factor_correlations", report)
        self.assertEqual(report["rolling_market_volatility"]["window_trading_days"], 3)
        self.assertEqual(report["decade_summaries"]["2020"]["observations"], 3)
        self.assertEqual(report["decade_summaries"]["2020"]["start_date"], "2024-01-02")
        self.assertEqual(report["decade_summaries"]["2020"]["end_date"], "2024-01-04")

    def test_rejects_missing_value_sentinel(self) -> None:
        path = self.make_archive(
            "Mkt-RF SMB HML RF\n20240102 -99.99 0 0 0\n20240103 1 0 0 0\n"
        )
        with self.assertRaisesRegex(ValueError, "Missing-value sentinel"):
            parse_archive(path)

    def test_rejects_nonincreasing_dates(self) -> None:
        path = self.make_archive(
            "Mkt-RF SMB HML RF\n20240103 1 0 0 0\n20240102 1 0 0 0\n"
        )
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            parse_archive(path)

    def test_rejects_wrong_schema(self) -> None:
        path = self.make_archive("Mkt-RF SMB HML\n20240102 1 0 0\n")
        with self.assertRaisesRegex(ValueError, "Could not find expected columns"):
            parse_archive(path)


if __name__ == "__main__":
    unittest.main()
