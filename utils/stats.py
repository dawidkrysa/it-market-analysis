"""
Shared statistical helpers for the analysis pages.

Everything here is plain pandas/scipy/statsmodels (no Streamlit), so it can be reused
across pages and tested in isolation.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats
from statsmodels.stats.multitest import multipletests

# Rank correlations on fewer points than this are not reported.
MIN_CORR_N = 5
BOOTSTRAP_RESAMPLES = 2000


@dataclass(frozen=True)
class CorrResult:
    """
    Spearman rank correlation with a confidence interval.

    Attributes:
        rho: Spearman's rho.
        p: Two-sided p-value of H0: rho = 0.
        ci_low: Lower bound of the 95% confidence interval.
        ci_high: Upper bound of the 95% confidence interval.
        n: Number of paired observations.
    """

    rho: float
    p: float
    ci_low: float
    ci_high: float
    n: int


@dataclass(frozen=True)
class EffectResult:
    """
    Percentage effect on pay estimated by a log-linear regression with controls.

    Attributes:
        pct: Estimated effect in percent (exp(beta) - 1, times 100).
        ci_low: Lower bound of the 95% confidence interval, in percent.
        ci_high: Upper bound of the 95% confidence interval, in percent.
        p: Two-sided p-value of H0: beta = 0.
        n: Number of offers in the model.
        n_clusters: Number of employer clusters behind the standard errors.
    """

    pct: float
    ci_low: float
    ci_high: float
    p: float
    n: int
    n_clusters: int


def spearman_ci(x: pd.Series, y: pd.Series, alpha: float = 0.05) -> CorrResult | None:
    """
    Spearman correlation with a Fisher-z confidence interval (Bonett-Wright variance).

    Bonett & Wright (2000) adjust the Fisher-z standard error for rank correlations:
    se = sqrt((1 + rho^2 / 2) / (n - 3)). The interval is deterministic and cheap,
    unlike a bootstrap, so it also works for offer-level data with thousands of rows.

    Args:
        x (pd.Series): First variable.
        y (pd.Series): Second variable (aligned with `x`).
        alpha (float): Significance level (0.05 -> 95% interval).

    Returns:
        CorrResult | None: None if fewer than MIN_CORR_N complete pairs or a constant variable.
    """
    pair = pd.concat([x, y], axis=1).dropna()
    n = len(pair)
    if n < MIN_CORR_N or pair.iloc[:, 0].nunique() < 2 or pair.iloc[:, 1].nunique() < 2:
        return None
    rho, p = stats.spearmanr(pair.iloc[:, 0], pair.iloc[:, 1])
    rho_c = float(np.clip(rho, -0.9999, 0.9999))
    se = np.sqrt((1 + rho_c**2 / 2) / (n - 3))
    z = stats.norm.ppf(1 - alpha / 2)
    low, high = np.tanh(np.arctanh(rho_c) + np.array([-z, z]) * se)
    return CorrResult(float(rho), float(p), float(low), float(high), n)


def strength_label(rho: float) -> str:
    """
    Describe the strength of a correlation in plain words.

    Args:
        rho (float): Correlation coefficient (-1..1).

    Returns:
        str: "praktycznie żaden", "słaby", "umiarkowany" or "silny".
    """
    size = abs(rho)
    if size < 0.1:
        return "praktycznie żaden"
    if size < 0.3:
        return "słaby"
    if size < 0.5:
        return "umiarkowany"
    return "silny"


def significance_label(p_value: float) -> str:
    """
    Plain-language significance label for a p-value.

    Args:
        p_value (float): The p-value of a test.

    Returns:
        str: Label used in metric deltas and tables.
    """
    if p_value < 0.001:
        return "Bardzo silnie istotna (p < 0.001)"
    if p_value < 0.01:
        return "Silnie istotna (p < 0.01)"
    if p_value < 0.05:
        return "Istotna statystycznie (p < 0.05)"
    return "Nieistotna (nie odróżnia się od szumu)"


def holm_adjust(p_values: list[float]) -> list[float]:
    """
    Holm-Bonferroni adjustment for testing a family of hypotheses at once.

    Args:
        p_values (list[float]): Raw p-values.

    Returns:
        list[float]: Adjusted p-values in the same order (compare them with 0.05).
    """
    if not p_values:
        return []
    return list(multipletests(p_values, method="holm")[1])


def bootstrap_median_ci(
    values: np.ndarray, alpha: float = 0.05, resamples: int = BOOTSTRAP_RESAMPLES
) -> tuple[float, float]:
    """
    Percentile-bootstrap confidence interval for the median.

    Args:
        values (np.ndarray): Observations (no NaN).
        alpha (float): Significance level (0.05 -> 95% interval).
        resamples (int): Number of bootstrap resamples.

    Returns:
        tuple[float, float]: Lower and upper bound; (nan, nan) for fewer than 2 values.
    """
    if len(values) < 2:
        return float("nan"), float("nan")
    rng = np.random.default_rng(42)  # fixed seed -> stable numbers between reruns
    medians = np.median(rng.choice(values, size=(resamples, len(values)), replace=True), axis=1)
    low, high = np.quantile(medians, [alpha / 2, 1 - alpha / 2])
    return float(low), float(high)


def log_pay_effect(
    df: pd.DataFrame, regressor: str, controls: list[str], cluster: str
) -> EffectResult | None:
    """
    Percentage effect of one regressor on pay, holding the controls fixed.

    Fits OLS of log(salary midpoint) on the regressor plus categorical controls, with
    standard errors clustered by employer (offers of one company are not independent).
    exp(beta) - 1 is read as "offers with the feature pay X% more than comparable ones".

    Args:
        df (pd.DataFrame): Offers with "Srednia_Kwota", the regressor, the controls and
            the cluster column.
        regressor (str): Column whose effect is estimated (0/1 flag or a count).
        controls (list[str]): Categorical control columns (e.g. ["Poziom", "Source"]).
        cluster (str): Column identifying the employer.

    Returns:
        EffectResult | None: None if too few offers, too few clusters or no variation.
    """
    cols = ["Srednia_Kwota", regressor, *controls, cluster]
    data = df[cols].dropna()
    data = data[data["Srednia_Kwota"] > 0]
    if len(data) < 30 or data[regressor].nunique() < 2 or data[cluster].nunique() < 10:
        return None
    data = data.assign(
        log_pay=np.log(data["Srednia_Kwota"].astype(float)),
        x=data[regressor].astype(float),
        groups=pd.factorize(data[cluster])[0],
    )
    terms = [f"C({c})" for c in controls if data[c].nunique() > 1]
    formula = "log_pay ~ x" + "".join(f" + {t}" for t in terms)
    model = smf.ols(formula, data=data).fit(cov_type="cluster", cov_kwds={"groups": data["groups"]})
    beta = model.params["x"]
    low, high = model.conf_int().loc["x"]
    return EffectResult(
        pct=float(np.expm1(beta) * 100),
        ci_low=float(np.expm1(low) * 100),
        ci_high=float(np.expm1(high) * 100),
        p=float(model.pvalues["x"]),
        n=len(data),
        n_clusters=int(data["groups"].nunique()),
    )
