# SPEC-07: Lokalny scraping TheProtocol.it

**Problem:** scraper `theprotocolit` w GitHub Actions dostaje `403 Forbidden` już przy
pierwszym zapytaniu (każdy przebieg cronu od 2026-10-18), więc produkcyjna baza Neon miała
oferty tylko z JustJoinIT i NoFluffJobs. Błąd był niewidoczny, bo `BaseScraper.run()` loguje
wyjątek i zwraca pustą listę, a przebieg kończy się sukcesem (zgłoszenie #9).

**Diagnoza (2026-11-28):**
- Odpowiedź 403 ma nagłówek `cf-mitigated: challenge` i stronę „Just a moment...”, czyli jest to
  wyzwanie JavaScript Cloudflare, a nie blokada aplikacji.
- Z domowego IP ten sam kod (`requests` z nagłówkami przeglądarki) dostaje 200.
- Z runnera GitHub (IP Azure) 403 dostają: `requests` z pełnymi nagłówkami przeglądarki oraz
  `curl_cffi` z odciskiem TLS Chrome 124/131, Edge, Safari i Firefox. O blokadzie decyduje więc
  reputacja IP centrum danych, nie wygląd klienta.
- Odrzucone: wewnętrzne API frontendu (`apus-api.theprotocol.it`, nieudokumentowane, z CSRF),
  przeglądarka headless i proxy (celowe obchodzenie ochrony antybotowej), sitemapy (dają tylko
  adresy ofert; strony ofert są za tym samym wyzwaniem).

**Decyzja:** TheProtocol zbieramy lokalnie z domowego IP, cron pomija to źródło.

**Zakres:**
- `SCRAPE_SOURCES` (`config/settings.py`): lista scraperów po przecinku, pusto = wszystkie.
  `ScraperManager.run_all(..., sources=)` i `run_scrape_job(..., sources=, db=)` ją obsługują.
- `scrape.yml` ustawia `SCRAPE_SOURCES=justjoinit,nofluffjobs`.
- Notebook `notebooks/scrape_theprotocol_to_neon.ipynb` czyta `NEON_DATABASE_URL` z `.env`
  (host bez `-pooler`) i wywołuje `run_scrape_job("local", "junior,mid,senior",
  sources=["theprotocolit"], db=DatabaseHandler(url))`. Dzięki temu działają ten sam zapis w
  `scrape_runs`, advisory lock (nie zderzy się z cronem), upsert i retencja.
- Notebook trzeba uruchamiać co najmniej co ~3 tygodnie: retencja (`SCRAPE_RETENTION_DAYS` = 30)
  usuwa oferty, których żaden udany scraping nie widział przez 30 dni.

**Kryteria akceptacji:**
- Log cronu w GitHub Actions nie zawiera już `theprotocolit`, a JustJoinIT i NoFluffJobs
  zapisują się jak wcześniej.
- Uruchomienie notebooka zapisuje oferty THEPROTOCOLIT do Neon (pierwsze uruchomienie
  2026-11-28: 3217 ofert, przebieg `scrape_runs` z `trigger = local`).
- Nieznana nazwa źródła daje `ValueError`, a nie cichy pusty przebieg.
