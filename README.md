# Recipe Eco-Score & Swap Assistant (PAIBS, Group 8)

Takes a recipe (pasted, or found by dish name in TheMealDB), estimates its environmental footprint per
ingredient using Agribalyse data, shows its nutrition per serving, and suggests lower-impact and healthier swaps.

## Project status (updated 2026-11-20)

**Live app: https://recipe-eco-swap-esade.streamlit.app/**
Hackathon 1 demo: **2 December 2026**. Course level today: **3** (key AI component measured against a
baseline). The app is deployed; level 4 once people outside the team have used it and their feedback is logged.

**Headline results** (details and every decision in [LOG.md](LOG.md))

| Ingredient matching | AI matcher | Keyword baseline |
|---|---|---|
| **Holdout, 29 lines nobody tuned on (the number we report)** | **79%** (top 5: 100%) | 48% |
| Dev set, 48 lines (used to choose settings) | 85% (top 5: 100%) | 46% |
| Test set, 48 lines (no longer blind) | 92% | 27% |
| Open Food Facts branded products, 460 (external check) | 41% (66% CO2 within ±20% if forced to answer) | 56% |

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
| Open Food Facts | Real: external validation set + barcode lookup in the app: typed, read live from the camera (QuaggaJS in the browser), or from an uploaded photo (OpenCV) |
| Feedback form | Real (local CSV; hosted disk is wiped on restart) |
| Hosting | Real: deployed on Streamlit Community Cloud (19 Nov), checked on 20 Nov |
| Dish search | Real: TheMealDB (free, no key); the found recipe goes into the editable recipe box (branch `feat/dish-search-and-health`) |
| Nutrition and healthier swaps | Real: CIQUAL nutrients per 100 g, UK traffic lights, swaps with less saturated fat, salt or sugars in the same food group (same branch) |

**Done**
- [x] End-to-end Streamlit app: recipe → matched foods (top-5 dropdown) → CO2e → swaps
- [x] AI matcher measured against a keyword baseline on dev, test and a fresh holdout
- [x] Parser fixes, synonym and typo normalization
- [x] Dish-aware swaps and AI swaps for any food
- [x] Open Food Facts used (validation + barcode lookup), with a label audit
- [x] Feedback form, deployment files, automated tests and CI on every push (including the AI tests): 136 tests on `feat/dish-search-and-health`
- [x] Search a dish instead of pasting a recipe (TheMealDB), on branch `feat/dish-search-and-health`
- [x] Health section: nutrition per serving, traffic lights, healthier swaps, and "better for health too" on CO2e swaps (same branch)
- [x] Barcode scanner: point the camera at a barcode and it is read by itself (or upload a photo); EAN-13/EAN-8/UPC codes go into the barcode box; Nutri-Score shown (branch `feat/barcode-scanner`)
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

## How to run
From the project root, with the venv active:
```bash
streamlit run src/app.py           # the web app: paste a recipe, confirm matches, see footprint and swaps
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
- `tests/test_barcode_scan.py` check digits, and reading codes from drawn barcodes and fake phone photos (tilted,
  blurred, noisy JPEGs made by `tests/barcode_images.py`; skipped where OpenCV is not installed).
- `tests/test_live_scanner.py` the live scanner in headless Chrome with a fake camera playing generated videos
  (`tests/live_scanner/`): reads by itself, "Scan another", nothing without a barcode. Needs Chrome and Node 22; slow.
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
- `src/off_api.py` cached Open Food Facts API client (barcode lookup + search)
- `src/off_validate.py` external validation: OFF products' own Agribalyse links vs our matcher; saves `data/eval/off_pairs.csv`
- `src/parse.py` `parse_line("200g minced beef")` -> quantity, unit, name, grams
- `src/match.py` `KeywordMatcher` (baseline) and `AIMatcher` (food embedding model + word overlap); both have `match_food(name) -> (code, score)`
- `src/compare_matchers.py` model/settings comparison on the dev set
- `src/score.py` `score_recipe(lines)` -> kg CO2e per ingredient + total
- `src/swaps.py` `suggest_swaps(...)` -> curated swaps that fit the dish + AI swaps (same food group, lower CO2e), biggest emitters first
- `src/review_swaps.py` writes the swaps of 7 recipes to `data/eval/swap_review.csv` for a human y/n review
- `src/pipeline.py` runs everything end to end on a sample recipe (command line)
- `src/app.py` Streamlit UI: dish search or pasted recipe, top-5 food dropdown per line, editable grams, footprint chart, swaps, health section, Open Food Facts barcode, feedback form
- `src/recipe_search.py` `search_dishes("red thai curry")` and `recipe_lines(meal)`: TheMealDB name search (word by word when the whole name finds nothing), cached in `data/processed/mealdb_cache/`
- `src/build_nutrients.py` builds `data/index/nutrients.csv` from CIQUAL
- `src/components/barcode_scanner/` live camera scanner (a Streamlit component, no build step): QuaggaJS 0.12.1 (MIT, vendored with its licence) reads the video; a code is sent once the same valid code is read twice
- `src/barcode_scan.py` `read_barcodes(photo)`: EAN-13/EAN-8/UPC-A/UPC-E codes from an uploaded photo with OpenCV, check digits verified
- `src/health.py` `recipe_nutrition`, `traffic_lights`, `healthier_swaps`, `annotate_swaps` (does a CO2e swap also help health?)
- `src/feedback.py` saves tester feedback to `data/feedback/feedback.csv` (not in git)
- `src/normalize.py` synonyms and typo correction before the AI matcher
- `src/requirements.txt` slim dependencies for the deployed app
- `src/evaluate.py` accuracy, misses, top-5 recall and a threshold sweep for each matcher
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
