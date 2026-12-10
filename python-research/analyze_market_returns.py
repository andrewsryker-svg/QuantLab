#!/usr/bin/env python3
"""Analyze daily market excess returns from the French 3-factor archive.

Uses the Python standard library only. Returns are treated as decimal simple
returns after converting the source's percent units. This is a descriptive
historical study, not a forecasting or trading strategy.
"""
from __future__ import annotations

import argparse
from bisect import insort
import csv
import json
import math
import random
import statistics
from statistics import NormalDist
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ARCHIVE = ROOT / "data" / "F-F_Research_Data_Factors_daily_TXT.zip"
DEFAULT_MANIFEST = ROOT / "data" / "F-F_Research_Data_Factors_daily.manifest.json"
EXPECTED_COLUMNS = ("Mkt-RF", "SMB", "HML", "RF")


@dataclass(frozen=True)
class Observation:
    day: date
    market_excess: float
    smb: float
    hml: float
    risk_free: float


def parse_archive(path: Path) -> Tuple[List[Observation], str]:
    """Parse and strictly validate the daily table from the source ZIP."""
    with zipfile.ZipFile(path) as archive:
        members = [name for name in archive.namelist() if name.endswith(".txt")]
        if len(members) != 1:
            raise ValueError(f"Expected one text file in archive; found {len(members)}")
        text = archive.read(members[0]).decode("utf-8-sig")

    lines = text.splitlines()
    header_index = next(
        (i for i, line in enumerate(lines)
         if all(column in line.split() for column in EXPECTED_COLUMNS)),
        None,
    )
    if header_index is None:
        raise ValueError(f"Could not find expected columns {EXPECTED_COLUMNS}")
    header = lines[header_index].split()
    if tuple(header) != EXPECTED_COLUMNS:
        raise ValueError(f"Unexpected schema: {header!r}")

    observations: List[Observation] = []
    previous_day = None
    for line_number, line in enumerate(lines[header_index + 1:], header_index + 2):
        fields = line.split()
        if not fields:
            if observations:
                break  # Ignore the later monthly table in this combined source file.
            continue
        if len(fields) != len(EXPECTED_COLUMNS) + 1 or not fields[0].isdigit():
            if observations:
                break
            raise ValueError(f"Malformed daily row at line {line_number}: {line!r}")
        try:
            day = date(int(fields[0][:4]), int(fields[0][4:6]), int(fields[0][6:8]))
            values = [float(value) for value in fields[1:]]
        except (ValueError, IndexError) as error:
            raise ValueError(f"Invalid daily row at line {line_number}: {line!r}") from error
        if not all(math.isfinite(value) for value in values):
            raise ValueError(f"Non-finite data at line {line_number}")
        if any(value <= -99.0 for value in values):
            raise ValueError(f"Missing-value sentinel at line {line_number}")
        if previous_day is not None and day <= previous_day:
            raise ValueError(f"Dates are not strictly increasing at line {line_number}")
        observations.append(
            Observation(
                day,
                values[0] / 100.0,
                values[1] / 100.0,
                values[2] / 100.0,
                values[3] / 100.0,
            )
        )
        previous_day = day

    if len(observations) < 2:
        raise ValueError("Dataset must contain at least two daily observations")
    return observations, members[0]


def parse_daily_portfolio_archive(path: Path) -> Tuple[List[Tuple[date, List[float]]], str]:
    """Parse and validate the 25 value-weighted daily portfolio returns."""
    with zipfile.ZipFile(path) as archive:
        members = [name for name in archive.namelist() if name.endswith(".txt")]
        if len(members) != 1:
            raise ValueError(f"Expected one text file in archive; found {len(members)}")
        lines = archive.read(members[0]).decode("utf-8-sig").splitlines()
    observations = []
    previous_day = None
    for line in lines:
        fields = line.split()
        if len(fields) != 26 or not (len(fields[0]) == 8 and fields[0].isdigit()):
            if observations:
                break
            continue
        try:
            day = date(int(fields[0][:4]), int(fields[0][4:6]), int(fields[0][6:8]))
            values = [float(x) for x in fields[1:]]
        except ValueError as error:
            raise ValueError(f"Invalid portfolio row: {line!r}") from error
        if not all(math.isfinite(x) for x in values):
            raise ValueError(f"Non-finite portfolio value on {day}")
        if any(x <= -99.0 for x in values):
            continue  # Keep a complete balanced panel for the equal-weight composite.
        if previous_day and day <= previous_day:
            raise ValueError(f"Portfolio dates not strictly increasing on {day}")
        observations.append((day, [x / 100.0 for x in values]))
        previous_day = day
    if len(observations) < 12:
        raise ValueError("Portfolio archive has too few daily observations")
    return observations, members[0]


def quantile(sorted_values: List[float], probability: float) -> float:
    """Linear interpolation between adjacent order statistics."""
    position = probability * (len(sorted_values) - 1)
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = position - lower
    return sorted_values[lower] * (1.0 - weight) + sorted_values[upper] * weight


def sample_skewness(values: List[float]) -> float:
    mean = statistics.mean(values)
    m2 = math.fsum((x - mean) ** 2 for x in values) / len(values)
    m3 = math.fsum((x - mean) ** 3 for x in values) / len(values)
    return m3 / (m2 ** 1.5) if m2 > 0 else float("nan")


def excess_kurtosis(values: List[float]) -> float:
    mean = statistics.mean(values)
    m2 = math.fsum((x - mean) ** 2 for x in values) / len(values)
    m4 = math.fsum((x - mean) ** 4 for x in values) / len(values)
    return m4 / (m2 * m2) - 3.0 if m2 > 0 else float("nan")


def autocorrelation(values: List[float], lag: int) -> float:
    if lag <= 0 or lag >= len(values):
        raise ValueError("lag must be between 1 and len(values)-1")
    mean = statistics.mean(values)
    denominator = math.fsum((x - mean) ** 2 for x in values)
    numerator = math.fsum(
        (values[i] - mean) * (values[i - lag] - mean)
        for i in range(lag, len(values))
    )
    return numerator / denominator if denominator else float("nan")


def chi_square_survival(value: float, degrees_of_freedom: int) -> float:
    """Chi-square survival function for positive integer df (regularized gamma Q)."""
    if value < 0.0 or degrees_of_freedom < 1:
        raise ValueError("chi-square value must be nonnegative and df positive")
    if value == 0.0:
        return 1.0
    a = degrees_of_freedom / 2.0
    x = value / 2.0
    log_factor = -x + a * math.log(x) - math.lgamma(a)
    epsilon = 1e-14
    tiny = 1e-300
    if x < a + 1.0:
        term = 1.0 / a
        total = term
        ap = a
        for _ in range(10000):
            ap += 1.0
            term *= x / ap
            total += term
            if abs(term) <= abs(total) * epsilon:
                break
        p = total * math.exp(log_factor)
        return min(1.0, max(0.0, 1.0 - p))

    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / max(b, tiny)
    h = d
    for i in range(1, 10000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < epsilon:
            break
    return min(1.0, max(0.0, math.exp(log_factor) * h))


def ljung_box(values: List[float], max_lag: int) -> dict:
    """Ljung-Box portmanteau diagnostic with chi-square reference tail area."""
    if max_lag < 1 or max_lag >= len(values):
        raise ValueError("max_lag must be between 1 and sample length - 1")
    n = len(values)
    q_stat = n * (n + 2.0) * math.fsum(
        autocorrelation(values, lag) ** 2 / (n - lag)
        for lag in range(1, max_lag + 1)
    )
    p_value = chi_square_survival(q_stat, max_lag)
    return {
        "max_lag": max_lag,
        "statistic": q_stat,
        "degrees_of_freedom": max_lag,
        "p_value_chi_square_approx": p_value if p_value > 0.0 else None,
        "p_value_underflowed_to_zero": p_value == 0.0,
        "null_hypothesis": "autocorrelations through max_lag are jointly zero",
        "caveat": "Asymptotic reference; squared-return diagnostics are affected by heavy tails.",
    }


def correlation(left: List[float], right: List[float]) -> float:
    if len(left) != len(right) or len(left) < 2:
        raise ValueError("correlation requires equal-length series of at least two values")
    left_mean = statistics.mean(left)
    right_mean = statistics.mean(right)
    left_centered = [x - left_mean for x in left]
    right_centered = [x - right_mean for x in right]
    numerator = math.fsum(x * y for x, y in zip(left_centered, right_centered))
    denominator = math.sqrt(
        math.fsum(x * x for x in left_centered)
        * math.fsum(y * y for y in right_centered)
    )
    return numerator / denominator if denominator else float("nan")


def rolling_sample_volatility(values: List[float], window: int) -> List[float]:
    if window < 2 or window > len(values):
        raise ValueError("window must be between 2 and the number of observations")
    return [
        statistics.stdev(values[start:start + window])
        for start in range(len(values) - window + 1)
    ]


def summarize_factor(values: List[float]) -> dict:
    ordered = sorted(values)
    daily_mean = statistics.mean(values)
    daily_volatility = statistics.stdev(values)
    return {
        "mean_daily_percent": daily_mean * 100.0,
        "mean_annualized_percent_simple": daily_mean * 252.0 * 100.0,
        "volatility_daily_percent": daily_volatility * 100.0,
        "volatility_annualized_percent": daily_volatility * math.sqrt(252.0) * 100.0,
        "skewness_moment": sample_skewness(values),
        "excess_kurtosis_moment": excess_kurtosis(values),
        "quantiles_daily_percent": {
            f"{int(p * 100)}%": quantile(ordered, p) * 100.0
            for p in (0.01, 0.05, 0.5, 0.95, 0.99)
        },
    }


def historical_var_expected_shortfall(
    returns: List[float], confidence_level: float = 0.95
) -> dict:
    """Historical loss VaR and ES, reported as positive loss percentages.

    VaR is the interpolated lower-tail return quantile converted to a loss.
    ES is the average loss among observations at or below that quantile.
    """
    if not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be strictly between 0 and 1")
    if len(returns) < 2:
        raise ValueError("at least two returns are required")
    tail_probability = 1.0 - confidence_level
    ordered = sorted(returns)
    return_cutoff = quantile(ordered, tail_probability)
    tail_returns = [value for value in returns if value <= return_cutoff]
    return {
        "confidence_level_percent": confidence_level * 100.0,
        "var_loss_percent": -return_cutoff * 100.0,
        "expected_shortfall_loss_percent":
            -statistics.mean(tail_returns) * 100.0,
        "tail_probability": tail_probability,
        "tail_observations": len(tail_returns),
        "quantile_method": "linear interpolation; ES averages observations at or below cutoff",
    }


def rolling_historical_risk(
    returns: List[float], *, window: int, confidence_level: float
) -> List[dict]:
    if window < 2 or window > len(returns):
        raise ValueError("window must be between 2 and sample length")
    return [
        historical_var_expected_shortfall(
            returns[start:start + window], confidence_level
        )
        for start in range(len(returns) - window + 1)
    ]


def rolling_var_backtest(
    returns: List[float], *, window: int, confidence_level: float
) -> dict:
    """One-step-ahead historical VaR evaluation using prior-only windows."""
    if window < 2 or window >= len(returns):
        raise ValueError("window must be between 2 and sample length - 1")
    if not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be strictly between 0 and 1")
    tail_probability = 1.0 - confidence_level
    exceptions = []
    forecasts = []
    for index in range(window, len(returns)):
        estimate = historical_var_expected_shortfall(
            returns[index - window:index], confidence_level
        )
        cutoff_return = -estimate["var_loss_percent"] / 100.0
        exception = returns[index] < cutoff_return
        forecasts.append({
            "index": index,
            "var_loss_percent": estimate["var_loss_percent"],
            "realized_return_percent": returns[index] * 100.0,
            "exception": exception,
        })
        exceptions.append(exception)

    exception_count = sum(exceptions)
    expected_count = len(exceptions) * tail_probability
    exception_rate = exception_count / len(exceptions)
    longest_run = 0
    current_run = 0
    for exception in exceptions:
        current_run = current_run + 1 if exception else 0
        longest_run = max(longest_run, current_run)
    total = len(exceptions)
    lr_null = bernoulli_log_likelihood(exception_count, total, tail_probability)
    lr_alt = bernoulli_log_likelihood(exception_count, total, exception_rate)
    kupiec_lr = max(0.0, 2.0 * (lr_alt - lr_null))
    kupiec_p_value = chi_square_survival(kupiec_lr, 1)
    if len(exceptions) >= 2:
        independence = christoffersen_independence(exceptions)
        conditional_lr = kupiec_lr + independence["likelihood_ratio_statistic"]
        conditional_coverage = {
            "likelihood_ratio_statistic": conditional_lr,
            "degrees_of_freedom": 2,
            "p_value_chi_square_approx": chi_square_survival(conditional_lr, 2),
            "null_hypothesis": "exception rate is nominal and exceptions are independent",
            "caveat": "Asymptotic diagnostic; rolling forecast and heavy-tail assumptions may invalidate calibration.",
        }
    else:
        independence = {"unavailable_reason": "at least two exception indicators are required"}
        conditional_coverage = {"unavailable_reason": "at least two exception indicators are required"}
    return {
        "window_trading_days": window,
        "confidence_level_percent": confidence_level * 100.0,
        "evaluation_observations": len(exceptions),
        "exception_count": exception_count,
        "expected_exception_count_under_nominal_rate": expected_count,
        "exception_rate_percent": exception_rate * 100.0,
        "nominal_exception_rate_percent": tail_probability * 100.0,
        "longest_consecutive_exception_run": longest_run,
        "kupiec_unconditional_coverage": {
            "likelihood_ratio_statistic": kupiec_lr,
            "degrees_of_freedom": 1,
            "p_value_chi_square_approx": kupiec_p_value,
            "null_hypothesis": "exception probability equals nominal tail probability",
            "caveat": "Standard test assumes independent exceptions; overlapping rolling estimates violate that assumption.",
        },
        "christoffersen_independence": independence,
        "christoffersen_conditional_coverage": conditional_coverage,
        "exceptions": [
            {"index": forecast["index"], "realized_return_percent": forecast["realized_return_percent"],
             "var_loss_percent": forecast["var_loss_percent"]}
            for forecast in forecasts if forecast["exception"]
        ],
        "method": "Each day is tested against the prior window only; strict return < lower-tail cutoff.",
        "caveat": (
            "Historical rolling-window evaluation is not independent out-of-sample validation; "
            "windows overlap, and model selection or source revisions can bias interpretation."
        ),
    }


def bernoulli_log_likelihood(successes: int, total: int, probability: float) -> float:
    """Log likelihood, with zero-count terms handled at probability boundaries."""
    failures = total - successes
    result = 0.0
    if successes:
        if probability <= 0.0:
            return float("-inf")
        result += successes * math.log(probability)
    if failures:
        if probability >= 1.0:
            return float("-inf")
        result += failures * math.log1p(-probability)
    return result


def christoffersen_independence(flags: List[bool]) -> dict:
    """First-order Markov likelihood-ratio test for independent exceptions."""
    if len(flags) < 2:
        raise ValueError("at least two exception indicators are required")
    n00 = n01 = n10 = n11 = 0
    for previous, current in zip(flags, flags[1:]):
        if previous:
            n11 += int(current)
            n10 += int(not current)
        else:
            n01 += int(current)
            n00 += int(not current)
    total = n00 + n01 + n10 + n11
    transition_exceptions = n01 + n11
    unconditional = transition_exceptions / total
    p01 = n01 / (n00 + n01) if n00 + n01 else unconditional
    p11 = n11 / (n10 + n11) if n10 + n11 else unconditional
    ll_markov = bernoulli_log_likelihood(n01, n00 + n01, p01)
    ll_markov += bernoulli_log_likelihood(n11, n10 + n11, p11)
    ll_iid = bernoulli_log_likelihood(transition_exceptions, total, unconditional)
    statistic = max(0.0, 2.0 * (ll_markov - ll_iid))
    return {
        "transition_counts": {"n00": n00, "n01": n01, "n10": n10, "n11": n11},
        "likelihood_ratio_statistic": statistic,
        "degrees_of_freedom": 1,
        "p_value_chi_square_approx": chi_square_survival(statistic, 1),
        "null_hypothesis": "exception probability does not depend on the previous day's exception",
        "caveat": "Asymptotic first-order Markov diagnostic; sparse exception transitions can make calibration poor.",
    }


def christoffersen_conditional_coverage(flags: List[bool], confidence_level: float) -> dict:
    """Combine unconditional coverage and first-order exception independence LR tests."""
    if len(flags) < 2:
        raise ValueError("at least two exception indicators are required")
    alpha = 1.0 - confidence_level
    unconditional = sum(flags) / len(flags)
    lr_uc = 2.0 * (
        bernoulli_log_likelihood(sum(flags), len(flags), unconditional)
        - bernoulli_log_likelihood(sum(flags), len(flags), alpha)
    )
    independence = christoffersen_independence(flags)
    statistic = max(0.0, lr_uc) + independence["likelihood_ratio_statistic"]
    return {
        "likelihood_ratio_statistic": statistic,
        "degrees_of_freedom": 2,
        "p_value_chi_square_approx": chi_square_survival(statistic, 2),
        "unconditional_coverage_lr_statistic": max(0.0, lr_uc),
        "independence_lr_statistic": independence["likelihood_ratio_statistic"],
        "null_hypothesis": "exception rate is nominal and exceptions are independent",
        "caveat": "Asymptotic diagnostic; rolling forecast and heavy-tail assumptions may invalidate calibration.",
    }


def chronological_var_holdout(
    returns: List[float], *, training_fraction: float, confidence_level: float,
    ewma_decay: float = 0.94, _include_exception_flags: bool = False,
) -> dict:
    """Compare fixed, expanding, and EWMA-Gaussian VaR on a chronological holdout."""
    if not 0.5 <= training_fraction < 1.0:
        raise ValueError("training_fraction must be in [0.5, 1)")
    if not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be strictly between 0 and 1")
    if not 0.0 < ewma_decay < 1.0:
        raise ValueError("ewma_decay must be strictly between 0 and 1")
    if len(returns) < 3 or not all(math.isfinite(value) for value in returns):
        raise ValueError("returns must contain at least three finite values")
    split = int(len(returns) * training_fraction)
    if split < 2 or split >= len(returns):
        raise ValueError("chronological split must leave training and holdout data")
    training = returns[:split]
    holdout = returns[split:]
    tail_probability = 1.0 - confidence_level
    if not 0.0 < tail_probability < 1.0:
        raise ValueError("confidence_level is too close to a numerical boundary")
    fixed_sorted = sorted(training)
    fixed_cutoff = quantile(fixed_sorted, tail_probability)
    expanding_sorted = list(fixed_sorted)
    ewma_variance = math.fsum(value * value for value in training) / len(training)
    gaussian_tail_z = NormalDist().inv_cdf(tail_probability)
    expanding_exceptions = []
    fixed_exceptions = []
    ewma_exceptions = []
    ewma_first_var_loss = -gaussian_tail_z * math.sqrt(ewma_variance) * 100.0
    for realized in holdout:
        # Forecast first. Only after the forecast is scored do we admit today's
        # return into the expanding sample and EWMA variance state.
        expanding_cutoff = quantile(expanding_sorted, tail_probability)
        expanding_exceptions.append(realized < expanding_cutoff)
        fixed_exceptions.append(realized < fixed_cutoff)
        ewma_cutoff = gaussian_tail_z * math.sqrt(ewma_variance)
        ewma_exceptions.append(realized < ewma_cutoff)
        insort(expanding_sorted, realized)
        ewma_variance = (
            ewma_decay * ewma_variance
            + (1.0 - ewma_decay) * realized * realized
        )

    def summarize(flags: List[bool]) -> dict:
        count = sum(flags)
        total = len(flags)
        return {
            "exception_count": count,
            "exception_rate_percent": 100.0 * count / total,
            "expected_count_at_nominal_rate": total * tail_probability,
            "longest_consecutive_exception_run": max_run(flags),
            "exception_rate_block_bootstrap_95_percent_interval": (
                moving_block_bootstrap_proportion_interval(
                    flags, block_length=min(20, len(flags)),
                    replications=1000, seed=20261209,
                )
                if len(flags) >= 2 else {"unavailable_reason": "at least two forecasts are required"}
            ),
        }

    expanding_first_cutoff = quantile(fixed_sorted, tail_probability)

    result = {
        "training_observations": len(training),
        "training_start_index": 0,
        "holdout_observations": len(holdout),
        "holdout_start_index": split,
        "confidence_level_percent": confidence_level * 100.0,
        "nominal_exception_rate_percent": tail_probability * 100.0,
        "benchmarks": {
            "expanding_historical": {
                **summarize(expanding_exceptions),
                "first_holdout_var_loss_percent": -expanding_first_cutoff * 100.0,
            },
            "fixed_training_historical": {
                **summarize(fixed_exceptions),
                "var_loss_percent": -fixed_cutoff * 100.0,
            },
            "ewma_gaussian": {
                **summarize(ewma_exceptions),
                "first_holdout_var_loss_percent": ewma_first_var_loss,
                "decay_factor": ewma_decay,
                "initial_variance_method": "training-sample mean squared return, assuming zero conditional mean",
                "distribution_assumption": "Gaussian conditional return distribution with zero conditional mean",
            },
        },
        "method": (
            "Chronological split; no holdout observation is used before its prediction. "
            "Expanding benchmark updates with prior holdout returns; fixed benchmark uses training only. "
            "EWMA updates variance after each scored return using lambda*v + (1-lambda)*r^2."
        ),
        "caveat": (
            "One historical holdout, dependent returns, zero-mean Gaussian EWMA assumptions, and model "
            "selection limit inference; this is not evidence of investment profitability."
        ),
    }
    if _include_exception_flags:
        result["_exception_flags"] = {
            "expanding_historical": expanding_exceptions,
            "fixed_training_historical": fixed_exceptions,
            "ewma_gaussian": ewma_exceptions,
        }
    return result


def max_run(flags: List[bool]) -> int:
    longest = current = 0
    for flag in flags:
        current = current + 1 if flag else 0
        longest = max(longest, current)
    return longest


def moving_block_bootstrap_proportion_interval(
    flags: List[bool], *, block_length: int, replications: int, seed: int
) -> dict:
    """Percentile interval for an event rate, resampling circular blocks."""
    if len(flags) < 2 or block_length < 2 or block_length > len(flags):
        raise ValueError("block_length must be between 2 and sample length")
    if replications < 2:
        raise ValueError("replications must be at least 2")
    rng = random.Random(seed)
    block_count = int(math.ceil(len(flags) / float(block_length)))
    doubled = flags + flags[:block_length - 1]
    prefix = [0]
    for flag in doubled:
        prefix.append(prefix[-1] + int(flag))
    estimates = []
    for _ in range(replications):
        exceptions = 0
        remaining = len(flags)
        for _ in range(block_count):
            start = rng.randrange(len(flags))
            take = min(block_length, remaining)
            exceptions += prefix[start + take] - prefix[start]
            remaining -= take
            if remaining == 0:
                break
        estimates.append(exceptions / len(flags) * 100.0)
    estimates.sort()
    return {
        "level_percent": 95,
        "block_length_observations": block_length,
        "replications": replications,
        "seed": seed,
        "interval_percent": [quantile(estimates, 0.025), quantile(estimates, 0.975)],
        "method": "circular moving-block percentile bootstrap of exception indicators",
        "caveat": "Conditional on this forecast sequence and block length; not a calibrated test of nominal coverage.",
    }


def rolling_origin_var_evaluation(
    returns: List[float], *, initial_training_fraction: float = 0.50,
    folds: int = 5, confidence_level: float = 0.95, ewma_decay: float = 0.94,
    bootstrap_block_length: int = 20,
) -> dict:
    """Evaluate VaR models on sequential, non-overlapping forecast blocks."""
    if not 0.5 <= initial_training_fraction < 1.0:
        raise ValueError("initial_training_fraction must be in [0.5, 1)")
    if folds < 2:
        raise ValueError("folds must be at least 2")
    if bootstrap_block_length < 2:
        raise ValueError("bootstrap_block_length must be at least 2")
    if not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be strictly between 0 and 1")
    if len(returns) < folds + 2 or not all(math.isfinite(value) for value in returns):
        raise ValueError("returns must have enough finite observations for every fold")
    evaluation_start = int(len(returns) * initial_training_fraction)
    if evaluation_start < 2:
        raise ValueError("initial training segment must contain at least two observations")
    evaluation_size = len(returns) - evaluation_start
    if evaluation_size < folds:
        raise ValueError("each fold must contain at least one evaluation observation")

    fold_results = []
    for fold in range(folds):
        start = evaluation_start + (evaluation_size * fold) // folds
        end = evaluation_start + (evaluation_size * (fold + 1)) // folds
        segment = chronological_var_holdout(
            returns[:end], training_fraction=(start + 0.25) / end,
            confidence_level=confidence_level, ewma_decay=ewma_decay,
            _include_exception_flags=True,
        )
        fold_results.append({
            "fold": fold + 1,
            "training_observations": start,
            "evaluation_observations": end - start,
            "benchmarks": segment["benchmarks"],
            "_exception_flags": segment["_exception_flags"],
        })

    benchmark_names = fold_results[0]["benchmarks"]
    aggregate = {}
    for name in benchmark_names:
        count = sum(f["benchmarks"][name]["exception_count"] for f in fold_results)
        total = sum(f["evaluation_observations"] for f in fold_results)
        aggregate[name] = {
            "exception_count": count,
            "evaluation_observations": total,
            "exception_rate_percent": 100.0 * count / total,
            "expected_count_at_nominal_rate": total * (1.0 - confidence_level),
            "worst_fold_exception_rate_percent": max(
                f["benchmarks"][name]["exception_rate_percent"] for f in fold_results
            ),
            "worst_fold_longest_exception_run": max(
                f["benchmarks"][name]["longest_consecutive_exception_run"]
                for f in fold_results
            ),
            "exception_rate_block_bootstrap_95_percent_interval":
                moving_block_bootstrap_proportion_interval(
                    [flag for fold_result in fold_results
                     for flag in fold_result["_exception_flags"][name]],
                    block_length=min(bootstrap_block_length, evaluation_size),
                    replications=1000, seed=20261209,
                ),
            "christoffersen_independence": christoffersen_independence(
                [flag for fold_result in fold_results
                 for flag in fold_result["_exception_flags"][name]]
            ),
            "christoffersen_conditional_coverage": christoffersen_conditional_coverage(
                [flag for fold_result in fold_results
                 for flag in fold_result["_exception_flags"][name]], confidence_level
            ),
        }
    for fold_result in fold_results:
        del fold_result["_exception_flags"]
    return {
        "initial_training_observations": evaluation_start,
        "evaluation_observations": evaluation_size,
        "folds": folds,
        "confidence_level_percent": confidence_level * 100.0,
        "nominal_exception_rate_percent": (1.0 - confidence_level) * 100.0,
        "aggregate_benchmarks": aggregate,
        "fold_results": fold_results,
        "method": (
            "Non-overlapping sequential forecast blocks. At each origin, models are "
            "initialized using data available up to that origin; each block then scores "
            "forecasts made before observing that day's return."
        ),
        "caveat": (
            "Fold exception rates are descriptive. Dependence and a small number of "
            "forecast blocks limit uncertainty claims; the evaluation is not a profitability test."
        ),
    }


def moving_block_bootstrap_volatility_interval(
    values: List[float], *, block_length: int, replications: int, seed: int
) -> dict:
    """Percentile interval for annualized volatility using circular blocks.

    Circular moving blocks retain local dependence within each block. The
    resulting interval is conditional on this sample and the chosen block
    length; it is not a forecast interval or a formal regime-change test.
    """
    if block_length < 2 or block_length > len(values):
        raise ValueError("block_length must be between 2 and sample length")
    if replications < 2:
        raise ValueError("replications must be at least 2")

    rng = random.Random(seed)
    sample_size = len(values)
    block_count = int(math.ceil(sample_size / float(block_length)))
    bootstrap_size = block_count * block_length
    doubled = values + values[:block_length - 1]
    prefix_sum = [0.0]
    prefix_square_sum = [0.0]
    for value in doubled:
        prefix_sum.append(prefix_sum[-1] + value)
        prefix_square_sum.append(prefix_square_sum[-1] + value * value)

    estimates = []
    for _ in range(replications):
        total = 0.0
        total_squares = 0.0
        remaining = bootstrap_size
        for _ in range(block_count):
            start = rng.randrange(sample_size)
            take = block_length
            total += prefix_sum[start + take] - prefix_sum[start]
            total_squares += (
                prefix_square_sum[start + take] - prefix_square_sum[start]
            )
            remaining -= take
            if remaining == 0:
                break
        sample_mean = total / bootstrap_size
        sample_variance = max(
            0.0,
            (total_squares - bootstrap_size * sample_mean * sample_mean)
            / (bootstrap_size - 1),
        )
        estimates.append(math.sqrt(sample_variance) * math.sqrt(252.0) * 100.0)

    estimates.sort()
    return {
        "block_length_trading_days": block_length,
        "bootstrap_observations_per_replication": bootstrap_size,
        "replications": replications,
        "seed": seed,
        "percentile_interval_level": 95,
        "annualized_volatility_percent_interval": [
            quantile(estimates, 0.025), quantile(estimates, 0.975)
        ],
        "interpretation": (
            "Conditional percentile interval from a circular moving-block bootstrap; "
            "sensitive to block length and sample representativeness."
        ),
    }


def analyze(observations: List[Observation]) -> dict:
    returns = [row.market_excess for row in observations]
    smb = [row.smb for row in observations]
    hml = [row.hml for row in observations]
    ordered = sorted(returns)
    count = len(returns)
    squared = [value * value for value in returns]
    absolute = [abs(value) for value in returns]
    lower_tail = [value for value in returns if value <= quantile(ordered, 0.05)]
    rolling_window = min(21, len(returns))
    rolling_volatility = rolling_sample_volatility(returns, rolling_window)
    ordered_rolling_volatility = sorted(rolling_volatility)
    risk_window = min(252, len(returns))
    rolling_risk = rolling_historical_risk(
        returns, window=risk_window, confidence_level=0.95
    )
    backtest_window = min(252, len(returns) - 1)
    var_series = [x["var_loss_percent"] for x in rolling_risk]
    es_series = [x["expected_shortfall_loss_percent"] for x in rolling_risk]
    decades = {}
    for observation in observations:
        decade = (observation.day.year // 10) * 10
        decades.setdefault(decade, []).append(observation.market_excess)
    decade_summaries = {}
    for decade, values in sorted(decades.items()):
        if len(values) < 2:
            continue
        ordered_values = sorted(values)
        tail_cutoff = quantile(ordered_values, 0.05)
        decade_summaries[str(decade)] = {
            "observations": len(values),
            "start_date": next(
                row.day.isoformat() for row in observations
                if (row.day.year // 10) * 10 == decade
            ),
            "end_date": next(
                row.day.isoformat() for row in reversed(observations)
                if (row.day.year // 10) * 10 == decade
            ),
            "mean_daily_percent": statistics.mean(values) * 100.0,
            "volatility_annualized_percent":
                statistics.stdev(values) * math.sqrt(252.0) * 100.0,
            "excess_kurtosis_moment": excess_kurtosis(values),
            "quantiles_daily_percent": {
                f"{int(p * 100)}%": quantile(ordered_values, p) * 100.0
                for p in (0.01, 0.05, 0.5, 0.95, 0.99)
            },
            "worst_5_percent_mean_daily_percent": statistics.mean(
                [x for x in values if x <= tail_cutoff]
            ) * 100.0,
            "acf_lag1_absolute_returns": autocorrelation(
                [abs(x) for x in values], 1
            ),
            "ljung_box_squared_returns_lag10": ljung_box(
                [x * x for x in values], min(10, len(values) - 1)
            ),
        }

    return {
        "observations": count,
        "start_date": observations[0].day.isoformat(),
        "end_date": observations[-1].day.isoformat(),
        "market_excess_return": {
            **summarize_factor(returns),
            "historical_risk_95_percent": historical_var_expected_shortfall(
                returns, 0.95
            ),
            "historical_risk_99_percent": historical_var_expected_shortfall(
                returns, 0.99
            ),
            "worst_5_percent_mean_daily_percent": statistics.mean(lower_tail) * 100.0,
            "acf_lag1_returns": autocorrelation(returns, 1),
            "acf_lag1_absolute_returns": autocorrelation(absolute, 1),
            "acf_lag1_squared_returns": autocorrelation(squared, 1),
            "ljung_box_squared_returns_lag10": (
                ljung_box(squared, min(10, len(squared) - 1))
            ),
        },
        "factor_summaries": {
            "Mkt-RF": summarize_factor(returns),
            "SMB": summarize_factor(smb),
            "HML": summarize_factor(hml),
        },
        "factor_correlations": {
            "columns": ["Mkt-RF", "SMB", "HML"],
            "matrix": [
                [correlation(a, b) for b in (returns, smb, hml)]
                for a in (returns, smb, hml)
            ],
        },
        "rolling_market_volatility": {
            "window_trading_days": rolling_window,
            "observations": len(rolling_volatility),
            "annualized_percent_quantiles": {
                f"{int(p * 100)}%": quantile(
                    ordered_rolling_volatility, p
                ) * math.sqrt(252.0) * 100.0
                for p in (0.1, 0.5, 0.9, 0.99)
            },
        },
        "rolling_historical_risk": {
            "window_trading_days": risk_window,
            "observations": len(rolling_risk),
            "confidence_level_percent": 95.0,
            "var_loss_percent_quantiles": {
                f"{int(p * 100)}%": quantile(sorted(var_series), p)
                for p in (0.1, 0.5, 0.9, 0.99)
            },
            "expected_shortfall_loss_percent_quantiles": {
                f"{int(p * 100)}%": quantile(sorted(es_series), p)
                for p in (0.1, 0.5, 0.9, 0.99)
            },
            "caveat": "Overlapping historical windows; descriptive, not a forecast or backtest.",
        },
        "historical_var_backtest_95_percent": rolling_var_backtest(
            returns, window=backtest_window, confidence_level=0.95
        ),
        "historical_var_holdout_95_percent": chronological_var_holdout(
            returns, training_fraction=0.70, confidence_level=0.95, ewma_decay=0.94
        ),
        "rolling_origin_var_95_percent": (
            rolling_origin_var_evaluation(
                returns, initial_training_fraction=0.50, folds=5, confidence_level=0.95
            )
            if len(returns) >= 12
            else {"unavailable_reason": "at least 12 observations are required for five folds"}
        ),
        "market_volatility_block_bootstrap":
            moving_block_bootstrap_volatility_interval(
                returns, block_length=min(20, len(returns)),
                replications=500, seed=20261209
            ),
        "decade_summaries": decade_summaries,
        "method": {
            "factor": "Mkt-RF (market excess return)",
            "source_units": "percent per day",
            "analysis_units": "decimal simple returns; displayed as percent",
            "annualization": "252 trading days; descriptive convention",
            "quantiles": "linear interpolation between order statistics",
            "volatility_clustering_proxies": "lag-1 ACF of absolute and squared returns",
            "volatility_uncertainty": (
                "95% percentile interval from 500 circular moving-block bootstrap "
                "replications with 20-trading-day blocks and fixed seed 20261209"
            ),
            "caveat": "No formal hypothesis test or forecast is performed.",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    observations, member = parse_archive(args.archive)
    result = analyze(observations)
    result["source"] = json.loads(args.manifest.read_text(encoding="utf-8"))
    result["source"]["archive_member"] = member
    rendered = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(f"Wrote {args.output}")
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
