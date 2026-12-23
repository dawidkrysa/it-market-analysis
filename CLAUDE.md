# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Streamlit multi-page web app (Python 3.13) for Polish IT job-market analysis: scrapes job postings from JustJoin.it, NoFluffJobs, and TheProtocol.it, stores them in PostgreSQL via SQLAlchemy, and serves views for candidates ("blue ocean" niche radar, statistical verification with correlations/OLS, ROI calculator) and for employers (`pages/6_Dla_Firm.py`: salary benchmark, hiring difficulty, competition, job-ad hints). Pages are registered explicitly in `app.py` via `st.navigation` (not the `pages/` auto-discovery). See `README.md` for background.

**Goal and scope** (decided with the user, recorded in `docs/specs/README.md`): semester project + portfolio piece. The core problem is juniors not finding work, and this semester's scope is widened to mid/senior. Candidates and employers are equally important audiences. **Status: completed.** The project was defended in December 2026 and is no longer actively developed; `main` is the final version and the demo stays online. The defence materials (reports, slides, notes) were deliberately removed from the working copy, so README + `docs/specs/` are the only project docs. Any further work is an extension: specify it as a small `docs/specs/SPEC-NN-*.md` file and keep README/specs in sync with behaviour changes.

## Deployment (production)

The public demo runs on free tiers, on purpose: **Streamlit Community Cloud** (deploys `main`, secrets `DATABASE_URL` with Neon `-pooler` host and `ADMIN_KEY`), **Neon** Postgres, and **GitHub Actions** cron (`.github/workflows/scrape.yml` → `python -m scrapers.run_once`). The cron sets `SCRAPE_SOURCES=justjoinit,nofluffjobs`: TheProtocol.it gets a Cloudflare challenge (403) from every datacenter IP (headers and `curl_cffi` TLS impersonation don't help), so it is scraped by hand from a home machine with `notebooks/scrape_theprotocol_to_neon.ipynb` (reads `NEON_DATABASE_URL` from `.env`, calls `run_scrape_job("local", ..., sources=["theprotocolit"], db=...)`; see `docs/specs/SPEC-07`). It must run at least every ~3 weeks, or the 30-day retention prunes those offers; since the project closed it is no longer run regularly, so TheProtocol data is expected to expire (the app then shows the other two portals). The `scraper-scheduler` service exists only in Docker Compose. Railway was tried and dropped. Both the app and Neon cold-start after idling, and the team wakes the demo manually before presenting.

## Running the app locally

Locally everything runs through Docker Compose; there is no bare `streamlit run` workflow documented.

```bash
docker-compose up --build                               # standard run (app + db + scraper-scheduler)
docker-compose -f docker-compose.dev.yml up --build      # dev profile: hot-reload, DEBUG_MODE=true
docker-compose exec streamlit-app /bin/bash               # shell into the app container
docker-compose exec db psql -U $POSTGRES_USER -d $POSTGRES_DB   # psql shell
docker-compose exec streamlit-app python -c "from scrapers.scrape_job import run_scrape_job; print(run_scrape_job('manual', 'junior,mid,senior'))"  # manual scrape
docker-compose logs -f scraper-scheduler                  # periodic scraper (scrapers/scheduler.py)
```

Scraping always goes through `scrapers/scrape_job.run_scrape_job()`: it records the run in `scrape_runs` and takes a Postgres advisory lock, so the admin button and the `scraper-scheduler` service never scrape concurrently. Interval/levels come from `SCRAPE_INTERVAL_HOURS` / `SCRAPE_LEVELS` (`0` disables). Code changes in `scrapers/` or `utils/` need a container restart (`docker restart <container>`) — Streamlit's reload doesn't re-import them, and the scheduler is a plain long-running process. Page files under `pages/` are picked up on rerun.

`requirements.txt` is unpinned, so a rebuild can pull newer libraries (e.g. SQLAlchemy 2.1 changed the default Postgres driver — `DatabaseHandler` pins `postgresql+psycopg2` for that reason).

Config comes from `.env` (copy from `.env.example`), loaded via `config/settings.py`. Required vars: `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_HOST`, `POSTGRES_PORT`, `STREAMLIT_PORT`, `ADMIN_KEY`; optional `SCRAPE_INTERVAL_HOURS`, `SCRAPE_LEVELS`.

## Schema changes: no migrations

There is no Alembic. `DatabaseHandler.create_tables()` (`Base.metadata.create_all`) only creates missing tables — it never alters existing ones. After changing a model's columns, apply an `ALTER TABLE` to the existing DB by hand (via the psql shell above), or the ORM will fail on insert.

## Lint and verification

- Lint/format with ruff (`ruff.toml`, line length 100; dev dependency in `requirements-dev.txt`). A PostToolUse hook (`.claude/hooks/ruff_format.py`) runs `ruff check --fix` + `ruff format` on every edited `.py` file — so an import added before its first usage gets removed as unused (F401). Add the usage first, or import and use it in the same edit. Many pre-existing long lines (E501) remain; don't mass-fix them unasked.
- There are no unit tests. Verify pages headlessly with Streamlit's `AppTest` inside the app container, e.g. `docker exec radarmikro-nisz-streamlit-app-1 python -c "from streamlit.testing.v1 import AppTest; at=AppTest.from_file('pages/2_Konkurencja.py', default_timeout=180); at.run(); print(at.exception)"`. Sidebar widgets are reachable as `at.sidebar.selectbox[i]` / `at.sidebar.slider[i]`; selectboxes with `format_func` need `select_index`, not `set_value`.

## Data model and analysis conventions

These encode fixes for real data problems — keep them when touching scrapers or analysis code.

- **Salaries are split by contract form**: `wynagrodzenie_uop_*` (gross monthly), `wynagrodzenie_b2b_*` (net monthly), `wynagrodzenie_godzinowe_*` (hourly, any contract form). Never mix them: analyses pick one via `SALARY_TYPE_COLUMNS` / the "Typ wynagrodzenia" selector, and `_prepare_salary_data` resolves the generic `Wynagrodzenie Od/Do` + `Srednia_Kwota` (range midpoint) for the chosen type. Only PLN amounts are kept. Implausible values (posting errors, e.g. hourly rates entered as monthly) are dropped via `PLAUSIBLE_SALARY_RANGE`.
- **Portal quirks the scrapers handle**: JustJoinIT needs cursor pagination (`from`) and repeated `experienceLevels` params; its `publishedAt` is the latest "bump" while the original date is the earlier `lastPublishedAt`; day/year rates use the API's monthly-equivalent `from`/`to`. NoFluffJobs needs a browser User-Agent (403 otherwise) and exposes no hourly rates. Every source stores **one row per offer** (first location only), not one per city.
- **Ad age is not comparable across portals in raw days** (NoFluffJobs/TheProtocol re-date ads ~every 30 days, JustJoinIT keeps the original date). Use the within-portal percentile `Wzgledny_Wiek_Pct` (per offer) / `Wzgledny_Wiek_Ogloszen` (median per technology); compare raw days only within a portal. `scraped_at` is refreshed on every save, so age = age at last observation.
- **Experience level on candidate pages**: Radar, Weryfikacja and ROI render `utils.ui.level_selector()` (default Junior, persisted across pages via a non-widget session-state key) and read data through `DatabaseHandler.get_level_market_data(typ, tuple(poziomy))`, not the all-levels `get_cached_market_data`. Entry-level selections (`is_entry_level`) use lower niche-size slider defaults. `Dla Firm` keeps its own level multiselect (default all three levels).
- **Niche score** (`docs/specs/SPEC-03`): `level_niche_metrics` adds `Udzial_Ofert_Poziomu` (share of a tech's offers at the selected levels). `_filter_viable_niches` adds `Wynik_Niszy`, the mean percentile of openness, median pay and ad-age percentile (hiring difficulty), and sorts reliable niches (`Wiarygodna`: n ≥ `NICHE_RELIABLE_N` = 10) first, then by score. A component that is constant (openness when all levels are selected) or missing is skipped. Apply the `n` filter **before** `_filter_viable_niches`, so the score ranks only the niches that are shown.
- **Statistics**: always report n; flag estimates with fewer than 10 observations; prefer medians with bootstrap CIs; per-technology observations share offers (not independent), so treat borderline p-values with caution. `Liczba_Ofert_Z_Widelkami` is the n behind a niche median.
- **ROI calculator**: payback uses the monthly surplus over the user's living cost (entered manually, kept in session state); bootcamp data lives in the `bootcamp_data` table, managed from the admin panel's "Bootcampy" tab.

## Code conventions

- **Language split is intentional**: UI strings, Streamlit page titles, and DB column/field names (e.g. `stanowisko`, `firma`, `poziom`, `wynagrodzenie_uop_od` in `utils/db_handler.py`) are in **Polish**. Code identifiers, comments, and docstrings are in **English**. Keep this split when adding code — don't translate one into the other.
- Use type hints and Google-style docstrings (`Args:`/`Returns:`) on new functions/classes, matching the existing codebase.
- New scraper sources subclass `BaseScraper` (`scrapers/sources/base.py`) and implement `fetch_raw_data()` / `parse_data()`, emitting the six salary-bucket keys.
- Use `@st.cache_data(show_spinner=False)` / `@st.cache_resource` for expensive analysis/queries (the default cache spinner is deliberately hidden).
- **UI style**: no colourful emoji in titles, tabs, buttons or messages; use plain words for status (e.g. "wysoka / średnia / niska") and monochrome Material icons (`:material/...:`) where an icon is needed.

## Admin auth

Admin access is a single shared-secret pattern (`Settings.ADMIN_KEY`), not user accounts. `app.py` sets `st.session_state.is_admin` after a sidebar password check, then conditionally adds the admin page to `st.navigation`. Nav-gating alone is not protection on the public deploy, so `pages/5_Metodologia.py` also **self-guards**: its first statement after `set_page_config` checks `is_admin` and calls `st.stop()`. Any new admin-only page must do the same before touching the DB.

## User feedback

`utils.ui.feedback_form()` is rendered from `app.py` (before `pg.run()`, since pages may `st.stop()`) into the sidebar of every page and saves to the `feedback` table via `DatabaseHandler.save_feedback`. Spam limits: one submission per session, at least 10 s after session start, and `FEEDBACK_MAX_PER_HOUR` globally (raises `FeedbackRateLimitError`). The table is created on demand via `create_tables()`. The admin panel's "Opinie" tab lists the feedback. AppTest quirk: under `st.navigation`, app.py-level sidebar elements vanish from the tree after a rerun, so test the submit flow with `AppTest.from_function` calling `feedback_form` directly.

## Git workflow

- New functionality starts on its own branch; merge to `main` only after the user has tested it. Don't merge straight to `main`.
- No AI attribution: never add `Co-Authored-By: Claude ...` trailers to commits or "Generated with Claude Code" lines to PR descriptions.
- Commit messages follow Conventional Commits style: `type: description` or `type(scope): description` (e.g. `feat(db): ...`, `fix: ...`, `perf: ...`). Never leave literal placeholder/boilerplate text (e.g. "Here is a summarized commit message...") as the actual commit title.
