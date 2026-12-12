"""
Radar Mikro-nisz - Statistical Correlation Analysis Module.

This module verifies the "Blue Ocean" strategy hypotheses using statistical
methods (Spearman and Kendall correlation tests) to analyze the relationship
between technology niche size, vacancy duration, and salary levels.
"""

import numpy as np
import pandas as pd
import plotly.express as px
import statsmodels.api as sm
import streamlit as st
from scipy import stats

from utils.charts import palette
from utils.db_handler import SALARY_TYPE_COLUMNS, DatabaseHandler
from utils.hypotheses import (
    MAX_TECH_COUNT,
    MIN_GROUP_N,
    TOP_RECRUITERS,
    HypothesisRow,
    b2b_premium_by_level,
    employer_size_effect,
    offer_features,
    openness_vs_junior_pay,
    per_level_correlations,
    range_width_vs_rarity,
    rarity_vs_hiring_difficulty,
    spearman_matrix,
    stack_breadth,
    summarize,
    top_recruiters,
    transparency_vs_pay,
    warsaw_effect,
)
from utils.stats import (
    CorrResult,
    EffectResult,
    significance_label,
    spearman_ci,
    strength_label,
)
from utils.ui import (
    LEVEL_LABELS,
    available_levels,
    insight_box,
    is_entry_level,
    level_selector,
    levels_label,
    salary_type_selector,
)

# --- Configuration and Header ---
st.title("Analiza Korelacji: Niszowość vs Wynagrodzenia")

st.markdown("""
**Cel analizy:** Weryfikujemy, czy strategia "Błękitnego Oceanu" ma rzeczywiste pokrycie w danych finansowych polskiego rynku IT. Sprawdzamy dwie kluczowe hipotezy badawcze:

1. **Hipoteza Niszowości (Podaż):** Zakładamy, że rzadkie technologie (niski wybór ofert) wymuszają na pracodawcach oferowanie wyższych stawek z powodu trudności w znalezieniu specjalisty.
2. **Hipoteza Deficytu (Czas):** Zakładamy, że ogłoszenia, które najdłużej "wiszą" na rynku (najtrudniejsze do obsadzenia), oferują wyższe wynagrodzenia jako formę przyciągnięcia talentów.

Dalej sprawdzamy, czy wynik nie zależy od mieszania poziomów doświadczenia, pokazujemy mapę zależności między cechami technologii i testujemy siedem dodatkowych hipotez (H3-H9). Na końcu jest podsumowanie wszystkich hipotez z korektą na wielokrotne testowanie.
""")

with st.expander("Słowniczek pojęć statystycznych (Rozwiń, jeśli potrzebujesz)"):
    st.markdown("""
    * **Korelacja (ρ / τ):** Wynik od -1 do 1. 
      * Wartość blisko **1** oznacza, że gdy rośnie jedna rzecz, rośnie też druga (np. więcej ofert = wyższa płaca).
      * Wartość blisko **-1** oznacza, że gdy jedna rośnie, druga maleje (np. więcej ofert = niższa płaca).
      * Wartość blisko **0** to brak związku.
    * **Wartość p (p-value):** Odpowiada na pytanie: jak zaskakujący byłby taki (albo jeszcze silniejszy) związek, gdyby w rzeczywistości żadnego związku nie było.
      * Mała wartość p oznacza, że wynik trudno wytłumaczyć samym przypadkowym szumem w danych. Przy **p < 0.05** nazywamy wynik **istotnym statystycznie**.
      * Wartość p **nie jest** prawdopodobieństwem, że wynik jest przypadkiem, ani że hipoteza jest prawdziwa. Nie mówi też, czy związek jest duży: o sile związku mówi sama korelacja.
    * **Test Spearmana / Kendalla:** Dwa różne wzory matematyczne do liczenia korelacji. Używamy ich, ponieważ zarobki w IT nie rosną idealnie "od linijki", a te testy świetnie radzą sobie z takimi danymi.
    * **Regresja OLS:** Dopasowuje linię prostą (y = a + b·x) do danych metodą najmniejszych kwadratów. Współczynnik **b (nachylenie)** mówi, o ile zmienia się wynagrodzenie przy wzroście x o 1 jednostkę.
    * **R² (R-kwadrat):** Odsetek (0-1) zmienności wynagrodzeń, który model wyjaśnia samym x. Blisko 1 = model dobrze pasuje, blisko 0 = x prawie nic nie tłumaczy.
    * **Skośność:** Mówi, czy rozkład danych jest symetryczny. Dodatnia = ogon wartości wysokich (nieliczne bardzo drogie oferty ciągną średnią w górę), ujemna = odwrotnie.
    * **Kurtoza:** Mówi o "grubości ogonów" rozkładu względem rozkładu normalnego. Wysoka wartość = więcej skrajnych wartości odstających niż w typowym rozkładzie.
    * **95% przedział ufności (CI):** Zakres wiarygodnych wartości: przedziały liczone tą metodą obejmują prawdziwą wartość w 95 na 100 prób. Wąski przedział = precyzyjny wynik; przedział obejmujący 0 = nie wiemy nawet, w którą stronę działa związek.
    * **Korekta Holma:** Przy wielu testach naraz łatwiej o przypadkowo „istotny” wynik. Korekta podnosi wartości p tak, żeby w całej rodzinie hipotez szansa na choćby jeden fałszywy alarm nie przekroczyła 5%.
    * **Korelacja to nie przyczynowość:** nawet istotny związek nie mówi, że jedna rzecz powoduje drugą. Obie mogą zależeć od czegoś trzeciego, np. od poziomu doświadczenia albo portalu.
    """)


# --- Database Initialization ---
@st.cache_resource
def get_db_handler() -> DatabaseHandler:
    """
    Initialize and cache the database handler.

    Returns:
        DatabaseHandler: The cached database connection instance.
    """
    return DatabaseHandler()


try:
    db = get_db_handler()
except Exception as e:
    st.error(f"Błąd połączenia z bazą danych: {e}")
    st.stop()

# --- Sidebar Panel ---
typ_wynagrodzenia, jednostka_label = salary_type_selector()
pal = palette()
jest_stawka_godzinowa = typ_wynagrodzenia == "Stawka godzinowa"

try:
    df_all, _, _ = DatabaseHandler.get_cached_market_data(typ_wynagrodzenia)
except Exception as e:
    st.error(f"Błąd: {e}")
    st.stop()
if df_all.empty:
    st.warning("Baza danych jest pusta - uruchom scraping w panelu administracyjnym.")
    st.stop()

poziomy = level_selector(available_levels(df_all))
if not poziomy:
    st.info("Wybierz co najmniej jeden poziom doświadczenia w panelu bocznym.")
    st.stop()
# Lower niche-size defaults at entry level (see docs/specs/SPEC-02).
entry = is_entry_level(poziomy)

st.sidebar.markdown("### Wielkość rynku")
min_jobs = st.sidebar.slider(
    "Min. liczba ofert (wiarygodność)",
    1,
    50,
    5 if entry else 10,
    1,
    help="Odrzuca technologie, które pojawiły się np. tylko raz (literówki, błędy).",
)
max_jobs = st.sidebar.slider(
    "Max. liczba ofert (nasycenie)",
    30,
    300,
    80 if entry else 150,
    10,
    help="Górny limit niszy. Powyżej tej wartości zaczyna się 'Czerwony Ocean' (duża konkurencja).",
)

st.sidebar.markdown("### Filtry anomalii płacowych")
if jest_stawka_godzinowa:
    min_salary = st.sidebar.slider(
        "Minimalna mediana (PLN/h)",
        0,
        200,
        20,
        5,
        help="Odrzuca darmowe staże i błędy danych wejściowych.",
    )
    max_salary = st.sidebar.slider(
        "Maksymalna mediana (PLN/h)",
        100,
        1000,
        1000,
        50,
        help="Domyślnie bez ucinania. Ucinanie po medianie płac obcina zmienną objaśnianą, co zaniża korelacje - używaj świadomie, np. do sprawdzenia wpływu skrajnych technologii.",
    )
else:
    min_salary = st.sidebar.slider(
        "Minimalna mediana (PLN)",
        0,
        20000,
        1000,
        500,
        help="Odrzuca darmowe staże i błędy danych wejściowych.",
    )
    max_salary = st.sidebar.slider(
        "Maksymalna mediana (PLN)",
        10000,
        100000,
        100000,
        1000,
        help="Domyślnie bez ucinania. Ucinanie po medianie płac obcina zmienną objaśnianą, co zaniża korelacje - używaj świadomie, np. do sprawdzenia wpływu skrajnych technologii.",
    )

# --- Data Retrieval and Filtering ---
with st.spinner("Szybkie filtrowanie danych..."):
    try:
        df_raw, df_exploded, niche_analysis = DatabaseHandler.get_level_market_data(
            typ_wynagrodzenia, tuple(poziomy)
        )
        if not niche_analysis.empty:
            df_niches = db._filter_viable_niches(niche_analysis, min_jobs, max_jobs)
        else:
            df_niches = pd.DataFrame()
    except Exception as e:
        st.error(f"Błąd: {e}")
        st.stop()

# Validate the retrieved dataset size before proceeding
if df_niches is None or len(df_niches) < 3:
    st.warning(
        "Zbyt mało danych do analizy (minimum to 3 technologie). Dostosuj suwaki w panelu bocznym."
    )
    st.stop()

correlation_data = df_niches.dropna(
    subset=["Liczba_Ofert", "Wzgledny_Wiek_Ogloszen", "Mediana_Zarobkow"]
).copy()
correlation_data = correlation_data[
    (correlation_data["Mediana_Zarobkow"] >= min_salary)
    & (correlation_data["Mediana_Zarobkow"] <= max_salary)
]

# Ensure we still have enough data points after applying salary filters
if len(correlation_data) < 3:
    st.warning(
        f"Po zastosowaniu filtrów płacowych pozostało tylko {len(correlation_data)} technologii. Rozszerz zakres."
    )
    st.stop()


# --- Helper Function for Labels ---
def fit_ols(x: pd.Series, y: pd.Series) -> dict:
    """
    Fit a simple OLS regression (y = intercept + slope * x) via statsmodels.

    Args:
        x (pd.Series): Independent variable.
        y (pd.Series): Dependent variable (salary).

    Returns:
        dict: r2, r2_adj, intercept, slope, slope_p (p-value of the slope),
            slope_ci (95% confidence interval tuple), and the full
            statsmodels summary as text.
    """
    model = sm.OLS(y, sm.add_constant(x)).fit()
    ci_low, ci_high = model.conf_int().iloc[1]
    return {
        "r2": model.rsquared,
        "r2_adj": model.rsquared_adj,
        "intercept": model.params.iloc[0],
        "slope": model.params.iloc[1],
        "slope_p": model.pvalues.iloc[1],
        "slope_ci": (ci_low, ci_high),
        "summary": str(model.summary()),
    }


# ==========================================
# DESCRIPTIVE STATISTICS
# ==========================================
st.markdown("---")
st.header("0. Statystyki Opisowe")
st.caption(
    f"Policzone na {len(correlation_data)} technologiach spełniających aktualne filtry w panelu "
    f"bocznym, z ofert na poziomach: **{levels_label(poziomy)}** ({len(df_raw)} ofert)."
)

desc_source = correlation_data[["Liczba_Ofert", "Mediana_Zarobkow", "Wzgledny_Wiek_Ogloszen"]]
desc_table = desc_source.agg(["mean", "median", "std", "min", "max"]).T
desc_table["skośność"] = desc_source.skew()
desc_table["kurtoza"] = desc_source.kurt()
desc_table.index = [
    "Liczba Ofert",
    f"Mediana Wynagrodzeń ({jednostka_label})",
    "Względny wiek ogłoszeń (0-100)",
]
desc_table.columns = [
    "Średnia",
    "Mediana",
    "Odch. std.",
    "Min",
    "Max",
    "Skośność",
    "Kurtoza",
]
st.dataframe(desc_table.round(2), width="stretch")

# ==========================================
# ANALYSIS 1: Number of Offers vs. Salary
# ==========================================
st.markdown("---")
st.info(
    "**Założenia testów:** obserwacjami są technologie, nie oferty. Jedna oferta zasila kilka "
    "technologii naraz, więc obserwacje nie są w pełni niezależne, a wartości p mogą być zbyt "
    "optymistyczne - traktuj wyniki na granicy istotności (p ≈ 0.01-0.05) ostrożnie. Wnioski "
    "dotyczą tylko technologii z przedziału liczby ofert ustawionego w panelu bocznym."
)

st.header("1. Liczba Ofert vs Wynagrodzenie")

# Calculate correlations
spearman_off, spearman_off_p = stats.spearmanr(
    correlation_data["Liczba_Ofert"], correlation_data["Mediana_Zarobkow"]
)
kendall_off, kendall_off_p = stats.kendalltau(
    correlation_data["Liczba_Ofert"], correlation_data["Mediana_Zarobkow"]
)

if spearman_off_p >= 0.05:
    h1_takeaway = (
        "Nie da się go odróżnić od przypadkowych wahań, więc **sama rzadkość technologii nie "
        "zapowiada wyższej pensji**. Więcej mówi konkretna technologia, poziom i forma umowy."
    )
elif spearman_off < 0:
    h1_takeaway = (
        "Rzadsze technologie płacą tu wyraźnie lepiej. To argument za szukaniem niszy, ale nie "
        "dowód, że to sama rzadkość podnosi płace."
    )
else:
    h1_takeaway = (
        "Lepiej płacą raczej technologie **popularne**, więc nisza sama w sobie nie daje premii "
        "płacowej."
    )
h1_corr = spearman_ci(correlation_data["Liczba_Ofert"], correlation_data["Mediana_Zarobkow"])
insight_box(
    f"Na poziomach **{levels_label(poziomy)}** związek między liczbą ofert a medianą płac jest "
    f"**{strength_label(spearman_off)}** (ρ = {spearman_off:.2f}, 95% CI od "
    f"{h1_corr.ci_low:.2f} do {h1_corr.ci_high:.2f}, "
    f"liczba technologii: {len(correlation_data)}). {h1_takeaway}"
)

col1, col2 = st.columns(2)
with col1:
    st.metric(
        "Korelacja Spearmana (ρ)",
        f"{spearman_off:.3f}",
        significance_label(spearman_off_p),
        help="Główny wskaźnik siły związku między liczbą ofert a płacą.",
    )
with col2:
    st.metric(
        "Korelacja Kendalla (τ)",
        f"{kendall_off:.3f}",
        significance_label(kendall_off_p),
        help="Test pomocniczy, często dokładniejszy dla małych próbek danych.",
    )

# Fit and display an OLS regression model
ols_off = fit_ols(correlation_data["Liczba_Ofert"], correlation_data["Mediana_Zarobkow"])
col1b, col2b, col3b = st.columns(3)
with col1b:
    st.metric(
        "R² modelu OLS",
        f"{ols_off['r2']:.3f}",
        help="Jaką część zmienności wynagrodzeń wyjaśnia liczba ofert.",
    )
with col2b:
    st.metric(
        "Nachylenie (β)",
        f"{ols_off['slope']:.2f} {jednostka_label}",
        significance_label(ols_off["slope_p"]),
        help="O ile zmienia się mediana wynagrodzeń przy wzroście liczby ofert o 1.",
    )
with col3b:
    st.metric(
        "95% przedział ufności dla β",
        f"[{ols_off['slope_ci'][0]:.2f}; {ols_off['slope_ci'][1]:.2f}]",
    )
st.caption(
    f"Model: Mediana Wynagrodzeń = {ols_off['intercept']:.1f} + {ols_off['slope']:.3f} × Liczba Ofert"
)
with st.expander("Pełne podsumowanie modelu OLS (statsmodels)"):
    st.code(ols_off["summary"])

# Render scatter plot with trendline
fig1 = px.scatter(
    correlation_data,
    x="Liczba_Ofert",
    y="Mediana_Zarobkow",
    hover_data={
        "Technologia_Pojedyncza": True,
        "Wzgledny_Wiek_Ogloszen": ":.1f",
        "Mediana_Zarobkow": ":.0f",
    },
    labels={
        "Liczba_Ofert": "Liczba Ofert na Rynku",
        "Mediana_Zarobkow": f"Mediana Wynagrodzeń ({jednostka_label})",
        "Technologia_Pojedyncza": "Technologia",
    },
    trendline="ols",
    title="Wizualizacja trendu: Podaż ofert a zarobki",
)
fig1.update_traces(marker=dict(size=10, opacity=0.7))
st.plotly_chart(fig1, width="stretch")

# Statistical interpretation display
if spearman_off_p < 0.05:
    if spearman_off < 0:
        st.success(
            "**Wniosek: dane są zgodne z hipotezą.** Korelacja jest ujemna i istotna: w badanej próbie mniej popularne technologie (nisze) mają wyższe mediany wynagrodzeń. To związek, nie dowód przyczyny."
        )
    else:
        st.warning(
            "**Wniosek: dane są niezgodne z hipotezą.** Korelacja jest dodatnia i istotna: w badanej próbie lepiej płacą technologie z większą liczbą ofert, odwrotnie niż zakłada błękitny ocean."
        )
else:
    st.info(
        "**Wniosek: brak dowodów na związek.** Obecne dane nie pokazują związku między tym, jak rzadka jest technologia, a tym, ile się w niej zarabia, którego nie dałoby się wytłumaczyć przypadkowymi wahaniami."
    )

# ==========================================
# ANALYSIS 2: Time on Market vs. Salary
# ==========================================
st.markdown("---")
st.header("2. Czas na Rynku vs Wynagrodzenie")
st.caption(
    "Czas na rynku mierzymy względnie: percentyl wieku ogłoszenia w obrębie jego portalu "
    "(50 = typowe ogłoszenie). Portale datują ogłoszenia różnie (NoFluffJobs i TheProtocol "
    "publikują je ponownie co ok. 30 dni, JustJoinIT trzyma pierwotną datę), więc surowe dni "
    "mierzyłyby głównie to, na jakim portalu ogłasza się dana technologia."
)

# Calculate correlations
spearman_time, spearman_time_p = stats.spearmanr(
    correlation_data["Wzgledny_Wiek_Ogloszen"], correlation_data["Mediana_Zarobkow"]
)
kendall_time, kendall_time_p = stats.kendalltau(
    correlation_data["Wzgledny_Wiek_Ogloszen"], correlation_data["Mediana_Zarobkow"]
)

if spearman_time_p >= 0.05:
    h2_takeaway = (
        "Nie da się go odróżnić od przypadkowych wahań: **to, że ogłoszenia z danej technologii "
        "wiszą dłużej, nie zapowiada wyższej pensji**."
    )
elif spearman_time > 0:
    h2_takeaway = (
        "Technologie z dłużej wiszącymi ogłoszeniami oferują tu wyższe płace. To zgodne z "
        "niedoborem kandydatów, ale długie ogłoszenie może też oznaczać wysokie wymagania."
    )
else:
    h2_takeaway = (
        "Technologie z dłużej wiszącymi ogłoszeniami oferują tu niższe płace, czyli dobrze "
        "płatne oferty zwykle szybciej znikają z rynku."
    )
h2_corr = spearman_ci(
    correlation_data["Wzgledny_Wiek_Ogloszen"], correlation_data["Mediana_Zarobkow"]
)
insight_box(
    f"Związek między tym, jak długo (względnie) wiszą ogłoszenia, a medianą płac jest "
    f"**{strength_label(spearman_time)}** (ρ = {spearman_time:.2f}, 95% CI od "
    f"{h2_corr.ci_low:.2f} do {h2_corr.ci_high:.2f}, "
    f"liczba technologii: {len(correlation_data)}). {h2_takeaway}"
)

col3, col4 = st.columns(2)
with col3:
    st.metric(
        "Korelacja Spearmana (ρ)",
        f"{spearman_time:.3f}",
        significance_label(spearman_time_p),
        help="Sprawdza, czy im dłużej (względnie) wiszą ogłoszenia, tym wyższa jest mediana płac.",
    )
with col4:
    st.metric("Korelacja Kendalla (τ)", f"{kendall_time:.3f}", significance_label(kendall_time_p))

# Fit and display an OLS regression model
ols_time = fit_ols(correlation_data["Wzgledny_Wiek_Ogloszen"], correlation_data["Mediana_Zarobkow"])
col3b, col4b, col5b = st.columns(3)
with col3b:
    st.metric(
        "R² modelu OLS",
        f"{ols_time['r2']:.3f}",
        help="Jaką część zmienności wynagrodzeń wyjaśnia względny wiek ogłoszeń.",
    )
with col4b:
    st.metric(
        "Nachylenie (β)",
        f"{ols_time['slope']:.2f} {jednostka_label}/pkt",
        significance_label(ols_time["slope_p"]),
        help="O ile zmienia się mediana wynagrodzeń przy wzroście względnego wieku o 1 punkt percentyla.",
    )
with col5b:
    st.metric(
        "95% przedział ufności dla β",
        f"[{ols_time['slope_ci'][0]:.2f}; {ols_time['slope_ci'][1]:.2f}]",
    )
st.caption(
    f"Model: Mediana Wynagrodzeń = {ols_time['intercept']:.1f} + "
    f"{ols_time['slope']:.3f} × Względny Wiek Ogłoszeń"
)
with st.expander("Pełne podsumowanie modelu OLS (statsmodels)"):
    st.code(ols_time["summary"])

# Render scatter plot with trendline
fig2 = px.scatter(
    correlation_data,
    x="Wzgledny_Wiek_Ogloszen",
    y="Mediana_Zarobkow",
    hover_data={"Technologia_Pojedyncza": True, "Liczba_Ofert": True, "Mediana_Zarobkow": ":.0f"},
    labels={
        "Wzgledny_Wiek_Ogloszen": "Względny wiek ogłoszeń (percentyl w portalu, 0-100)",
        "Mediana_Zarobkow": f"Mediana Wynagrodzeń ({jednostka_label})",
        "Technologia_Pojedyncza": "Technologia",
    },
    color_discrete_sequence=[pal.accent],
    trendline="ols",
    title="Wizualizacja trendu: Czas wakatu a zarobki",
)
fig2.update_traces(marker=dict(size=10, opacity=0.7))
st.plotly_chart(fig2, width="stretch")

# Statistical interpretation display
if spearman_time_p < 0.05:
    if spearman_time > 0:
        st.success(
            "**Wniosek: dane są zgodne z hipotezą.** Korelacja jest dodatnia i istotna: technologie, których ogłoszenia wiszą dłużej, mają wyższe mediany wynagrodzeń. To związek, nie dowód, że pracodawcy podnoszą stawki z powodu trudnej rekrutacji."
        )
    else:
        st.warning(
            "**Wniosek: dane są niezgodne z hipotezą.** Korelacja jest ujemna i istotna: technologie z wyższymi medianami mają ogłoszenia, które krócej wiszą na rynku."
        )
else:
    st.info(
        "**Wniosek: brak dowodów na związek.** Dane nie pokazują związku między względnym wiekiem ogłoszeń a wysokością wynagrodzeń, którego nie dałoby się wytłumaczyć przypadkowymi wahaniami."
    )


# ==========================================
# Helpers for the extended analyses below
# ==========================================
BORDERLINE_NOTE = (
    " Wynik jest blisko progu istotności: sprawdź w podsumowaniu (sekcja 6), czy przetrwa "
    "korektę na wielokrotne testowanie."
)


def borderline(p: float) -> str:
    """Return a caution note for p-values that are significant alone but close to 0.05."""
    return BORDERLINE_NOTE if 0.005 <= p < 0.05 else ""


def fmt_p(p: float) -> str:
    """Format a p-value for tables ('< 0.0001' instead of scientific notation)."""
    return "< 0.0001" if p < 0.0001 else f"{p:.4f}"


def fmt_corr(c: CorrResult | None) -> str:
    """Format a correlation as 'ρ [low; high]' (or '-' when it couldn't be computed)."""
    if c is None:
        return "-"
    return f"{c.rho:+.2f} [{c.ci_low:+.2f}; {c.ci_high:+.2f}]"


def fmt_effect(e: EffectResult | None) -> str:
    """Format a percentage pay effect with its confidence interval."""
    if e is None:
        return "-"
    return f"{e.pct:+.1f}% [{e.ci_low:+.1f}%; {e.ci_high:+.1f}%]"


def corr_block(
    c: CorrResult | None, subject: str, expected: int, texts: dict[str, str], unit: str
) -> None:
    """
    Render a correlation test: takeaway box, then rho / CI / n tiles.

    Args:
        c (CorrResult | None): Test result; None shows a "too little data" note.
        subject (str): What is correlated, e.g. "Związek między X a Y".
        expected (int): Sign the hypothesis predicts (+1 / -1).
        texts (dict[str, str]): Takeaways keyed "zgodne", "odwrotne" and "brak".
        unit (str): What one observation is, in the genitive plural ("technologii").
    """
    if c is None:
        st.info("Za mało danych przy obecnych filtrach, żeby policzyć tę korelację.")
        return
    if c.p >= 0.05:
        key = "brak"
    else:
        key = "zgodne" if (c.rho > 0) == (expected > 0) else "odwrotne"
    insight_box(
        f"{subject} jest **{strength_label(c.rho)}** (ρ = {c.rho:.2f}, 95% CI od {c.ci_low:.2f} "
        f"do {c.ci_high:.2f}, liczba {unit}: {c.n}). {texts[key]}{borderline(c.p)}"
    )
    m1, m2, m3 = st.columns(3)
    m1.metric("Korelacja Spearmana (ρ)", f"{c.rho:.3f}", significance_label(c.p))
    m2.metric("95% przedział ufności dla ρ", f"[{c.ci_low:.2f}; {c.ci_high:.2f}]")
    m3.metric(f"Liczba {unit} (n)", c.n)


def effect_block(
    e: EffectResult | None, feature: str, expected: int, texts: dict[str, str]
) -> None:
    """
    Render a regression pay effect: takeaway box, then effect / CI / n tiles.

    Args:
        e (EffectResult | None): Estimated effect; None shows a "too little data" note.
        feature (str): What the effect is of, e.g. "Oferty z Warszawy".
        expected (int): Sign the hypothesis predicts (+1 / -1, 0 = any difference).
        texts (dict[str, str]): Takeaways keyed "zgodne", "odwrotne" and "brak".
    """
    if e is None:
        st.info("Za mało ofert z widełkami przy obecnych filtrach, żeby oszacować ten efekt.")
        return
    if e.p >= 0.05:
        key = "brak"
    elif expected == 0 or (e.pct > 0) == (expected > 0):
        key = "zgodne"
    else:
        key = "odwrotne"
    direction = "więcej" if e.pct >= 0 else "mniej"
    insight_box(
        f"{feature} płacą średnio o **{abs(e.pct):.1f}% {direction}** niż porównywalne oferty "
        f"na tym samym poziomie i portalu (95% CI od {e.ci_low:+.1f}% do {e.ci_high:+.1f}%, "
        f"{e.n} ofert od {e.n_clusters} firm). {texts[key]}{borderline(e.p)}"
    )
    m1, m2, m3 = st.columns(3)
    m1.metric("Efekt na płacę", f"{e.pct:+.1f}%", significance_label(e.p))
    m2.metric("95% przedział ufności", f"[{e.ci_low:+.1f}%; {e.ci_high:+.1f}%]")
    m3.metric("Ofert / firm (n)", f"{e.n} / {e.n_clusters}")


def level_table(df: pd.DataFrame) -> pd.DataFrame:
    """Rename a `median_by_flag` table for display (levels in career order)."""
    order = [lvl for lvl in LEVEL_LABELS if lvl in set(df["Poziom"])]
    out = df.set_index("Poziom").reindex(order).reset_index()
    out["Poziom"] = out["Poziom"].map(LEVEL_LABELS)
    return out.rename(
        columns={
            "n_tak": "n (tak)",
            "Mediana_tak": f"Mediana (tak, {jednostka_label})",
            "n_nie": "n (nie)",
            "Mediana_nie": f"Mediana (nie, {jednostka_label})",
            "Roznica_pct": "Różnica median (%)",
        }
    ).round(1)


EFFECT_METHOD = (
    "Jak liczymy: regresja logarytmu środka widełek na badaną cechę z kontrolą poziomu "
    "doświadczenia i portalu. Błędy standardowe są grupowane po firmie, bo oferty jednej firmy "
    "nie są niezależne."
)
RAW_MEDIANS_NOTE = " Tabela niżej pokazuje surowe mediany, bez kontroli portalu."
LEVEL_COLORS = {
    "Trainee": pal.neutral,
    "Junior": pal.categorical[0],
    "Mid": pal.categorical[1],
    "Senior": pal.categorical[2],
}

_, df_exploded_all, _ = DatabaseHandler.get_cached_market_data(typ_wynagrodzenia)


def select_niches(metrics: pd.DataFrame) -> pd.DataFrame:
    """Apply this page's sidebar niche and salary filters to per-technology metrics."""
    viable = db._filter_viable_niches(metrics, min_jobs, max_jobs).dropna(
        subset=["Liczba_Ofert", "Wzgledny_Wiek_Ogloszen", "Mediana_Zarobkow"]
    )
    return viable[viable["Mediana_Zarobkow"].between(min_salary, max_salary)]


summary_rows: list[HypothesisRow] = [
    HypothesisRow(
        "H1",
        "Rzadsze technologie płacą więcej",
        -1,
        h1_corr.rho,
        fmt_corr(h1_corr),
        h1_corr.n,
        "technologii",
        h1_corr.p,
    ),
    HypothesisRow(
        "H2",
        "Technologie z dłużej wiszącymi ogłoszeniami płacą więcej",
        1,
        h2_corr.rho,
        fmt_corr(h2_corr),
        h2_corr.n,
        "technologii",
        h2_corr.p,
    ),
]


def add_corr_row(code: str, question: str, expected: int, c: CorrResult | None, unit: str) -> None:
    """Append a correlation-based hypothesis to the summary (skipped if not computable)."""
    if c is not None:
        summary_rows.append(
            HypothesisRow(code, question, expected, c.rho, fmt_corr(c), c.n, unit, c.p)
        )


def add_effect_row(code: str, question: str, expected: int, e: EffectResult | None) -> None:
    """Append a regression-based hypothesis to the summary (skipped if not computable)."""
    if e is not None:
        summary_rows.append(
            HypothesisRow(code, question, expected, e.pct, fmt_effect(e), e.n, "ofert", e.p)
        )


# ==========================================
# ANALYSIS 3: Per-level check (Simpson's paradox)
# ==========================================
st.markdown("---")
st.header("3. Czy wynik zależy od poziomu doświadczenia?")
st.caption(
    "Gdy wybrano kilka poziomów, mediana technologii zależy też od tego, ilu w niej seniorów. "
    "Liczymy więc H1 i H2 osobno dla każdego poziomu. Jeśli wyniki osobno różnią się od "
    "łącznego, łączny wynik jest złudzeniem wynikającym z mieszania poziomów (paradoks Simpsona). "
    "W nawiasach 95% przedział ufności dla ρ."
)
if len(poziomy) < 2:
    st.info("Wybierz w panelu bocznym co najmniej dwa poziomy, żeby porównać je ze sobą.")
else:
    by_level = per_level_correlations(df_exploded_all, poziomy, select_niches)
    st.dataframe(
        pd.DataFrame(
            {
                "Poziom": by_level["Poziom"].map(LEVEL_LABELS),
                "Liczba technologii": by_level["n"],
                "H1: liczba ofert a płaca, ρ [95% CI]": by_level["H1"].map(fmt_corr),
                "H1: p": by_level["H1"].map(lambda c: fmt_p(c.p) if c else "-"),
                "H2: wiek ogłoszeń a płaca, ρ [95% CI]": by_level["H2"].map(fmt_corr),
                "H2: p": by_level["H2"].map(lambda c: fmt_p(c.p) if c else "-"),
            }
        ),
        width="stretch",
        hide_index=True,
    )

    def significant_levels(col: str, sign: int) -> list[str]:
        """Levels where hypothesis `col` is significant with the given sign of rho."""
        return [
            LEVEL_LABELS[row.Poziom]
            for row in by_level.itertuples()
            if getattr(row, col)
            and getattr(row, col).p < 0.05
            and np.sign(getattr(row, col).rho) == sign
        ]

    notes = []
    h1_pos, h1_neg = significant_levels("H1", 1), significant_levels("H1", -1)
    if not h1_pos and not h1_neg:
        notes.append(
            "**H1:** na żadnym poziomie liczba ofert technologii nie wiąże się istotnie z płacą, "
            "więc wniosek z sekcji 1 nie wynika z mieszania poziomów."
        )
    else:
        notes.append(
            f"**H1:** istotny związek liczby ofert z płacą jest dodatni na poziomach: "
            f"{', '.join(h1_pos) or 'żadnym'}, ujemny na: {', '.join(h1_neg) or 'żadnym'}."
        )
    h2_pos, h2_neg = significant_levels("H2", 1), significant_levels("H2", -1)
    if h2_pos and h2_neg:
        notes.append(
            f"**H2 zmienia znak:** dłużej wiszące ogłoszenia wiążą się z wyższą płacą na poziomie "
            f"**{', '.join(h2_pos)}**, a z niższą na poziomie **{', '.join(h2_neg)}**. To dwa "
            "znane mechanizmy długiego wakatu. Ogłoszenie wisi, bo brakuje kandydatów (wtedy "
            "pracodawcy płacą więcej), albo dlatego, że stawka jest poniżej rynku (wtedy płaca "
            "jest niższa). Na różnych poziomach przeważa inny mechanizm, więc łączny wynik "
            "z sekcji 2 je uśrednia."
        )
    elif h2_pos or h2_neg:
        direction = "wyższą" if h2_pos else "niższą"
        notes.append(
            f"**H2:** dłużej wiszące ogłoszenia wiążą się z {direction} płacą na poziomie "
            f"{', '.join(h2_pos or h2_neg)}; na pozostałych związek jest nieistotny."
        )
    else:
        notes.append("**H2:** na żadnym poziomie związek nie jest istotny.")
    insight_box("\n\n".join(notes))

# ==========================================
# ANALYSIS 4: Correlation matrix of technology traits
# ==========================================
st.markdown("---")
st.header("4. Mapa zależności między cechami technologii")
niches_w, h9_corr = range_width_vs_rarity(df_raw, df_exploded, correlation_data)
matrix = spearman_matrix(niches_w)
if matrix.empty:
    st.info("Za mało zmiennych do zbudowania macierzy korelacji.")
else:
    # Lower triangle only: each pair once, no trivial diagonal.
    lower = matrix.where(np.tril(np.ones(matrix.shape, dtype=bool), k=-1)).iloc[1:, :-1]
    pairs = lower.stack()
    strongest = pairs.abs().idxmax()
    insight_box(
        f"Najsilniej powiązane są **{strongest[0].lower()}** i **{strongest[1].lower()}** "
        f"(ρ = {pairs[strongest]:.2f}). Kolor pokazuje kierunek: niebieski to „rosną razem”, "
        "czerwony to „gdy jedno rośnie, drugie maleje”, szary to brak związku. Mapa pokazuje "
        "zależności, a nie przyczyny."
    )
    fig_m = px.imshow(
        lower,
        text_auto=".2f",
        zmin=-1,
        zmax=1,
        aspect="auto",
        color_continuous_scale=[
            (0.0, pal.diverging[0]),
            (0.5, pal.diverging[1]),
            (1.0, pal.diverging[2]),
        ],
        labels={"color": "ρ"},
    )
    fig_m.update_traces(hovertemplate="%{y} i %{x}<br>ρ = %{z:.2f}<extra></extra>")
    fig_m.update_xaxes(side="bottom", showgrid=False)
    fig_m.update_yaxes(showgrid=False)
    st.plotly_chart(fig_m, width="stretch")
    st.caption(
        f"Korelacje Spearmana między cechami {len(niches_w)} technologii z sekcji 1. "
        "Szerokość widełek to mediana (górna − dolna) / środek widełek, w %."
    )

# ==========================================
# ANALYSIS 5: Additional hypotheses H3-H9
# ==========================================
st.markdown("---")
st.header("5. Dodatkowe hipotezy")
st.markdown(
    "Osiem kolejnych pytań o rynek. Pytania o **technologie** testujemy korelacją Spearmana "
    "(jedna obserwacja = jedna technologia), a pytania o **pojedyncze oferty** regresją z kontrolą "
    "poziomu i portalu (jedna obserwacja = jedna oferta). Każdy wynik ma 95% przedział ufności: "
    "zakres wiarygodnych wartości efektu. Werdykty w zakładkach dotyczą pojedynczego testu, a "
    "podsumowanie w sekcji 6 uwzględnia korektę na to, że testujemy wiele hipotez naraz."
)
offers = offer_features(df_raw, df_exploded)
tabs = st.tabs(
    [
        "H3: otwartość na juniorów",
        "H4: liczba technologii",
        "H5: rzadkość a rekrutacja",
        "H6: duzi rekruterzy",
        "H7: Warszawa",
        "H8: premia B2B",
        "H9: szerokość widełek",
        "H10: widełki a płaca",
    ]
)

with tabs[0]:
    st.markdown(
        "**H3: Technologie otwarte na juniorów płacą juniorom mniej.** Łatwe wejście może "
        "oznaczać tłok kandydatów i niższe stawki. Liczone zawsze dla poziomu Junior, niezależnie "
        "od wyboru w panelu bocznym."
    )
    h3_df, h3 = openness_vs_junior_pay(df_exploded_all)
    corr_block(
        h3,
        "Związek między udziałem ofert juniorskich w technologii a medianą płacy juniora",
        -1,
        {
            "zgodne": "Im bardziej technologia otwarta na juniorów, tym niższa płaca juniora. "
            "Łatwiejsze wejście ma swoją cenę.",
            "odwrotne": "Technologie otwarte na juniorów płacą im **więcej**, więc łatwe wejście "
            "nie oznacza tu niższej płacy.",
            "brak": "Otwartość technologii na juniorów nie zapowiada ani niższej, ani wyższej "
            "płacy juniora. Wybierając technologię, można kierować się otwartością bez obawy o "
            "stawkę.",
        },
        "technologii",
    )
    add_corr_row(
        "H3", "Technologie otwarte na juniorów płacą juniorom mniej", -1, h3, "technologii"
    )
    if not h3_df.empty:
        fig = px.scatter(
            h3_df,
            x="Udzial_Ofert_Poziomu",
            y="Mediana_Zarobkow",
            hover_name="Technologia_Pojedyncza",
            hover_data={"Liczba_Ofert_Z_Widelkami": True, "Liczba_Ofert_Wszystkie": True},
            labels={
                "Udzial_Ofert_Poziomu": "Udział ofert juniorskich w ofertach technologii (%)",
                "Mediana_Zarobkow": f"Mediana płacy juniora ({jednostka_label})",
                "Liczba_Ofert_Z_Widelkami": "n z widełkami (junior)",
                "Liczba_Ofert_Wszystkie": "Ofert ogółem",
            },
            color_discrete_sequence=[pal.accent],
        )
        fig.update_traces(marker=dict(size=10, opacity=0.7))
        st.plotly_chart(fig, width="stretch")
    st.caption(
        "Technologie z co najmniej 20 ofertami ogółem i co najmniej 5 juniorskimi ofertami z "
        "widełkami."
    )

with tabs[1]:
    st.markdown(
        "**H4: Oferty wymagające więcej technologii płacą więcej.** Szerszy stos to zwykle "
        "bardziej samodzielna rola. Test na poziomie oferty omija problem korelacji liczonej na "
        "całych technologiach."
    )
    h4, h4_levels, h4_chart = stack_breadth(offers)
    effect_block(
        h4,
        "Oferty z jedną technologią więcej w wymaganiach",
        1,
        {
            "zgodne": "Szerszy zakres wymagań idzie w parze z wyższą stawką: każda dodatkowa "
            "technologia to średnio taki przyrost płacy.",
            "odwrotne": "Dłuższa lista wymagań idzie w parze z **niższą** stawką. Długie listy "
            "tagów mogą oznaczać ogłoszenia mniej precyzyjne, a nie trudniejsze role.",
            "brak": "Długość listy wymaganych technologii nie zapowiada wyższej płacy.",
        },
    )
    add_effect_row("H4", "Oferty wymagające więcej technologii płacą więcej", 1, h4)
    st.caption(
        EFFECT_METHOD
        + f" Oferty z więcej niż {MAX_TECH_COUNT} tagami liczymy jako {MAX_TECH_COUNT}."
    )
    if not h4_chart.empty:
        h4_chart = h4_chart.assign(Poziom=h4_chart["Poziom"].map(LEVEL_LABELS))
        fig = px.line(
            h4_chart,
            x="Liczba_Technologii",
            y="Mediana",
            color="Poziom",
            markers=True,
            hover_data={"n": True},
            category_orders={"Poziom": [v for v in LEVEL_LABELS.values()]},
            color_discrete_map=LEVEL_COLORS,
            labels={
                "Liczba_Technologii": "Liczba technologii w ofercie",
                "Mediana": f"Mediana środka widełek ({jednostka_label})",
            },
        )
        fig.update_traces(line=dict(width=2), marker=dict(size=8))
        # One level -> one series: the axis title names it, a legend box adds nothing.
        fig.update_layout(showlegend=h4_chart["Poziom"].nunique() > 1)
        st.plotly_chart(fig, width="stretch")
        st.caption(f"Punkty z co najmniej {MIN_GROUP_N} ofertami.")
    if not h4_levels.empty:
        st.dataframe(
            pd.DataFrame(
                {
                    "Poziom": h4_levels["Poziom"].map(LEVEL_LABELS),
                    "Spearman ρ [95% CI]": h4_levels["corr"].map(fmt_corr),
                    "n ofert": h4_levels["corr"].map(lambda c: c.n if c else 0),
                    "p": h4_levels["corr"].map(lambda c: fmt_p(c.p) if c else "-"),
                }
            ),
            width="stretch",
            hide_index=True,
        )

with tabs[2]:
    st.markdown(
        "**H5: Rzadkie technologie trudniej obsadzić.** To samo założenie błękitnego oceanu: "
        "mało ofert, ale ogłoszenia wiszą dłużej, bo brakuje kandydatów."
    )
    h5 = rarity_vs_hiring_difficulty(correlation_data)
    corr_block(
        h5,
        "Związek między liczbą ofert technologii a względnym wiekiem jej ogłoszeń",
        -1,
        {
            "zgodne": "Rzadsze technologie mają dłużej wiszące ogłoszenia, co jest zgodne z "
            "niedoborem kandydatów w niszach.",
            "odwrotne": "To **popularne** technologie mają dłużej wiszące ogłoszenia, czyli "
            "trudniej obsadzić stanowiska z głównego nurtu.",
            "brak": "Rzadkość technologii nie zapowiada trudniejszej rekrutacji. Nisze nie są "
            "systematycznie trudniejsze do obsadzenia.",
        },
        "technologii",
    )
    add_corr_row("H5", "Rzadkie technologie trudniej obsadzić", -1, h5, "technologii")
    fig = px.scatter(
        correlation_data,
        x="Liczba_Ofert",
        y="Wzgledny_Wiek_Ogloszen",
        hover_name="Technologia_Pojedyncza",
        log_x=True,
        labels={
            "Liczba_Ofert": "Liczba ofert (skala log)",
            "Wzgledny_Wiek_Ogloszen": "Względny wiek ogłoszeń (0-100, wyżej = dłużej wiszą)",
        },
        color_discrete_sequence=[pal.accent],
    )
    fig.update_traces(marker=dict(size=10, opacity=0.7))
    fig.add_hline(y=50, line_dash="dash", line_color="grey")
    st.plotly_chart(fig, width="stretch")

with tabs[3]:
    recruiters = top_recruiters(df_all)
    st.markdown(
        "**H6: Więksi pracodawcy płacą więcej.** W ekonomii pracy to znana „premia za wielkość "
        "firmy”. Wielkość mierzymy liczbą ofert firmy na rynku (skala rekrutacji, nie liczba "
        "pracowników). Na rynku dominują firmy outsourcingowe i body leasingowe, więc dla firmy to "
        "też pytanie, z kim konkuruje o kandydatów."
    )
    h6, h6_table = employer_size_effect(offers, df_all, recruiters)
    effect_block(
        h6,
        "Oferty firmy o dwa razy większej liczbie ogłoszeń",
        1,
        {
            "zgodne": "Większe firmy płacą więcej, więc mniejsza firma musi nadrabiać innymi "
            "argumentami (projekt, elastyczność, stabilność).",
            "odwrotne": "Większe firmy płacą **mniej**, więc mniejsze mogą wygrywać kandydatów "
            "stawką.",
            "brak": "Wielkość firmy nie przekłada się wyraźnie na stawki: duzi rekruterzy płacą "
            "podobnie do reszty rynku.",
        },
    )
    add_effect_row("H6", "Więksi pracodawcy płacą więcej", 1, h6)
    st.caption(
        EFFECT_METHOD
        + " Wielkość firmy wchodzi jako log₂ liczby ofert, więc efekt dotyczy podwojenia "
        f"wielkości. Tabela niżej porównuje surowe mediany {TOP_RECRUITERS} największych "
        "rekruterów (tak) z resztą rynku (nie)."
    )
    if not h6_table.empty:
        st.dataframe(level_table(h6_table), width="stretch", hide_index=True)
    with st.expander("Lista największych rekruterów"):
        st.markdown(", ".join(recruiters) if recruiters else "-")

with tabs[4]:
    st.markdown(
        "**H7: Oferty z Warszawy płacą więcej niż w reszcie kraju.** Warszawa to ok. 43% ofert. "
        "Lokalizacja to pierwsze miasto z ogłoszenia, a praca zdalna rzadko jest oznaczana."
    )
    h7, h7_table = warsaw_effect(offers)
    effect_block(
        h7,
        "Oferty z Warszawy",
        1,
        {
            "zgodne": "Lokalizacja w Warszawie wiąże się z wyższą stawką, także przy tym samym "
            "poziomie i portalu.",
            "odwrotne": "Warszawskie oferty płacą **mniej** niż porównywalne z innych miast.",
            "brak": "Przy tym samym poziomie i portalu Warszawa nie płaci wyraźnie więcej niż "
            "reszta kraju.",
        },
    )
    add_effect_row("H7", "Oferty z Warszawy płacą więcej", 1, h7)
    st.caption(EFFECT_METHOD + RAW_MEDIANS_NOTE)
    if not h7_table.empty:
        st.dataframe(level_table(h7_table), width="stretch", hide_index=True)

    st.markdown("**Czy premia warszawska zależy od formy zatrudnienia?**")
    by_type = []
    for typ in SALARY_TYPE_COLUMNS:
        raw_t, ex_t, _ = DatabaseHandler.get_level_market_data(typ, tuple(poziomy))
        eff = warsaw_effect(offer_features(raw_t, ex_t))[0] if not raw_t.empty else None
        by_type.append((typ, eff))
    st.dataframe(
        pd.DataFrame(
            {
                "Forma zatrudnienia": [t for t, _ in by_type],
                "Premia Warszawy [95% CI]": [fmt_effect(e) for _, e in by_type],
                "p": [fmt_p(e.p) if e else "-" for _, e in by_type],
                "Ofert": [e.n if e else 0 for _, e in by_type],
            }
        ),
        width="stretch",
        hide_index=True,
    )
    with_premium = [t for t, e in by_type if e and e.p < 0.05 and e.pct > 0]
    without = [t for t, e in by_type if e and e.p >= 0.05]
    if with_premium and without:
        insight_box(
            f"Warszawa płaci więcej przy: **{', '.join(with_premium)}**, ale nie przy: "
            f"**{', '.join(without)}**. To zgodne z tym, że etat to lokalny rynek pracy (koszty "
            "życia, konkurencja lokalnych pracodawców), a kontrakty B2B i stawki godzinowe "
            "częściej dotyczą pracy zdalnej dla firm z całego kraju, gdzie lokalizacja mniej "
            "znaczy. Firma spoza Warszawy, która zatrudnia na B2B, nie musi więc dopłacać do "
            "stawek warszawskich."
        )

with tabs[5]:
    st.markdown(
        "**H8: Premia za B2B rośnie z poziomem doświadczenia.** Porównujemy tylko oferty, które "
        "podają oba warianty, więc to stosunek dwóch stawek za tę samą pracę. Pomijamy oferty z "
        "**identycznymi kwotami** dla UoP i B2B: to zwykle jedne widełki wpisane dwa razy, a nie "
        "przemyślana stawka B2B. Liczone dla poziomów Junior, Mid i Senior, niezależnie od "
        "filtrów w panelu bocznym."
    )
    h8_table, h8 = b2b_premium_by_level(df_all)
    corr_block(
        h8,
        "Związek między poziomem doświadczenia a stosunkiem B2B netto do UoP brutto",
        1,
        {
            "zgodne": "Im wyższy poziom, tym większa różnica między B2B a UoP w tej samej "
            "ofercie. Dla seniora przejście na B2B jest finansowo bardziej znaczące niż dla "
            "juniora.",
            "odwrotne": "Premia za B2B **maleje** z poziomem doświadczenia.",
            "brak": "Premia za B2B jest podobna na każdym poziomie.",
        },
        "ofert",
    )
    add_corr_row("H8", "Premia za B2B rośnie z poziomem", 1, h8, "ofert")
    plot = h8_table[h8_table["n"] > 0].assign(Poziom=lambda d: d["Poziom"].map(LEVEL_LABELS))
    if not plot.empty:
        fig = px.scatter(
            plot,
            x="Poziom",
            y="Mediana_Stosunku",
            error_y=plot["ci_high"] - plot["Mediana_Stosunku"],
            error_y_minus=plot["Mediana_Stosunku"] - plot["ci_low"],
            hover_data={"n": True, "Identyczne_pct": ":.0f"},
            labels={
                "Mediana_Stosunku": "Mediana stosunku B2B netto / UoP brutto",
                "Identyczne_pct": "Pominięte: identyczne kwoty (%)",
            },
            color_discrete_sequence=[pal.accent],
        )
        fig.update_traces(marker=dict(size=12))
        fig.add_hline(y=1, line_dash="dash", line_color="grey")
        st.plotly_chart(fig, width="stretch")
        st.caption(
            "Punkt = mediana, wąsy = 95% przedział ufności (bootstrap). Stosunek 1,20 oznacza, "
            "że B2B netto jest o 20% wyższe niż UoP brutto. Nie jest to czysty zysk: B2B netto "
            "to kwota przed ZUS i podatkiem, bez płatnego urlopu."
        )
        identical = ", ".join(
            f"{LEVEL_LABELS[r.Poziom]} {r.Identyczne_pct:.0f}%"
            for r in h8_table.itertuples()
            if pd.notna(r.Identyczne_pct)
        )
        st.caption(f"Odsetek ofert z identycznymi kwotami UoP i B2B (pominiętych): {identical}.")

with tabs[6]:
    st.markdown(
        "**H9: Rzadkie technologie mają szersze widełki.** Szerokie widełki to więcej miejsca "
        "na negocjacje. Szerokość = (górna − dolna) / środek widełek."
    )
    corr_block(
        h9_corr,
        "Związek między liczbą ofert technologii a szerokością jej widełek",
        -1,
        {
            "zgodne": "W niszach widełki są szersze, czyli pracodawcy są mniej pewni stawki. To "
            "argument, żeby w niszy negocjować śmielej.",
            "odwrotne": "To **popularne** technologie mają szersze widełki.",
            "brak": "Rzadkość technologii nie wiąże się z szerokością widełek.",
        },
        "technologii",
    )
    add_corr_row("H9", "Rzadkie technologie mają szersze widełki", -1, h9_corr, "technologii")
    width_plot = niches_w.dropna(subset=["Szerokosc_Widelek"])
    if not width_plot.empty:
        fig = px.scatter(
            width_plot,
            x="Liczba_Ofert",
            y="Szerokosc_Widelek",
            hover_name="Technologia_Pojedyncza",
            log_x=True,
            labels={
                "Liczba_Ofert": "Liczba ofert (skala log)",
                "Szerokosc_Widelek": "Mediana szerokości widełek (% środka)",
            },
            color_discrete_sequence=[pal.accent],
        )
        fig.update_traces(marker=dict(size=10, opacity=0.7))
        st.plotly_chart(fig, width="stretch")

with tabs[7]:
    st.markdown(
        "**H10: Lepiej płatne technologie rzadziej podają widełki.** To pytanie o jakość samych "
        "danych. Jeśli firmy płacące najwięcej częściej ukrywają stawki, to mediany najlepiej "
        "płatnych technologii opierają się na mniej reprezentatywnej części ofert (błąd doboru). "
        "Ekonomicznie: ukrywanie stawki wzmacnia pozycję negocjacyjną pracodawcy."
    )
    h10 = transparency_vs_pay(correlation_data)
    corr_block(
        h10,
        "Związek między odsetkiem ofert z widełkami a medianą płac technologii",
        -1,
        {
            "zgodne": "Im lepiej płatna technologia, tym rzadziej jej ogłoszenia podają widełki. "
            "Mediany dla najlepiej płatnych technologii mogą więc być mniej pewne, niż wskazuje "
            "samo n.",
            "odwrotne": "Lepiej płatne technologie **częściej** podają widełki: wysoka stawka "
            "jest argumentem, którym firmy chętnie się chwalą.",
            "brak": "Odsetek ofert z widełkami nie zależy wyraźnie od poziomu płac, więc "
            "selekcja ofert jawnych nie wypacza mocno porównań między technologiami.",
        },
        "technologii",
    )
    add_corr_row("H10", "Lepiej płatne technologie rzadziej podają widełki", -1, h10, "technologii")
    fig = px.scatter(
        correlation_data,
        x="Procent_Ofert_Z_Widelkami",
        y="Mediana_Zarobkow",
        hover_name="Technologia_Pojedyncza",
        hover_data={"Liczba_Ofert_Z_Widelkami": True},
        labels={
            "Procent_Ofert_Z_Widelkami": "Odsetek ofert z widełkami (%)",
            "Mediana_Zarobkow": f"Mediana płac ({jednostka_label})",
            "Liczba_Ofert_Z_Widelkami": "n z widełkami",
        },
        color_discrete_sequence=[pal.accent],
    )
    fig.update_traces(marker=dict(size=10, opacity=0.7))
    st.plotly_chart(fig, width="stretch")

# ==========================================
# ANALYSIS 6: Summary with a multiple-testing correction
# ==========================================
st.markdown("---")
st.header("6. Podsumowanie wszystkich hipotez")
summary = summarize(summary_rows)
supported = summary.loc[summary["Werdykt"] == "dane zgodne z hipotezą", "Hipoteza"].tolist()
opposite = summary.loc[summary["Werdykt"] == "efekt odwrotny do hipotezy", "Hipoteza"].tolist()
insight_box(
    f"Z {len(summary)} sprawdzonych hipotez dane są zgodne z: "
    f"**{', '.join(supported) if supported else 'żadną'}**"
    + (f"; efekt odwrotny do zakładanego: **{', '.join(opposite)}**" if opposite else "")
    + ". Werdykt uwzględnia korektę na wielokrotne testowanie, więc pojedynczy „szczęśliwy” "
    "wynik nie wystarczy."
)
st.dataframe(
    summary.style.format({"p": fmt_p, "p (Holm)": fmt_p}),
    width="stretch",
    hide_index=True,
    column_config={
        "Hipoteza": st.column_config.TextColumn(width="small"),
        "Pytanie": st.column_config.TextColumn(width="large"),
        "Werdykt": st.column_config.TextColumn(width="medium"),
    },
)
st.caption(
    "Im więcej hipotez testujemy, tym łatwiej o fałszywie istotny wynik. Korekta Holma podnosi "
    "wartości p tak, żeby szansa choćby jednego fałszywego alarmu w całej rodzinie hipotez "
    "nie przekraczała 5%. Werdykt opiera się na kolumnie „p (Holm)”. Efekt: ρ dla korelacji, "
    "% różnicy płac dla regresji."
)
