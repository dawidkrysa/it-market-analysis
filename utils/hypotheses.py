"""
Additional research hypotheses (H3-H9) and correlation diagnostics for the statistics page.

Each function takes the frames produced by `DatabaseHandler.get_cached_market_data` /
`get_level_market_data` and returns plain pandas objects plus a `CorrResult` or
`EffectResult` (see `utils.stats`), so the page only renders. No Streamlit here.

Tests are run where the question lives: correlations between technology traits use one
row per technology, while questions about single offers (stack breadth, employer, city)
use one row per offer, with controls for level and portal and standard errors clustered
by employer.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from utils.db_handler import PLAUSIBLE_SALARY_RANGE, level_niche_metrics, normalize_company_name
from utils.stats import (
    CorrResult,
    EffectResult,
    bootstrap_median_ci,
    holm_adjust,
    log_pay_effect,
    spearman_ci,
)

# Career order of the levels, used as an ordinal variable (H8).
LEVEL_RANK: dict[str, int] = {"TRAINEE": 0, "JUNIOR": 1, "MID": 2, "SENIOR": 3}
# Offers listing more technologies than this are pooled into the top bucket (H4), so a few
# tag-heavy ads don't drive the slope.
MAX_TECH_COUNT = 10
# Number of largest employers treated as "big recruiters" (H6).
TOP_RECRUITERS = 10
# Minimum offers behind one point of a per-group median chart.
MIN_GROUP_N = 10
WARSAW_NAMES = frozenset({"warszawa", "warsaw"})

# Technology traits shown in the correlation matrix: column -> display label.
MATRIX_COLUMNS: dict[str, str] = {
    "Liczba_Ofert": "Liczba ofert",
    "Mediana_Zarobkow": "Mediana płac",
    "Wzgledny_Wiek_Ogloszen": "Względny wiek ogłoszeń",
    "Udzial_Ofert_Poziomu": "Udział ofert poziomu",
    "Procent_Ofert_Z_Widelkami": "Odsetek ofert z widełkami",
    "Szerokosc_Widelek": "Szerokość widełek",
}


def offer_features(df_raw: pd.DataFrame, df_exploded: pd.DataFrame) -> pd.DataFrame:
    """
    One row per offer with the variables used by the offer-level tests.

    Args:
        df_raw (pd.DataFrame): Offers (level-filtered or not) with salary columns resolved.
        df_exploded (pd.DataFrame): Offer x technology frame (used to count technologies).

    Returns:
        pd.DataFrame: ID, Srednia_Kwota, Poziom, Source, Firma_Norm (employer key),
            Liczba_Technologii (recognised tags, capped at MAX_TECH_COUNT) and Warszawa (0/1).
    """
    n_tech = df_exploded.groupby("ID")["Technologia_Pojedyncza"].nunique()
    out = df_raw[["ID", "Srednia_Kwota", "Poziom", "Source", "Firma", "Lokalizacja"]].copy()
    out["Poziom"] = out["Poziom"].astype(str)
    out["Source"] = out["Source"].astype(str)
    out["Firma_Norm"] = out["Firma"].map(normalize_company_name)
    out["Liczba_Technologii"] = out["ID"].map(n_tech).clip(upper=MAX_TECH_COUNT)
    city = out["Lokalizacja"].fillna("").astype(str).str.strip().str.lower()
    out["Warszawa"] = city.isin(WARSAW_NAMES).astype(int)
    return out.drop(columns=["Firma", "Lokalizacja"])


# ---------------------------------------------------------------------------
# Correlation diagnostics
# ---------------------------------------------------------------------------


def per_level_correlations(
    df_exploded_all: pd.DataFrame,
    levels: list[str],
    select_niches: Callable[[pd.DataFrame], pd.DataFrame],
) -> pd.DataFrame:
    """
    H1 and H2 recomputed separately for each selected level (Simpson's paradox check).

    Args:
        df_exploded_all (pd.DataFrame): Offer x technology frame for all levels.
        levels (list[str]): Level codes to compare.
        select_niches (Callable): Applies the page's niche filters to level metrics.

    Returns:
        pd.DataFrame: One row per level: Poziom, n (technologies), H1 and H2 results
            (CorrResult or None).
    """
    rows = []
    for level in levels:
        metrics = level_niche_metrics(df_exploded_all, [level])
        niches = select_niches(metrics) if not metrics.empty else metrics
        if niches.empty:
            rows.append({"Poziom": level, "n": 0, "H1": None, "H2": None})
            continue
        rows.append(
            {
                "Poziom": level,
                "n": len(niches),
                "H1": spearman_ci(niches["Liczba_Ofert"], niches["Mediana_Zarobkow"]),
                "H2": spearman_ci(niches["Wzgledny_Wiek_Ogloszen"], niches["Mediana_Zarobkow"]),
            }
        )
    return pd.DataFrame(rows)


def spearman_matrix(niches: pd.DataFrame) -> pd.DataFrame:
    """
    Spearman correlation matrix of the technology traits in MATRIX_COLUMNS.

    Constant or missing traits (e.g. the level share when all levels are selected) are left
    out. Labels are the display names.

    Args:
        niches (pd.DataFrame): One row per technology.

    Returns:
        pd.DataFrame: Square correlation matrix (empty if fewer than two usable traits).
    """
    cols = [c for c in MATRIX_COLUMNS if c in niches and niches[c].nunique(dropna=True) > 1]
    if len(cols) < 2:
        return pd.DataFrame()
    matrix = niches[cols].corr(method="spearman")
    labels = [MATRIX_COLUMNS[c] for c in cols]
    matrix.index, matrix.columns = labels, labels
    return matrix


# ---------------------------------------------------------------------------
# H3-H9
# ---------------------------------------------------------------------------


def openness_vs_junior_pay(
    df_exploded_all: pd.DataFrame, min_offers: int = 20, min_salary_n: int = 5
) -> tuple[pd.DataFrame, CorrResult | None]:
    """
    H3: technologies open to juniors pay juniors less.

    Args:
        df_exploded_all (pd.DataFrame): Offer x technology frame for all levels.
        min_offers (int): Minimum offers (all levels) for a technology's junior share.
        min_salary_n (int): Minimum junior offers with a salary range behind the median.

    Returns:
        tuple[pd.DataFrame, CorrResult | None]: Technologies with Udzial_Ofert_Poziomu
            (junior share, %) and Mediana_Zarobkow (junior median), and the correlation.
    """
    metrics = level_niche_metrics(df_exploded_all, ["JUNIOR"])
    if metrics.empty:
        return metrics, None
    total = df_exploded_all.groupby("Technologia_Pojedyncza")["ID"].count()
    metrics["Liczba_Ofert_Wszystkie"] = metrics["Technologia_Pojedyncza"].map(total)
    metrics = metrics[
        (metrics["Liczba_Ofert_Wszystkie"] >= min_offers)
        & (metrics["Liczba_Ofert_Z_Widelkami"] >= min_salary_n)
    ].dropna(subset=["Mediana_Zarobkow"])
    return metrics, spearman_ci(metrics["Udzial_Ofert_Poziomu"], metrics["Mediana_Zarobkow"])


def stack_breadth(offers: pd.DataFrame) -> tuple[EffectResult | None, pd.DataFrame, pd.DataFrame]:
    """
    H4: offers asking for more technologies pay more.

    Args:
        offers (pd.DataFrame): Output of `offer_features` (selected levels).

    Returns:
        tuple: Effect of one more technology on pay (controls: level, portal), a per-level
            table (Poziom, CorrResult) and per-level medians by technology count for a chart.
    """
    data = offers.dropna(subset=["Srednia_Kwota", "Liczba_Technologii"])
    effect = log_pay_effect(data, "Liczba_Technologii", ["Poziom", "Source"], "Firma_Norm")
    per_level = pd.DataFrame(
        [
            {"Poziom": level, "corr": spearman_ci(grp["Liczba_Technologii"], grp["Srednia_Kwota"])}
            for level, grp in data.groupby("Poziom")
        ]
    )
    chart = (
        data.groupby(["Poziom", "Liczba_Technologii"])["Srednia_Kwota"]
        .agg(Mediana="median", n="count")
        .reset_index()
    )
    return effect, per_level, chart[chart["n"] >= MIN_GROUP_N]


def rarity_vs_hiring_difficulty(niches: pd.DataFrame) -> CorrResult | None:
    """
    H5: rarer technologies are harder to hire for (their ads stay up longer).

    Args:
        niches (pd.DataFrame): One row per technology (Liczba_Ofert, Wzgledny_Wiek_Ogloszen).

    Returns:
        CorrResult | None: Spearman correlation of offer count and relative ad age.
    """
    return spearman_ci(niches["Liczba_Ofert"], niches["Wzgledny_Wiek_Ogloszen"])


def top_recruiters(df_all: pd.DataFrame, k: int = TOP_RECRUITERS) -> list[str]:
    """
    The k employers with the most offers on the whole market (normalized names).

    Args:
        df_all (pd.DataFrame): All offers (all levels).
        k (int): How many employers to return.

    Returns:
        list[str]: Normalized employer names, largest first.
    """
    names = df_all["Firma"].map(normalize_company_name)
    return names[names != "nieznana"].value_counts().head(k).index.tolist()


def median_by_flag(offers: pd.DataFrame, flag: str) -> pd.DataFrame:
    """
    Median pay per level for offers with and without a 0/1 feature.

    Args:
        offers (pd.DataFrame): Output of `offer_features`.
        flag (str): Name of the 0/1 column.

    Returns:
        pd.DataFrame: Poziom, n_tak, Mediana_tak, n_nie, Mediana_nie, Roznica_pct.
    """
    data = offers.dropna(subset=["Srednia_Kwota"])
    rows = []
    for level, grp in data.groupby("Poziom"):
        yes = grp.loc[grp[flag] == 1, "Srednia_Kwota"]
        no = grp.loc[grp[flag] == 0, "Srednia_Kwota"]
        rows.append(
            {
                "Poziom": level,
                "n_tak": len(yes),
                "Mediana_tak": yes.median(),
                "n_nie": len(no),
                "Mediana_nie": no.median(),
                "Roznica_pct": (yes.median() / no.median() - 1) * 100
                if len(yes) and len(no)
                else np.nan,
            }
        )
    return pd.DataFrame(rows)


def employer_size_effect(
    offers: pd.DataFrame, df_all: pd.DataFrame, recruiters: list[str]
) -> tuple[EffectResult | None, pd.DataFrame]:
    """
    H6: bigger employers pay more (the employer-size wage premium).

    Size is the employer's number of offers on the whole market (a proxy for hiring
    volume, not headcount), entered as log2, so the effect reads "per doubling of size".
    A continuous measure is used instead of a top-k flag: with only k flagged employers,
    clustered standard errors would rest on k clusters and be unreliable.

    Args:
        offers (pd.DataFrame): Output of `offer_features` (selected levels).
        df_all (pd.DataFrame): All offers, used to measure employer size.
        recruiters (list[str]): Normalized names of the biggest recruiters, for the
            descriptive "top vs rest" table.

    Returns:
        tuple: Pay effect per doubling of employer size (controls: level, portal) and the
            per-level median table for the biggest recruiters vs the rest.
    """
    size = df_all["Firma"].map(normalize_company_name).value_counts()
    data = offers.assign(
        Log2_Wielkosc=np.log2(offers["Firma_Norm"].map(size)),
        Duzy_Rekruter=offers["Firma_Norm"].isin(recruiters).astype(int),
    )
    effect = log_pay_effect(data, "Log2_Wielkosc", ["Poziom", "Source"], "Firma_Norm")
    return effect, median_by_flag(data, "Duzy_Rekruter")


def warsaw_effect(offers: pd.DataFrame) -> tuple[EffectResult | None, pd.DataFrame]:
    """
    H7: offers located in Warsaw pay more than in the rest of the country.

    Args:
        offers (pd.DataFrame): Output of `offer_features` (selected levels).

    Returns:
        tuple: Pay effect of a Warsaw location (controls: level, portal) and the per-level
            median table.
    """
    effect = log_pay_effect(offers, "Warszawa", ["Poziom", "Source"], "Firma_Norm")
    return effect, median_by_flag(offers, "Warszawa")


def _plausible_midpoint(df: pd.DataFrame, od_col: str, do_col: str, typ: str) -> pd.Series:
    """Range midpoint, NaN where either bound is missing or outside PLAUSIBLE_SALARY_RANGE."""
    low, high = PLAUSIBLE_SALARY_RANGE[typ]
    od = pd.to_numeric(df[od_col], errors="coerce")
    do = pd.to_numeric(df[do_col], errors="coerce")
    ok = od.between(low, high) & do.between(low, high)
    return ((od + do) / 2).where(ok)


def b2b_premium_by_level(df_all: pd.DataFrame) -> tuple[pd.DataFrame, CorrResult | None]:
    """
    H8: the B2B premium over an employment contract grows with seniority.

    Uses only offers quoting both a UoP and a B2B range, so the ratio compares two
    variants of the same job. Offers quoting the very same amounts for both (ratio 1.0)
    are left out of the medians and the test: on real data they are about a quarter of
    the pairs and over half at junior level, and look like one range typed twice rather
    than a B2B rate, so they would manufacture a "premium grows with level" trend.

    Args:
        df_all (pd.DataFrame): All offers with the raw type-specific salary columns.

    Returns:
        tuple: Per-level table (Poziom, n, Identyczne_pct, Mediana_Stosunku, ci_low,
            ci_high) and the Spearman correlation between level (ordinal) and the B2B/UoP
            ratio, both without identical-amount offers.
    """
    uop = _plausible_midpoint(
        df_all, "Wynagrodzenie UoP Od", "Wynagrodzenie UoP Do", "UoP (brutto)"
    )
    b2b = _plausible_midpoint(df_all, "Wynagrodzenie B2B Od", "Wynagrodzenie B2B Do", "B2B (netto)")
    data = pd.DataFrame({"Poziom": df_all["Poziom"].astype(str), "Stosunek": b2b / uop}).dropna()
    data = data[data["Poziom"].isin(["JUNIOR", "MID", "SENIOR"])]
    data = data.assign(Identyczne=np.isclose(data["Stosunek"], 1.0, atol=1e-3))
    rows = []
    for level in ("JUNIOR", "MID", "SENIOR"):
        at_level = data[data["Poziom"] == level]
        ratios = at_level.loc[~at_level["Identyczne"], "Stosunek"].to_numpy()
        low, high = bootstrap_median_ci(ratios)
        rows.append(
            {
                "Poziom": level,
                "n": len(ratios),
                "Identyczne_pct": at_level["Identyczne"].mean() * 100 if len(at_level) else np.nan,
                "Mediana_Stosunku": float(np.median(ratios)) if len(ratios) else np.nan,
                "ci_low": low,
                "ci_high": high,
            }
        )
    distinct = data[~data["Identyczne"]]
    corr = spearman_ci(distinct["Poziom"].map(LEVEL_RANK), distinct["Stosunek"])
    return pd.DataFrame(rows), corr


def range_width_vs_rarity(
    df_raw: pd.DataFrame, df_exploded: pd.DataFrame, niches: pd.DataFrame
) -> tuple[pd.DataFrame, CorrResult | None]:
    """
    H9: rarer technologies come with wider salary ranges (more room to negotiate).

    Relative width of one offer = (upper - lower) / midpoint, in percent.

    Args:
        df_raw (pd.DataFrame): Offers with the resolved "Wynagrodzenie Od/Do" columns.
        df_exploded (pd.DataFrame): Offer x technology frame (same levels as df_raw).
        niches (pd.DataFrame): Technologies to test (one row each).

    Returns:
        tuple: `niches` with a Szerokosc_Widelek column (median relative width, %) and the
            Spearman correlation of offer count and that width.
    """
    width = (
        (df_raw["Wynagrodzenie Do"] - df_raw["Wynagrodzenie Od"]) / df_raw["Srednia_Kwota"] * 100
    ).where(df_raw["Ma_Realne_Wynagrodzenie"])
    width_by_id = pd.Series(width.to_numpy(), index=df_raw["ID"]).dropna()
    per_tech = (
        df_exploded.assign(w=df_exploded["ID"].map(width_by_id))
        .dropna(subset=["w"])
        .groupby("Technologia_Pojedyncza")["w"]
        .median()
    )
    out = niches.assign(Szerokosc_Widelek=niches["Technologia_Pojedyncza"].map(per_tech))
    return out, spearman_ci(out["Liczba_Ofert"], out["Szerokosc_Widelek"])


def transparency_vs_pay(niches: pd.DataFrame) -> CorrResult | None:
    """
    H10: better-paid technologies disclose salary ranges less often.

    If true, medians of the best-paid technologies rest on a less representative subset
    of offers (selection bias in the salary statistics).

    Args:
        niches (pd.DataFrame): One row per technology.

    Returns:
        CorrResult | None: Spearman correlation of the disclosure rate and the median.
    """
    return spearman_ci(niches["Procent_Ofert_Z_Widelkami"], niches["Mediana_Zarobkow"])


# ---------------------------------------------------------------------------
# Summary across the hypothesis family
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HypothesisRow:
    """
    One hypothesis in the summary table.

    Attributes:
        code: Short id, e.g. "H3".
        question: The hypothesis in plain words.
        expected: Expected sign of the effect: +1, -1, or 0 for "any difference".
        effect: Estimated effect (rho or percent) - its sign is compared with `expected`.
        effect_text: Effect formatted for display, with its confidence interval.
        n: Number of observations behind the test.
        unit: What one observation is ("technologie" or "oferty").
        p: Raw two-sided p-value.
    """

    code: str
    question: str
    expected: int
    effect: float
    effect_text: str
    n: int
    unit: str
    p: float


def summarize(rows: list[HypothesisRow]) -> pd.DataFrame:
    """
    Summary table with Holm-adjusted p-values and a plain-language verdict.

    Args:
        rows (list[HypothesisRow]): Tested hypotheses (untestable ones left out).

    Returns:
        pd.DataFrame: One row per hypothesis, ready to display.
    """
    adjusted = holm_adjust([r.p for r in rows])
    records = []
    for row, p_adj in zip(rows, adjusted, strict=True):
        if p_adj >= 0.05:
            verdict = "brak dowodów"
        elif row.expected == 0 or np.sign(row.effect) == row.expected:
            verdict = "dane zgodne z hipotezą"
        else:
            verdict = "efekt odwrotny do hipotezy"
        records.append(
            {
                "Hipoteza": row.code,
                "Pytanie": row.question,
                "Werdykt": verdict,
                "Efekt [95% CI]": row.effect_text,
                "n": f"{row.n} {row.unit}",
                "p": row.p,
                "p (Holm)": p_adj,
            }
        )
    return pd.DataFrame(records)
