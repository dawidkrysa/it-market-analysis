# SPEC-08: Dodatkowe hipotezy i lepsze analizy korelacji

Strona „Weryfikacja Statystyczna” (`pages/3_Regresja.py`) testowała tylko H1 i H2: dwie korelacje
liczone na poziomie technologii, bez przedziałów ufności i bez korekty na wielokrotne testowanie.

## Zakres

Poniższe sekcje dochodzą do istniejących. Wyniki H1 i H2 się nie zmieniają: do ρ dochodzi tylko
przedział ufności.

| Sekcja | Co pokazuje | Metoda |
|---|---|---|
| H1, H2 | 95% CI dla ρ w ramce „Co to znaczy w praktyce” | Fisher z z wariancją Bonetta-Wrighta |
| 3 | H1 i H2 osobno dla każdego wybranego poziomu (paradoks Simpsona) | jak wyżej |
| 4 | Macierz korelacji cech technologii (liczba ofert, mediana, względny wiek, udział poziomu, odsetek z widełkami, szerokość widełek) | Spearman, dolny trójkąt, skala rozbieżna |
| 5 | Hipotezy H3–H10 w zakładkach | patrz niżej |
| 6 | Podsumowanie H1–H10 z werdyktem | korekta Holma |

| Hipoteza | Jednostka | Test |
|---|---|---|
| H3: technologie otwarte na juniorów płacą juniorom mniej | technologia (zawsze Junior) | Spearman |
| H4: więcej technologii w ofercie = wyższa płaca | oferta | OLS log(płaca) ~ liczba technologii + poziom + portal, SE grupowane po firmie |
| H5: rzadkie technologie trudniej obsadzić | technologia | Spearman: liczba ofert a względny wiek |
| H6: więksi pracodawcy płacą więcej (premia za wielkość firmy) | oferta | OLS jak H4, regresor log₂(liczba ofert firmy); tabela opisowa top 10 a reszta |
| H7: Warszawa płaci więcej | oferta | OLS jak H4, dodatkowo porównanie UoP / B2B / stawka godzinowa |
| H8: premia B2B rośnie z poziomem | oferta z UoP i B2B naraz, bez identycznych kwot | Spearman: poziom (porządkowo) a stosunek B2B/UoP; mediany z bootstrapowym CI |
| H9: rzadkie technologie mają szersze widełki | technologia | Spearman: liczba ofert a mediana (górna − dolna) / środek |
| H10: lepiej płatne technologie rzadziej podają widełki | technologia | Spearman: odsetek ofert z widełkami a mediana |

Efekty z regresji to `exp(β) − 1` w %: o ile płacą oferty z cechą względem porównywalnych na tym
samym poziomie i portalu. Werdykt opiera się na wartości p po korekcie Holma. Zakładka ostrzega,
gdy wynik pojedynczego testu jest blisko progu (0,005 ≤ p < 0,05).

## Kod

- `utils/stats.py`: `spearman_ci`, `log_pay_effect`, `holm_adjust`, `bootstrap_median_ci`, etykiety.
- `utils/hypotheses.py`: obliczenia H3–H9, porównanie poziomów, macierz i podsumowanie. Bez
  Streamlita.
- `utils/charts.py`: para rozbieżna palety (czerwony, szary, niebieski) dla macierzy.
- `utils/db_handler.py`: publiczny alias `normalize_company_name` (klucz firmy do grupowania SE).

## Weryfikacja

AppTest na danych syntetycznych z wbudowanymi efektami (Warszawa +10%, +3% za technologię, premia
B2B rosnąca z poziomem): testy odzyskują efekty (+10,6%, +3,0%, ρ = 0,79), a hipotezy bez
wbudowanego efektu wychodzą nieistotne. Do zrobienia: sprawdzenie na danych produkcyjnych.

## Poprawki po sprawdzeniu na danych produkcyjnych (12.12.2026)

- **H8:** ok. 28% par UoP/B2B ma identyczne kwoty (u juniorów ponad połowa). To zwykle jedne
  widełki wpisane dwa razy. Ze wszystkimi parami wychodził pozorny trend (ρ = 0,13, istotny po
  korekcie); bez identycznych kwot ρ = 0,08 i wynik jest nieistotny. Identyczne kwoty są pomijane,
  a ich odsetek pokazany.
- **H6:** flaga „top 10 rekruterów” dawała błąd standardowy oparty na 10 klastrach (UoP:
  CI od −26% do +53%). Zastąpiona ciągłą wielkością firmy (log₂ liczby ofert).
- **Suwaki płacowe** w sekcjach 1–2 domyślnie nie ucinają median. Wcześniej limit 20 000 PLN
  usuwał 88 z 299 technologii (UoP, wszystkie poziomy), a przy B2B zmieniał wniosek H1 z
  „brak związku” (ρ = 0,05) na „istotnie dodatni” (ρ = 0,16).
- **Sekcja 3** opisuje też H2. Na prawdziwych danych zmienia znak między poziomami (UoP: Mid
  ρ = −0,20, Senior ρ = +0,21, oba istotne), co odpowiada dwóm mechanizmom długiego wakatu:
  niedoborowi kandydatów i stawce poniżej rynku.

## Ograniczenia

- Lokalizacja to pierwsze miasto z ogłoszenia, a praca zdalna rzadko jest oznaczana (H7).
- Top 10 rekruterów liczone po znormalizowanej nazwie firmy na całym rynku (H6).
- H3 i H8 nie zależą od wyboru poziomu w panelu bocznym.
- Wszystkie wyniki są korelacyjne i przekrojowe: to związki, nie przyczyny.
