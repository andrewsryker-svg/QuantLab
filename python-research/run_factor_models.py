#!/usr/bin/env python3
"""Fit CAPM and Fama/French daily models to a selected 5x5 portfolio."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python-research"))
from analyze_market_returns import (  # reuse the established archive readers and diagnostic
    DEFAULT_ARCHIVE as FF3_ARCHIVE,
    parse_archive,
    parse_daily_portfolio_archive,
    ljung_box,
)
from factor_regression import (
    align_portfolio_returns,
    chronological_holdout,
    ols,
    parse_daily_five_factor_archive,
    rolling_window_analysis,
)

PORTFOLIO_ARCHIVE = ROOT / "data" / "25_Portfolios_5x5_Daily_TXT.zip"
FF5_ARCHIVE = ROOT / "data" / "F-F_Research_Data_5_Factors_2x3_daily_TXT.zip"
FACTOR_NAMES = ("MKT-RF", "SMB", "HML", "RMW", "CMA")


def serialize_estimate(item) -> dict:
    return dict(asdict(item), p_value_underflowed=(item.p_value == 0.0 and item.t_statistic != 0.0))


def summarize_fit(result, diagnostics: bool) -> dict:
    residuals = list(result.residuals)
    output = {
        "observations": result.observations,
        "residual_degrees_of_freedom": result.residual_degrees_of_freedom,
        "r_squared": result.r_squared,
        "adjusted_r_squared": result.adjusted_r_squared,
        "residual_standard_error": result.residual_standard_error,
        "sum_squared_residuals": result.sum_squared_residuals,
        "covariance_type": result.covariance_type,
        "hac_lags": result.hac_lags,
        "inference_reference": result.inference_reference,
        "coefficients": [serialize_estimate(item) for item in result.estimates],
    }
    if diagnostics:
        lag = min(10, len(residuals) - 1)
        denominator = math.fsum(value * value for value in residuals)
        dw = math.fsum((residuals[i] - residuals[i - 1]) ** 2 for i in range(1, len(residuals))) / denominator if denominator else 0.0
        output["residual_diagnostics"] = {
            "durbin_watson": dw,
            "ljung_box_residuals": ljung_box(residuals, lag),
            "warning": "Asymptotic serial-correlation diagnostics; daily factor-model errors may be non-normal and heteroskedastic.",
        }
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--factor-set", choices=("ff3", "ff5"), default="ff3")
    parser.add_argument("--portfolio", type=int, default=24, choices=range(25),
                        help="zero-based size/book-to-market portfolio index (default 24 = Big/High)")
    parser.add_argument("--training-fraction", type=float, default=0.7)
    parser.add_argument("--covariance", choices=("classical", "hac"), default="classical")
    parser.add_argument("--hac-lags", type=int, help="HAC maximum lag; default uses the Newey-West rule of thumb")
    parser.add_argument("--rolling-window", type=int,
                        help="optional trailing estimation window in trading observations")
    parser.add_argument("--rolling-step", type=int, default=21,
                        help="distance between rolling forecast dates (default 21 trading observations)")
    parser.add_argument("--output", type=Path, help="optional JSON report path")
    args = parser.parse_args()

    if not PORTFOLIO_ARCHIVE.exists():
        raise SystemExit("Missing 25-portfolio archive; run python3 python-research/fetch_french_25_portfolios.py")
    if args.factor_set == "ff3":
        if not FF3_ARCHIVE.exists():
            raise SystemExit("Missing FF3 archive; run python3 python-research/fetch_french_factors.py")
        factors, factor_member = parse_archive(FF3_ARCHIVE)
        max_factors = 3
    else:
        if not FF5_ARCHIVE.exists():
            raise SystemExit("Missing FF5 archive; run python3 python-research/fetch_french_five_factors.py")
        factors, factor_member = parse_daily_five_factor_archive(FF5_ARCHIVE)
        max_factors = 5
    portfolios, portfolio_member = parse_daily_portfolio_archive(PORTFOLIO_ARCHIVE)
    days, excess_returns, all_x = align_portfolio_returns(portfolios, factors)
    x = [row[:max_factors] for row in all_x]
    size_group, value_group = divmod(args.portfolio, 5)
    labels = ("Small", "2", "3", "4", "Big")
    value_labels = ("Low", "2", "3", "4", "High")
    model_specs = (("CAPM", 1), ("FF3", 3)) + ((("FF5", 5),) if max_factors == 5 else ())
    full_sample = {}
    for name, count in model_specs:
        fit = ols(excess_returns, [row[:count] for row in x], predictor_names=FACTOR_NAMES[:count],
                  covariance=args.covariance, hac_lags=args.hac_lags)
        full_sample[name] = summarize_fit(fit, diagnostics=True)

    holdout = chronological_holdout(excess_returns, x, args.training_fraction, max_factors,
                                    args.covariance, args.hac_lags)
    holdout_summary = {}
    for model, item in holdout.items():
        train_fit = item["fit"]
        holdout_summary[model] = {
            "training_observations": item["split_index"],
            "test_observations": len(excess_returns) - item["split_index"],
            "training_end_date": days[item["split_index"] - 1].isoformat(),
            "test_start_date": days[item["split_index"]].isoformat(),
            "training_fit_coefficients": [serialize_estimate(value) for value in train_fit.estimates],
            "covariance_type": train_fit.covariance_type,
            "hac_lags": train_fit.hac_lags,
            "inference_reference": train_fit.inference_reference,
            "test_rmse": item["rmse"],
            "test_r_squared_vs_training_mean": item["out_of_sample_r_squared"],
            "predictions_use_only_prior_training_rows": True,
        }
    rolling = None
    if args.rolling_window is not None:
        rolling = {}
        for model, count in model_specs:
            result = rolling_window_analysis(
                days, excess_returns, [row[:count] for row in x],
                window=args.rolling_window, predictor_names=FACTOR_NAMES[:count],
                step=args.rolling_step, covariance=args.covariance, hac_lags=args.hac_lags,
            )
            result["records"] = [
                dict(record,
                     training_start=record["training_start"].isoformat(),
                     training_end=record["training_end"].isoformat(),
                     window_start=record["window_start"].isoformat(),
                     window_end=record["window_end"].isoformat(),
                     forecast_date=record["forecast_date"].isoformat(),
                     estimates=[serialize_estimate(value) for value in record["estimates"]])
                for record in result["records"]
            ]
            rolling[model] = result
    report = {
        "study": "daily Fama/French factor regressions on one 25 size/book-to-market portfolio",
        "portfolio": {"zero_based_index": args.portfolio,
                      "size": labels[size_group], "book_to_market": value_labels[value_group],
                      "return_type": "value-weighted simple return minus daily RF"},
        "source_members": {"factors": factor_member, "portfolios": portfolio_member},
        "dates": {"start": days[0].isoformat(), "end": days[-1].isoformat(), "aligned_observations": len(days)},
        "models": full_sample,
        "chronological_holdout": {"training_fraction": args.training_fraction, "models": holdout_summary},
        "rolling_window": rolling,
        "assumptions_and_limitations": [
            ("Classical inference assumes homoskedastic independent errors and uses Student-t p-values."
             if args.covariance == "classical" else
             "HAC inference uses Bartlett/Newey-West covariance with asymptotic normal p-values; it does not repair misspecification or structural instability."),
            "Daily financial residuals may be serially dependent, heteroskedastic, heavy-tailed, and non-normal.",
            "Rolling exposure summaries describe estimated historical coefficient paths; they do not forecast future factor exposures.",
            "A single portfolio and data library snapshot do not establish investment profitability or causal pricing claims.",
            "The holdout is chronological; coefficients are fitted on the prefix and held fixed through the test interval.",
        ],
    }
    rendered = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
        print("Wrote %s" % args.output)
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
