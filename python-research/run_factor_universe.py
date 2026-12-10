#!/usr/bin/env python3
"""Compare CAPM, FF3, and FF5 across the daily 25-portfolio panel."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python-research"))
from analyze_market_returns import DEFAULT_ARCHIVE as FF3_ARCHIVE, parse_archive, parse_daily_portfolio_archive
from factor_regression import align_portfolio_panel, parse_daily_five_factor_archive
from factor_universe import compare_25_portfolios

PORTFOLIO_ARCHIVE = ROOT / "data" / "25_Portfolios_5x5_Daily_TXT.zip"
FF5_ARCHIVE = ROOT / "data" / "F-F_Research_Data_5_Factors_2x3_daily_TXT.zip"


def read_manifest(archive: Path) -> dict:
    # Existing manifests use source-specific names without the archive's _TXT suffix.
    known = {
        "25_Portfolios_5x5_Daily_TXT.zip": ROOT / "data" / "25_Portfolios_5x5_Daily.manifest.json",
        "F-F_Research_Data_Factors_daily_TXT.zip": ROOT / "data" / "F-F_Research_Data_Factors_daily.manifest.json",
        "F-F_Research_Data_5_Factors_2x3_daily_TXT.zip": ROOT / "data" / "F-F_Research_Data_5_Factors_2x3_daily.manifest.json",
    }
    path = known.get(archive.name)
    return json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else {"archive_file": archive.name}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--factor-set", choices=("ff3", "ff5"), default="ff5")
    parser.add_argument("--training-fraction", type=float, default=0.7)
    parser.add_argument("--covariance", choices=("classical", "hac"), default="classical")
    parser.add_argument("--hac-lags", type=int, help="HAC maximum lag; default uses the Newey-West rule of thumb")
    parser.add_argument("--output", type=Path, default=ROOT / "work" / "factor_universe_ff5.csv")
    args = parser.parse_args()

    if not PORTFOLIO_ARCHIVE.exists():
        raise SystemExit("Missing 25-portfolio archive; run python3 python-research/fetch_french_25_portfolios.py")
    if args.factor_set == "ff3":
        if not FF3_ARCHIVE.exists():
            raise SystemExit("Missing FF3 archive; run python3 python-research/fetch_french_factors.py")
        factors, member = parse_archive(FF3_ARCHIVE)
        max_factors = 3
        factor_archive = FF3_ARCHIVE
    else:
        if not FF5_ARCHIVE.exists():
            raise SystemExit("Missing FF5 archive; run python3 python-research/fetch_french_five_factors.py")
        factors, member = parse_daily_five_factor_archive(FF5_ARCHIVE)
        max_factors = 5
        factor_archive = FF5_ARCHIVE
    portfolio_rows, portfolio_member = parse_daily_portfolio_archive(PORTFOLIO_ARCHIVE)
    days, excess_returns, factor_matrix = align_portfolio_panel(portfolio_rows, factors)
    results = compare_25_portfolios(
        days, excess_returns, factor_matrix, max_factors=max_factors,
        training_fraction=args.training_fraction, covariance=args.covariance,
        hac_lags=args.hac_lags,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    columns = list(results[0].keys())
    for result in results[1:]:
        for key in result:
            if key not in columns:
                columns.append(key)
    with args.output.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    sidecar = args.output.with_suffix(args.output.suffix + ".manifest.json")
    metadata = {
        "study": "CAPM, FF3, and FF5 cross-portfolio comparison",
        "factor_set": args.factor_set,
        "factor_archive_member": member,
        "portfolio_archive_member": portfolio_member,
        "factor_source_manifest": read_manifest(factor_archive),
        "portfolio_source_manifest": read_manifest(PORTFOLIO_ARCHIVE),
        "aligned_dates": {"start": days[0].isoformat(), "end": days[-1].isoformat(), "count": len(days)},
        "portfolio_count": 25,
        "model_rows": len(results),
        "training_fraction": args.training_fraction,
        "covariance": args.covariance,
        "requested_hac_lags": args.hac_lags,
        "effective_hac_lags": results[0]["hac_lags"],
        "out_of_sample": "chronological fixed-coefficient holdout; each model is fitted on the initial prefix only",
        "limitations": [
            "Higher in-sample R-squared does not establish expected returns or investment performance.",
            "The holdout is one time period; results are not adjusted for model selection or multiple comparisons.",
            "HAC errors address heteroskedasticity and autocorrelation in inference, not parameter instability or forecast bias.",
            "All source data come from the Kenneth R. French Data Library.",
        ],
    }
    sidecar.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print("Wrote %s (%d rows)" % (args.output, len(results)))
    print("Wrote %s" % sidecar)


if __name__ == "__main__":
    main()
