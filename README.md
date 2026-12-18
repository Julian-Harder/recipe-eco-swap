# EcoSwap · Recipe Eco-Score & Swap Assistant (PAIBS, Group 8)

EcoSwap estimates a recipe’s ingredient footprint using Agribalyse, shows nutrition from CIQUAL, and helps you
compare swaps, plan your shopping, and save recipes. It also ranks every TheMealDB recipe by footprint, plans a week
of dinners within your budget, footprint and protein limits, and tracks your household’s food footprint week by week
from scanned supermarket receipts.

**Live app:** https://recipe-eco-swap-esade.streamlit.app/

## Using EcoSwap

| Area | What you can do |
|---|---|
| **My Recipe** | Edit ingredient lines, weights, matches and servings. See the footprint, apply or undo lower-impact swaps, and browse pesticide monitoring for food groups. |
| **Browse** | All 790 TheMealDB recipes, scored once with the same pipeline: footprint grade, cost, protein per serving and the best single swap. Filter by protein, footprint, cost, category or vegetarian, and sort by footprint, cost, protein or protein per kg CO₂e. |
| **Planner** | Choose the number of dinners and people, and set a weekly budget, footprint limit and protein target. An optimiser picks dinners that meet every limit (or says which limit to change, and by how much), compares them with a typical week and builds the shopping list. |
| **Tracker** | Scan or paste a Spanish supermarket receipt. EcoSwap reads the items, matches them to foods, estimates weights, and adds them to a week-by-week chart of your footprint and spending by food group, with the biggest items and a swap for each. The history stays in your browser. |
| **Find & Scan** | Search TheMealDB for real dishes, import one in a click, review ingredients from a printed photo, scan a barcode for additives and recalls, or browse Spanish food alerts. |
| **Shopping List** | Choose the original recipe or the version with swaps, scale quantities, mark items at home or purchased, compare packaged products and their additives, and download the checklist. |
| **My Cookbook** | Save the current recipe, favorite it, and download or restore a cookbook backup with match corrections and swaps. |

### Local food data walkthrough

Start the app with `python -m streamlit run src/app.py`. In **Find & Scan → Product barcode**, enter a code and select **Look up product**.

| What to check | Where to find it |
|---|---|
| Packaged-product additives | Use `4335619180512` for Batts Kansas Style BBQ Sauce. The **Food additives** section has shown E260 and E330 for this product. |
| EFSA monitoring | On **My Recipe**, open **Pesticide monitoring** and choose **Sweet/bell peppers**. The EU-coordinated programme recorded 55 exceedances in 1,180 samples in 2024. |
| French pesticide recall | Enter `3352397127080` for the published green pepper recall, or turn on **Show official recalls (France)** from the monitoring panel. [RappelConso notice](https://rappel.conso.gouv.fr/fiche-rappel/23505/Interne) |
| Spanish AESAN alert | Enter `8436611291827` or open **Find & Scan → Spain recalls** and look for the Carrefour chicken notice. AESAN listed lots through L26349. Scan results depend on which notices are on the current first page. [AESAN notice](https://www.aesan.gob.es/alertas/2026_91) |

### Data and limitations

- **Pesticide monitoring:** My Recipe links selected Agribalyse codes to food groups in the EFSA EU-coordinated monitoring programme (2024). The local snapshot combines the published [sample counts](https://multimedia.efsa.europa.eu/pesticides-report-2024/static/media/EU-MACP-Overview-No-of-samples-per-country-and-food-commodity.419b6bc2545e50d7da61.csv), [exceedance and non-compliance percentages](https://multimedia.efsa.europa.eu/pesticides-report-2024/static/media/EU-MACP-Overview-of-samples-with-quantified-residues-above-MRL-and-non-compliant-Stacked-bar-chart.00227436817903e43413.csv), and [results by pesticide](https://multimedia.efsa.europa.eu/pesticides-report-2024/static/media/EU-MACP-Commodity-summary-of-findings-table-per-commodity.301e720db6122f6c723d.csv). The counts inferred from rounded percentages reconcile with the programme totals. The pesticide table keeps up to five entries per food group, ranked by the number of results above the legal limit, after removing duplicate source rows. Results describe samples tested in the programme. They provide no measurement for a scanned product or an individual ingredient. [EFSA report, section 3](https://doi.org/10.2903/j.efsa.2026.10054)
- **Prices:** €/kg for every Agribalyse food from the Ministry of Agriculture’s household consumption panel (MAPA,
  *Panel de consumo alimentario en hogares*, national averages for 2025): 1,532 of 1,615 foods. The other 83 foods
  (tofu, quinoa, fresh herbs, beef mince…) use the team’s estimates, labelled as such in `data/curated/prices_es.csv`.
  Costs are averages paid by Spanish households, not one shop’s shelf price. [MAPA panel data](https://www.mapa.gob.es/es/alimentacion/temas/consumo-tendencias/panel-de-consumo-alimentario/series-anuales)
- **Catalogue and planner:** TheMealDB rarely lists servings, so a serving is estimated as about 400 g, 650 kcal or
  40 g of protein, whichever gives more servings (2 to 8). The planner only uses main courses where at least 60% of
  the lines and 80% of the known weight are counted, so a dish whose main ingredient was not matched cannot look like
  a low-footprint one. Recipe photos are shown only when TheMealDB confirms a Creative Commons licence.
- **Receipts:** the dictionary in `data/curated/receipt_terms_es.csv` covers about 140 common Spanish receipt words and
  abbreviations; other lines go to the AI matcher and are marked “check”. Weights come from the till, the pack size on
  the receipt, the price divided by the food’s average €/kg, or a typical pack, and the review table says which.
  Receipt photos are read by Tesseract with Spanish language data on the server. Non-food lines are left out.
- **Tracker storage:** the history is kept in the browser’s local storage, not on a server. Another browser or device
  starts empty; download a backup from *Household, goal and backup* to move or keep it.
- **Recipe search:** try `spegetthi` to see spelling correction. Recipe cards link to TheMealDB and the original source where available. EcoSwap shows an attributed photo when its reuse is confirmed, or a labeled illustration. Enter servings when the source omits them. Set `MEALDB_API_KEY` in Streamlit secrets or as an environment variable for a production supporter key. The default key `1` is for the educational project. [TheMealDB documentation](https://www.themealdb.com/docs_api_guide.php) · [Terms](https://www.themealdb.com/terms_of_use.php)
- **Recipe photos:** Tesseract reads printed English text on the app server. Crop closely, then review the extracted ingredients and any uncertain text before importing. Handwriting recognition is outside this version’s supported scope.
- **Official food recalls:** Scan or enter a barcode in Find & Scan to look it up in France's RappelConso register. Check the batch and dates in the official notice. My Recipe → Pesticide monitoring can also show the latest 20 French pesticide notices that mention the selected food group. These national recall notices are independent of EFSA's sample results. [RappelConso open data](https://rappel.conso.gouv.fr/support/open-data)
- **Spanish recalls:** Find & Scan → Spain recalls shows recent official AESAN food alerts, with product, brand or named supplier, and batch details when reported as labelled text. Barcode scans check exact, explicitly labelled GTIN/EAN values against the same snapshot of up to 20 alerts from the first results page. For older notices, images and full wording, follow the official source. [AESAN alert search](https://www.aesan.gob.es/alertas/buscador-alertas)
- **Food additives.** EcoSwap uses ingredient lists and additive tags from Open Food Facts and resolves E numbers and typical functions through its additive taxonomy. Product details and the shopping comparison show this information when available. Selected additives have links to EFSA assessments or EU rules. The record describes the published label and supplies no dose per serving. [Open Food Facts documentation](https://openfoodfacts.github.io/documentation/docs/Product-Opener/api/) · [EFSA food additives](https://www.efsa.europa.eu/en/topics/topic/food-additives) · [EU rules and conditions of use](https://food.ec.europa.eu/food-safety/food-improvement-agents/additives/database_en)
- **Product scans:** point the camera at a barcode for live detection. You can also upload a barcode photo or enter its digits manually. Environmental figures come from the reference data linked by Open Food Facts and may be absent. [Open Food Facts documentation](https://openfoodfacts.github.io/documentation/docs/Product-Opener/api/)
- **Shopping prices:** Open Prices shows contributed observations with a date, currency, and location when available. Coverage varies by product and region. [Open Prices data](https://openfoodfacts.github.io/open-prices/guides/data/)
- **Saves:** recipe drafts, favorites, and shopping status are kept in the current Streamlit session. Download a cookbook JSON file to restore recipes in a later session. Download the shopping list as a text checklist.
- **Footprints:** check estimated weights for volume units or bare counts. Coverage is shown next to the recipe total. Swap comparisons keep ingredient weight constant. Taste and cooking properties can differ.

## Project evaluation

**Headline results** (details and every decision in [LOG.md](LOG.md))

| Ingredient matching | AI matcher | Keyword baseline |
|---|---|---|
| **Holdout, 29 lines nobody tuned on (the number we report)** | **79%** (top 5: 100%) | 48% |
| Dev set, 48 lines (used to choose settings) | 85% (top 5: 100%) | 46% |
| Test set, 48 lines (no longer blind) | 92% | 27% |
| Open Food Facts branded products, 460 (external check) | 41% (66% CO2 within ±20% if forced to answer) | 56% |
| **Receipt lines, 43 on 3 receipts** (`src/evaluate_receipts.py`) | **98%** with the receipt dictionary | 7% (AI matcher alone on Spanish lines) |

On recipe lines the AI clearly wins; on branded product names with Open Food Facts' coarse labels, keyword
matching is as good or better (see LOG.md, "Open Food Facts from Stub to Real").

**Real / stub / faked**

| Component | Status |
|---|---|
| Recipe parsing (quantities, units, cans, heads, bunches…) | Real (rules) |
| Synonym + typo normalization | Real (rules + fuzzy matching) |
| AI ingredient matching (food embedding model, top-5 dropdown below 0.80) | Real, measured |
| CO2e calculation (Agribalyse) | Real |
| Swaps | Real: curated swaps that fit the dish + AI swaps (meats, fish, cheeses, dairy, fats, cereals; embedding similarity) |
| Open Food Facts | Real: external validation set, live camera or uploaded-photo barcode lookup, manual entry and product search |
| Feedback form | Real (local CSV; hosted disk is wiped on restart) |
| Hosting | Real: deployed on Streamlit Community Cloud (19 Nov), checked on 20 Nov |
| Dish search | Real: TheMealDB search, type correction, source details and one-click import |
| Nutrition and healthier swaps | Real: CIQUAL nutrients per 100 g, UK traffic lights, swaps with less saturated fat, salt or sugars in the same food group |
| Prices | Real: MAPA household panel 2025 for 95% of foods; team estimates for the rest, labelled |
| Recipe catalogue (Browse) | Real: 790 recipes scored by the AI pipeline; servings estimated (TheMealDB gives none) |
| Week planner | Real: integer programme (SciPy `milp`) over the catalogue, with per-limit diagnosis when no plan exists |
| Receipt tracker | Real: Tesseract OCR, line parser, Spanish receipt dictionary + AI matcher; history in browser storage. Tested on 3 written receipts, not yet on real photos |

**Done**
- [x] End-to-end Streamlit app: recipe → matched foods (top-5 dropdown) → CO2e → swaps
- [x] AI matcher measured against a keyword baseline on dev, test and a fresh holdout
- [x] Parser fixes, synonym and typo normalization
- [x] Dish-aware swaps and AI swaps for any food
- [x] Open Food Facts used (validation + barcode lookup), with a label audit
- [x] Feedback form, deployment files, automated tests and CI on every push (including the AI tests)
- [x] Search a dish instead of pasting a recipe (TheMealDB)
- [x] Health section: nutrition per serving, traffic lights, healthier swaps, and "better for health too" on CO2e swaps
- [x] App deployed on Streamlit Community Cloud and checked (bolognese, typos, OFF and feedback sections)

**To do before 2 December**
- [ ] Test session with people outside the team; download the feedback and log it (level 4)
- [ ] Human review of the swaps by two members, independently (`python src/review_swaps.py`)
- [ ] Session 3 logs: drafted in [docs/SESSION_3_LOG.md](docs/SESSION_3_LOG.md); fill the **[TEAM TO FILL]** parts from class (wall photo, red-team post-its, tokens, smoke-test swap) and the owners
- [ ] Presentation: architecture, real vs faked, results, limitations, Term 2 roadmap, one guide slide for the logs
- [ ] Code freeze (about 28 November) and a rehearsal of the demo path

**Known limitations and ideas for later**
- Descriptive words ("boneless", "free-range", "(about 150g each)") lower match scores; "red wine vinegar" → red wine;
  "salmon fillet" → salmon rillettes.
- Processed or cooked forms sometimes win (courgettes → puree, lardons → cooked).
- Fine-tuning the embedding model on the Open Food Facts pairs (`data/eval/off_pairs.csv`) is not started.
- Savings assume the same weight of the replacement.

## Setup
All Python packages live in a project virtual environment (`.venv`), nothing global:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # pandas, sentence-transformers, requests, ...
```
On **Linux or Windows without an NVIDIA GPU**, install the CPU-only PyTorch first, or pip pulls about 6 GB of GPU
libraries (found in our fresh-install test: 6.1 GB, ~6 min):
```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
```

For photo OCR, install Tesseract with English and Spanish language data (`brew install tesseract tesseract-lang` on
macOS, or `sudo apt-get install tesseract-ocr tesseract-ocr-eng tesseract-ocr-spa` on Debian/Ubuntu). Community Cloud
reads them from `packages.txt`.
Live barcode scanning runs in the browser with QuaggaJS. Uploaded barcode photos use OpenCV, installed by the Python requirements.

## How to run
From the project root, with the venv active:
```bash
streamlit run src/app.py           # EcoSwap: recipe, search, scanning, shopping and cookbook
python src/pipeline.py             # sample recipe -> matched foods, CO2e per ingredient, total, swaps (AI matcher)
python src/pipeline.py --keyword   # same, with the keyword baseline
python src/evaluate.py             # keyword baseline vs AI matcher on the test set (add --dev for the dev set)
python src/evaluate.py --holdout   # the holdout: the number we report (already run once; do not tune on it)
python src/off_validate.py --collect  # Open Food Facts products as an external check (slow the first time, cached)
python src/review_swaps.py         # swaps of 7 recipes to a CSV for a human y/n review (then --summary)
python src/compare_matchers.py     # compare models/settings on the dev set (slow: downloads ~1 GB of models)
python src/build_index.py          # only when the raw data changes: rebuilds data/index/foods.csv
python src/build_nutrients.py      # only when CIQUAL changes: rebuilds data/index/nutrients.csv
python src/recipe_search.py thai curry   # TheMealDB recipes for a dish, as recipe lines
python src/catalog.py              # fetch and score every TheMealDB recipe -> data/index/catalog*.csv (~3 min)
python src/build_prices.py data/raw/mapa_panel_2025.xlsx  # refresh prices from the MAPA panel's yearly file
python src/evaluate_receipts.py    # receipt dictionary vs the matcher alone on data/eval/receipts/
```
The first run of the AI matcher downloads `jonny9f/food_embeddings` (438 MB) from Hugging Face.

**If something goes wrong on a fresh install** (found in our own fresh-install test, see docs/SESSION_3_LOG.md):
- AI tests show as *skipped*: another `pytest` (e.g. Anaconda's) is running. Use `python -m pytest`, and run
  `conda deactivate` before `source .venv/bin/activate`.
- Imports fail after moving the project folder: a virtual environment cannot be moved. Delete `.venv` and create it again.
Settings are tuned on the dev set only; the holdout gives the number we report. Decisions, results and
what is real vs. stubbed are in [LOG.md](LOG.md).

## Tests (run before every merge)
```bash
pytest                    # everything, including the AI smoke test of the demo bolognese (loads the model)
pytest -m "not slow"      # fast tests only: parser, CO2e maths, data files, keyword demo path (<1 s)
```
- `tests/test_smoke.py` runs the exact demo path (bolognese → match → CO2e → swaps) and checks the total
  (≈ 15.2 kg with the AI matcher), that beef is matched to minced beef, that every swap saves CO2e and that
  the grated parmesan is not swapped for yogurt.
- `tests/test_parse.py` checks grams and names for common lines. Cases marked `xfail` are **known bugs**:
  when you fix one, pytest fails with XPASS, so remove its `xfail` marker in the same pull request.
- `tests/test_score_and_data.py` checks the CO2e maths, that no line is silently dropped, and that the
  data files agree with each other (and that test, dev and holdout sets do not overlap).
- `tests/test_normalize.py` synonyms and typo correction; `tests/test_swaps.py` dish rules and AI swaps;
  `tests/test_off.py` Open Food Facts parsing and scoring (no network); `tests/test_feedback.py` the feedback CSV.
- `tests/test_recipe_search.py` TheMealDB measures → recipe lines, word-by-word search and ranking, cache, errors
  (no network: `tests/fixtures/mealdb_curry.json` is a stored copy of 8 real curry recipes);
  `tests/test_health.py` the nutrients table, nutrition maths, traffic-light thresholds, healthier swaps.
- `tests/test_app_workflow.py` covers discovery, import, editing, navigation and reopening a saved recipe through the Streamlit app. `tests/test_scanners.py` covers printed-image OCR and photo validation. `tests/test_barcode_scan.py` covers check digits and barcode decoding. Shopping, saved snapshots, price data and swap comparison have focused tests.
- `tests/test_live_scanner.py` covers live detection in Chrome with simulated camera video (`tests/live_scanner/`). It needs Chrome and Node 22+.
- GitHub Actions (`.github/workflows/tests.yml`) runs on every push and pull request: the fast tests, and a
  second job that installs the deployed app's dependencies (`src/requirements.txt`, Python 3.12), downloads the
  model and runs **all** tests, including the AI smoke test. A green check means the demo path works with the
  same packages Streamlit Cloud will install.

## Deployed app (Streamlit Community Cloud)
The app is hosted so testers outside the team can use it (course level 4): **https://recipe-eco-swap-esade.streamlit.app/**
- **Who deploys:** Community Cloud only deploys from a repository where your GitHub account has admin rights,
  so the repo owner deploys it (or a member deploys from a fork).
- **How:** share.streamlit.io → *Create app* → repository `Julian-Harder/recipe-eco-swap`, branch `main`,
  main file `src/app.py` → *Advanced settings*: Python 3.12 → *Deploy*. It redeploys on every push to `main`.
- **Dependencies:** Community Cloud uses `src/requirements.txt` (next to the entrypoint) before the root file.
  It is a slim list with CPU-only PyTorch; keep it in sync if the app needs a new package.
- **First load** downloads the 438 MB model (a few minutes). The app sleeps after a period without visitors;
  open it some minutes before a demo to wake it up.
- **Feedback:** testers fill in **Tell us what you think**. The hosted disk is wiped on restart, so download the CSV
  from the sidebar (*For the team*) after every test session and copy the findings into `LOG.md`.

## Data
`data/raw/` is **not in git**: everyone downloads it locally with the commands below.
`data/index/` (generated, so the app runs without the raw downloads), `data/curated/` (our hand-made
tables) and `data/eval/` (evaluation sets) **are** in git.

| File | What it is |
|---|---|
| `data/index/foods.csv` | the 1,615 Agribalyse ingredients the matcher searches: code, English/French name, sub-group, kg CO2e per kg, kcal per 100 g (CIQUAL). Ready meals and cooked duplicates removed; see LOG.md |
| `data/index/nutrients.csv` | nutrition per 100 g for the same 1,615 foods (kcal, fat, saturated fat, sugars, salt, fibre, protein), from CIQUAL 2025 with 2020 as a fallback; built by `src/build_nutrients.py`. Its kcal match `foods.csv` for every food that has both |
| `data/curated/categories.csv` | ~40 ingredient categories: Agribalyse code, kg CO2e per kg ("Changement climatique"), synonyms separated by `\|`. Used by the keyword baseline and to attach swaps. |
| `data/curated/swaps.csv` | hand-curated swaps between categories, with reason, notes and `not_when` (words that make a swap wrong for the dish) |
| `data/curated/prices_es.csv` | price rules: Agribalyse sub-group + name pattern → €/kg, with the MAPA panel food each price comes from (`src/build_prices.py` copies the numbers from the panel file) |
| `data/curated/receipt_terms_es.csv` | Spanish receipt words and abbreviations → Agribalyse food, typical pack weight, or non-food |
| `data/index/catalog.csv`, `catalog_lines.csv` | every TheMealDB recipe scored (built by `src/catalog.py`): footprint, cost and nutrition per serving, grade, coverage, best swap; and each ingredient line |
| `data/eval/receipts/` | three receipts in different chains’ layouts and the expected food for each line |
| `data/curated/pesticide_monitoring_2024.json` | EFSA snapshot for 12 food groups. Contains sample totals, regulatory limit exceedances, non-compliance counts and up to five residues per group ranked by exceedance count. |
| `data/eval/ingredient_lines.csv` | **test set**: 48 lines with the correct Agribalyse code(s) (`\|`-separated) and a kind: easy, trap, synonym, typo, none. Never tune on it. |
| `data/eval/dev_lines.csv` | **dev set**: 48 different lines, same format, used to choose models and settings |
| `data/eval/holdout_lines.csv` | **holdout**: 29 lines written after all choices, labelled before any model ran, run once |
| `data/eval/off_pairs.csv` | 460 Open Food Facts products → their Agribalyse code (external check; future fine-tuning data) |
| `data/eval/off_label_audit.csv` | 60 random OFF pairs checked by hand: 72% correct, 13% approximate, 15% wrong |

Raw downloads (put them in `data/raw/`):

| Source | Location | Get it with |
|---|---|---|
| Agribalyse Synthèse CSV (core: CO2e and EF score per kg, ~2,450 foods) | `data/raw/agribalyse_synthese.csv` | `curl -L -o data/raw/agribalyse_synthese.csv "https://www.data.gouv.fr/api/1/datasets/r/41397293-3e85-4959-8936-940bb79d91fc"` |
| CIQUAL 2025 + 2020 nutrition tables (calories, for the near-duplicate rule), Open Food Facts' copy | `data/raw/ciqual/` | `mkdir -p data/raw/ciqual && for v in 2025_ENG_2025_11_03 2020_ENG_2020_07_07; do curl -L -o data/raw/ciqual/CIQUAL$v.csv "https://raw.githubusercontent.com/openfoodfacts/openfoodfacts-server/main/external-data/ciqual/ciqual/CIQUAL$v.csv"; done` |
| Open Prices (Open Food Facts price records, ~337k rows) | `data/raw/prices.jsonl.gz` | `curl -L -o data/raw/prices.jsonl.gz "https://prices.openfoodfacts.org/data/prices.jsonl.gz"` |
| Open Food Facts products (barcode -> name, eco-score, Agribalyse code, CO2) | fetched on demand via `src/off_api.py`, cached in `data/processed/off_cache/` | `from src.off_api import get_product, search_products` |

Notes:
- `load_agribalyse()` drops the empty rows in the export (14,956 -> 2,451).
- Read Open Prices with `pd.read_json(path, lines=True, dtype={"product_code": str})` so barcodes stay strings.
- `off_api.py` caches every response as JSON, so repeated calls never hit the network,
  and rate-limits itself (~100 product lookups/min, ~10 searches/min). The Agribalyse link
  for a product is in `ecoscore_data.agribalyse` (exposed as `agribalyse_code`, `co2_total_kg_per_kg`).
- The full Open Food Facts parquet dump (8 GB) is not used.

## Layout
- `data/raw/` original downloads (not in git), `data/processed/` cleaned outputs (not in git)
- `data/index/` generated ingredient index, `data/curated/` categories and swaps tables, `data/eval/` evaluation sets
- `notebooks/` exploration
- `src/load_data.py` loads Agribalyse (Level 1)
- `src/build_index.py` builds `data/index/foods.csv` from Agribalyse + CIQUAL
- `src/foods.py` `load_foods()` and `same_food(a, b)`, the near-duplicate rule (calories within 10%)
- `src/off_api.py` caches Open Food Facts product details, search results and additive names and functions.
- `src/additive_ui.py` renders label-derived additives and selected links to EU or EFSA sources.
- `src/pesticide_ui.py` connects the recipe's Agribalyse matches to the EFSA snapshot and French pesticide recall search.
- `src/recalls.py` looks up official French RappelConso notices. `src/aesan.py` reads recent public Spanish AESAN notices. `src/recall_ui.py` displays results and caches recall lookups for 15 minutes.
- `tests/test_off.py`, `tests/test_app_workflow.py`, `tests/test_pesticide_monitoring.py`, `tests/test_recalls.py` and `tests/test_aesan.py` cover the additive fields, recipe monitoring and official recall matching.
- `src/off_validate.py` external validation: OFF products' own Agribalyse links vs our matcher; saves `data/eval/off_pairs.csv`
- `src/parse.py` `parse_line("200g minced beef")` -> quantity, unit, name, grams
- `src/match.py` `KeywordMatcher` (baseline) and `AIMatcher` (food embedding model + word overlap); both have `match_food(name) -> (code, score)`
- `src/compare_matchers.py` model/settings comparison on the dev set
- `src/score.py` `score_recipe(lines)` -> kg CO2e per ingredient + total
- `src/swaps.py` `suggest_swaps(...)` -> curated swaps that fit the dish + AI swaps (same food group, lower CO2e), biggest emitters first
- `src/review_swaps.py` writes the swaps of 7 recipes to `data/eval/swap_review.csv` for a human y/n review
- `src/pipeline.py` runs everything end to end on a sample recipe (command line)
- `src/app.py` Streamlit navigation, editor, footprint, product comparison, nutrition and feedback.
- `src/recipe_workspace.py` recipe draft, row corrections and applied-swap projections using the shared scoring pipeline.
- `src/discovery_ui.py` recipe search cards and transfer to the workspace.
- `src/scan_ui.py`, `src/scanners.py` photo review and Tesseract OCR.
- `src/components/barcode_scanner/` Streamlit component for live detection with vendored QuaggaJS (MIT).
- `src/barcode_scan.py` OpenCV decoding and check-digit validation for EAN/UPC barcodes.
- `src/kitchen_ui.py`, `src/kitchen_lists.py`, `src/shopping_products.py` shopping, session cookbook and Open Prices observations.
- `src/recipe_search.py` `search_dishes("red thai curry")` and `recipe_lines(meal)`: TheMealDB name search (whole name, individual words, and closest title words), cached in `data/processed/mealdb_cache/`
- `src/build_nutrients.py` builds `data/index/nutrients.csv` from CIQUAL
- `src/health.py` `recipe_nutrition`, `traffic_lights`, `healthier_swaps`, `annotate_swaps` (does a CO2e swap also help health?)
- `src/feedback.py` saves tester feedback to `data/feedback/feedback.csv` (not in git)
- `src/normalize.py` synonyms and typo correction before the AI matcher
- `src/requirements.txt` slim dependencies for the deployed app
- `src/evaluate.py` accuracy, misses, top-5 recall and a threshold sweep for each matcher
- `src/prices.py`, `src/build_prices.py` €/kg for every food from the MAPA panel rules
- `src/catalog.py` scores the whole TheMealDB catalogue; `src/browse_ui.py` the Browse page
- `src/planner.py` the week planner (SciPy integer programme, shopping list); `src/planner_ui.py` its page
- `src/receipts.py` receipt OCR, parsing, dictionary matching and weights; `src/evaluate_receipts.py` its evaluation
- `src/tracker.py` tracker history, weekly totals, validation; `src/tracker_store.py` + `src/components/local_store/`
  browser storage; `src/tracker_ui.py` the Tracker page
- `LOG.md` decision log: what we believed, chose and measured

## Team workflow
1. `git pull` before you start working.
2. Make small, focused commits with clear messages.
3. Work on a branch per task (`git switch -c parsing-units`) and open a PR, or at least
   run `git pull --rebase` before you `git push` to main.
4. Everyone commits under their own name (`git config user.name` / `user.email`).
5. Never commit `data/raw/`, `data/processed/`, `.venv/`, or any API key/token.
6. If you change a curated table or the matcher, run `python src/evaluate.py` and
   `python src/pipeline.py` before pushing.
