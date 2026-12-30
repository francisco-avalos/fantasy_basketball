# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

## What this project is

A fantasy basketball decision system for **ESPN and Yahoo NBA leagues** — the
capstone described in `README.md`. Four features, all built on one MySQL/MariaDB
schema named `basketball`:

1. **Points prediction** per player for the next five games (time-series, ML, and
   naive baselines, with a champion model picked per player).
2. **Minute-weighted free-agent screener** — the headline feature; ranks free
   agents on per-game stats weighted by minutes played (longer games count more),
   which neither ESPN nor Yahoo offers.
3. **Current team performance** — weekly roster performance plus Kaplan-Meier
   survival estimates for "how many more days is this injury likely to last".
4. **AI assistant** — a Claude-powered chatbox answering questions against the
   live dashboards' own DataFrames.

Three layers:

```
pipeline/   ETL + model fitting  →  MySQL `basketball` schema  →  app/  (Dash on Heroku)
```

The app **only reads**. Every table it queries is populated by `pipeline/`
scripts run manually from this machine. Nothing in `pipeline/` runs on Heroku,
and `requirements.txt` deliberately omits the sports-API and modeling packages
for that reason (see **Two requirements files**).

---

## Environment

Several conda envs exist with similar names. The ones that matter:

| env | python | use |
|---|---|---|
| `basketball-env-useme` | 3.9.18 | **the default** — app + all `pipeline/` ETL (dash, mysql-connector, espn-api, yahoo-fantasy-api, basketball-reference-web-scraper, sksurv, statsmodels, chime) |
| `basketball-env-useme-parallel-TF` | 3.9.18 | adds **TensorFlow 2.15** — needed by `base_model.py`, `machine_learning_models.py`, `my_time_series.py` |
| `basketball-prosports-vclaude-env` | 3.11.15 | the prosportstransactions injury scrape (`pro_sports_transactions` + Unflare) |
| `basketball-vclaude-useme` | 3.11.9 | matches `runtime.txt`; has `anthropic` only |

```bash
conda activate basketball-env-useme
```

⚠️ **No single env runs everything.** `basketball-env-useme` has no `anthropic`,
so the AI assistant page fails locally there but works on Heroku, where
`requirements.txt` installs it. TensorFlow lives only in the `-parallel-TF` envs.
Check for the package before assuming an env is wrong.

⚠️ **No local env can boot the whole app as-is.** `app/ai_chatbox.py` uses `list[dict] | None`
annotations, which need Python 3.10+, and every local env with Dash is 3.9. `import app.index`
raises `TypeError: unsupported operand type(s) for |`. To check a page locally, stub
`sys.modules['app.ai_chatbox']` (with `ask_ai` / `build_context`) before importing `app.index`.
Heroku runs 3.11, so it's fine there.

⚠️ **Local pandas is 1.3.5; `requirements.txt` pins 2.2.3.** Local and Heroku are
not the same pandas major. `groupby().apply()` — still used by `ai_chatbox.build_context()`
— changed behaviour between those versions (the pages avoid it: plain sums / `agg` only). A frame shape that works locally is
not proof it works live.

### Always run from the repo root

**Nothing in this repo bootstraps `sys.path`.** Scripts import as
`from shared.my_functions import ...` and `from pipeline.my_time_series import ...`,
which only resolve with the repo root on the path. `python pipeline/historicals.py`
puts `pipeline/` on the path, not the root, and fails on import. Use:

```bash
python -m pipeline.historicals
```

Scripts reading `oauth2.json` do so by **relative** path (`my_team_stats.py`,
`free_agents_yahoo_basketball.py`), which is a second reason the root must be cwd.

### Database and env vars

MySQL/MariaDB, schema `basketball`. **The same credentials are read under two
different names depending on the layer** — and unlike the baseball repo, there is
**no fallback**:

| | names it reads |
|---|---|
| `pipeline/*` (every script, each building its own `config` dict) | `sports_db_admin_host` / `_user` / `_pw` / `_port`, database literal `'basketball'` |
| `shared/config.py` → `app/*` | `basketball_host` / `basketball_user` / `basketball_pw` / `basketball_port` / `basketball_db` |

`shared/config.py` reads **only** the Heroku names; the dev block is commented
out. So **running the app locally needs the `basketball_*` names set locally too**,
even though every pipeline script wants the `sports_db_admin_*` ones. Both sets
must exist on this machine.

Other env vars: `season_start` / `season_end` (consumed by `shared/data_imports.py`
to split current season from history), `season_year`, `leagueid` / `espn_s2` /
`swid` (ESPN auth), `ANTHROPIC_API_KEY`.

---

## Commands

```bash
# the app, locally — mirrors the Procfile
gunicorn app.index:server -t 120 --preload --workers 1 --threads 4

# one pipeline script
python -m pipeline.historicals

# deploy
git push heroku main
```

- **Live:** https://fantasy-basketball-team-dash-aef016454ed4.herokuapp.com/
- **Procfile:** `web: gunicorn app.index:server -t 120 --preload --workers 1 --threads 4` (one process: two workers each held a copy of the data, 745 MB on a 512 MB dyno); `runtime.txt` is
  python-3.11.9. Remotes: `origin` (GitHub `francisco-avalos/fantasy_basketball`)
  and `heroku` (`fantasy-basketball-team-dash`). Heroku serves the last **pushed**
  commit — local edits change nothing until committed and pushed.
- There are **no tests** and no linter config in this repo. Don't invent a test
  command; verify by running the script or the app.

⚠️ **`python -m app.index` does not work.** The `__main__` block calls
`app.run_server(debug=True)`, but `app` is the *package* (bound by
`import app.callbacks`), not the Dash instance — which is `app_inst`. It raises
`AttributeError`. Use gunicorn, or fix the block to `app_inst.run_server(...)`.

⚠️ **`pipeline/run_scripts.py` runs each script as `python -m pipeline.<name>`** with
`cwd` set to the repo root and the current interpreter (`sys.executable`), so it works from
any directory. It used to call bare filenames (`'advanced_stats.py'`), which failed with
"No such file or directory". `--list small|full` skips the "Execute Free Agents Script?" prompt
(small = without `free_agents_yahoo_basketball`; with no flag it still asks, and refuses to run
without a terminal). Every step's exit code is checked and the script **exits 1 if any step
failed**, listing them. `chime` is skipped under `CI=true` or when it isn't installed.

**Nightly on GitHub Actions:** `.github/workflows/nightly-pipeline.yml` runs
`python -m pipeline.run_scripts --list small` at 15:17 UTC, 7:17 AM PST / 8:17 AM PDT, best-effort: GitHub can start it hours late (and on demand: Actions → Nightly pipeline →
Run workflow) on `ubuntu-24.04` (not `ubuntu-latest`: 26.04 has no prebuilt Python 3.9), against RDS. Python 3.9 from `requirements-pipeline.txt` (pinned from
this env, installed `--no-deps`; torch from the CPU index). The 3.11 venv for the prosports injury scrape
(`PROSPORTS_PYTHON`) and the `ghcr.io/iamyegor/unflare` image step are commented out since 2026-12-29 (the
NBA report needs neither; the local `unflare` container is an arm64 build from `~/Downloads/Unflare-main`). DB / ESPN / Anthropic credentials are
repo **secrets**, season dates repo **variables** (the workflow header lists them). `mlflow/` and the two
`tmp_data` state files ride in the Actions cache between runs, so the runner's MLflow store and
`deep_cache` are **separate from this laptop's**. GitHub evicts a cache entry after 7 days unused, so they
are also mirrored to S3 after every run (`s3://fantasy-basketball-mlflow-fa/mlflow/runner/store/` = `mlflow/`,
`state/` = the two files) and restored from there when the cache comes back empty; the `from_s3` dispatch
input forces that path to test a restore. Access is GitHub OIDC → IAM role `github-fantasy-basketball-mlflow`
(trusted for `repo:francisco-avalos/fantasy_basketball:ref:refs/heads/main`, inline policy limited to
`mlflow/runner/*`); repo **variables** `AWS_ROLE_ARN`, `MLFLOW_S3_BUCKET`, `AWS_REGION`, no AWS keys stored.
The bucket is versioned with a 30-day noncurrent-version expiry. OIDC credentials last 1 h, so the workflow
fetches them again before the backup (a retrain day runs ~1.5 h). The backup uses `--delete` (mirroring what
`mlflow_retention` pruned) only when the run started from a restored store, so an empty store can't wipe it.
The restore-side AWS steps are `continue-on-error`: an AWS problem never blocks the data refresh. An optional `HEROKU_API_KEY` secret makes it restart
the dyno afterwards. The repo is public: run logs are public too (secret values are masked).
After the pipeline, a **Model health (injury curves)** step runs `python -m pipeline.injury_drift_monitor`
(`!cancelled()`, `continue-on-error`): it never fails the run, and it writes the "Model health" block to the
run summary plus a `::warning` annotation per alert (see **Injury drift monitoring**). A second step,
**Model health (points forecasts)**, runs `python -m pipeline.forecast_drift_monitor` the same way (see
**Forecast drift monitoring**).

Both lists run `historicals.py` then `espn_player_positions.py` (positions + the day's ESPN injury
snapshot; slugs are matched against the box scores just loaded). After either list it runs the **injury
chain** (`run_injury_chain()`), with exit codes checked: `raw_nba_injury_history` (the NBA's official
injury report; a failed fetch is reported and the chain goes on with the stored reports), then
`injury_mapping --source blend`, then `injury_probabilities_basketball` if
the date in `tmp_data/injury_probabilities_last_run.txt` is 30+ days old (written on success; delete
it to force a refit), then `injury_player_curves` (every night). **`points_forecast.py` runs last**, after
the chain, because it reads the box scores, rosters, ESPN snapshot and injury episodes; it still runs when the
chain failed (with yesterday's episodes). Run `run_scripts.py` itself in `basketball-env-useme-v11052026`.
**Retired 2026-12-29:** the prosportstransactions scrape (`historical_basketball_injury_data_updated` in
`basketball-prosports-vclaude-env`, Docker + Unflare) is commented out in `run_scripts.py` and the workflow; it had
hit a Cloudflare challenge since 2026-11-24. `start_unflare` / `stop_unflare` are kept, unused. The notes below on
Unflare apply only if it's revived.
⚠️ **An open port 5002 doesn't mean Unflare is ready.** Docker accepts connections as soon as the
container starts, ~1 s before the Node server inside listens, and those requests are reset.
`pro_sports_transactions` logs the reset (`Unflare request failed: [Errno 54]`) but returns an
**empty page instead of raising**. `unflare_ready()` therefore waits for an actual HTTP response.

---

## The pipeline

Every ingest script follows the same shape: pull from an API or scrape, write a
CSV into `tmp_data/`, then `LOAD DATA LOCAL INFILE ... REPLACE INTO TABLE`,
then `os.remove()` the CSV. `allow_local_infile=True` is required in the
connection config for this to work.

| script | source | writes |
|---|---|---|
| `advanced_stats.py` | ESPN FA list × bbref advanced season totals | `advanced_stats` |
| `historicals.py` | basketball-reference box scores | `historical_player_data` |
| `my_team_stats.py` | ESPN + Yahoo rosters, bbref per-player season game logs | `live_espn_players`, `live_yahoo_players`, then `my_team_stats`, `my_team_stats_yahoo` (Yahoo half behind `YAHOO_ENABLED`) |
| `free_agents_yahoo_basketball.py` | Yahoo free agents + waivers | `live_free_agents_yahoo` |
| `free_agents_backfill.py` | ESPN FA list (`league.free_agents`) → slugs via `master_names_list_temp` → this season's rows of `historical_player_data` (run `historicals` first) | `live_free_agents` |
| `espn_player_positions.py` | ESPN fantasy player list (view `kona_player_info`, one request: slots, pro team, `injuryStatus`) | `espn_player_positions` (replaced), `nba_injury_status` (one snapshot per day, kept) |
| `high_level_nba_team_stats.py` / `_schedules.py` | bbref | `high_level_nba_team_stats`, `high_level_nba_team_schedules` |
| `injured_report.py` | requests + BeautifulSoup | `injured_player_news`, `injured_player_news_yh` |
| `historical_basketball_injury_data_updated.py` | prosportstransactions via Unflare; retired from the nightly run 2026-12-29 | `hist_player_inj` (history, frozen) |
| `injury_mapping.py` | `hist_player_inj` and/or `raw_nba_injury_history` + box scores → episodes; notes → taxonomy (regex, then Claude) | `player_injury_cycles` (blend), `nba_player_injury_cycles`, `injury_note_classification` |
| `injury_probabilities_basketball.py` | `player_injury_cycles` → survival models, champion on a holdout | `injury_probabilities`, `injury_model_evaluations` |
| `injury_player_curves.py` | `player_injury_cycles` → the published champion refit (~5 s), one curve per player out today | `injury_player_curves` |
| `raw_nba_injury_history.py` | the NBA's official injury report PDFs (`ak-static.cms.nba.com/referee/injury/`), the day's last report; nightly from `run_injury_chain` | `raw_nba_injury_history` (raw rows, one per player per report) |
| `injury_drift_monitor.py` | `player_injury_cycles` + `injury_probabilities` + box scores / schedules, weekly | `injury_model_monitoring`, `injury_model_evaluations` |
| `forecast_drift_monitor.py` | `points_forecasts` + `model_runs` + box scores, `nba_injury_status`, the forecast inputs; weekly (nightly in a season's first 30 in-season days) | `forecast_model_monitoring` |
| `nba_season_dates.py` | `season_dates.csv` as is (start, end, special_start, special_end as DATE); run by hand when the CSV changes, not in `run_scripts.py` | `nba_season_dates` (replaced) |
| `points_forecast.py` (+ `forecast_models.py`) | `historical_player_data` + `high_level_nba_team_schedules` + rosters | `forecast_roster`, `points_forecasts`, `model_runs`, MLflow in `mlflow/` |

`basketball-work.py` (1264 lines, hyphen in the name so it cannot be imported)
and `my_team_performance_dash.py` (965 lines, its own standalone matplotlib/Dash)
are **predecessors kept for reference**, not part of the live flow.

### Name mapping is the hard part

ESPN, Yahoo, and basketball-reference do not share player identifiers. The join
key everything funnels into is the **bbref slug** (`bbrefid` / `slug`, e.g.
`tatumja01`), and `basketball.master_names_list_temp` is the crosswalk.

- **ESPN → bbref** goes through `basketball_references_players.BBRefName` on an
  exact name match, plus `unidecode` + suffix-stripping helpers.
- **Yahoo → bbref** has no id to join on at all. `shared/data_imports.yahoo_query_paused`
  (the old Yahoo screener query, kept for reference) splits the Yahoo display name in SQL with nested
  `SUBSTRING_INDEX` calls to derive first / last / suffix and matches those three against
  `master_names_list_temp`. It is fragile by construction — a new player whose
  name shape the splitter mishandles silently produces **no rows**, not an error. The live
  `yahoo_query` avoids it while `live_free_agents_yahoo` is stale (see the screener section).
- `shared/my_functions.py` holds the cleaners (`clean_string`,
  `remove_name_suffixes`, `remove_jr`, …). `sql_files/FA_Stats_Mapping_Overview.sql`
  documents which fields each source actually exposes — read it before inventing
  a new join.

⚠️ **There are two copies of the helper module.** `shared/my_functions.py` is
canonical. `pipeline/my_basketball_funcs.py` is an older, larger copy that still
contains baseball leftovers (`get_mlb_team_name_designations`) and is imported by
exactly one script — `advanced_stats.py`. Add new helpers to `shared/`.

### The injury chain

```
hist_player_inj ─┐
historical_player_data (box scores) ─┼─ pipeline/injury_mapping.py ─> player_injury_cycles ─┐
injury_note_classification ──────────┘        (+ injury_note_classification)                 │
                          pipeline/injury_probabilities_basketball.py <──────────────────────┘
                                         └─> injury_probabilities ─> app (Injuries tab)
```

Both scripts need **`basketball-env-useme-v11052026`** (lifelines, anthropic,
scikit-survival). The old SQL procedure `health_cycle_backfill_proc` is retired:
its file is in `archived/sql_files/` (gitignored) and the `CALL` in
`sql_files/scratch.sql` is commented out. Don't revive it. The procedure still
exists in the database (both `basketball` and `baseball` schemas), but nothing calls it.

**`injury_mapping.py`** builds one row per **injury episode**:
- An episode **opens** on an "out" row. `(DNP)` single-game rows, fines and coach
  rows are skipped.
- It **closes** at the earlier of an activation row or the player's **first box-score
  game** after the out date. The transaction log often never records the return.
- A second out row while the episode is open:
  - same body region, or a vaguer or updated note: the same episode;
  - different region, illness or non-medical: the open episode is **censored**
    (`concurrent_injury`) and a new one opens with `concurrent=1`;
  - a league-wide box-score hole in between: censored (`data_gap`).
- Episodes are also censored when never closed (`open`), and past the end of the
  following season (`max_follow_up`).
- Duration is **in-season days** from `season_dates.csv` via
  `shared/season_calendar.py`. Every day between a season's start and end counts,
  game or not. The offseason doesn't.
- Labels come from the **first** note (or a detailed note within 3 days of a
  generic one).
- Names map to bbref slugs by name variants plus career overlap (~99% of rows).
- Rows before 2000-10-31 (no season dates, no box scores) are dropped.

The note taxonomy is fixed, in `shared/injury_taxonomy.py`: category, body region,
injury type and non-medical reason; a curve group is e.g. `knee:sprain`. Regex labels
~96% of rows. The rest go to Claude (`LLM_MODEL`, JSON schema, cached in
`tmp_data/injury_note_llm_cache.json`). Labels persist in
`injury_note_classification`; set `reviewed=1` or `source='manual'` there to
pin a correction, since the pipeline never overwrites those rows.
`--dry-run` / `--no-llm` / `--audit N` are the flags.

**Two sources** (`--source blend|prosports|nba`, default `blend`, 2026-12-29). The NBA report is turned into
the same out / returned rows (`nba_events`), so both run through one builder:
- **NBA out row:** the first game he missed while listed Out, or Doubtful / Questionable and he didn't play;
  again when the reason changes. "(DTD)" when any report had him Questionable / Doubtful for that game.
  "Return to Competition Reconditioning" continues the open absence. G League rows are skipped.
- **NBA return row:** the first team game with a filed report that no longer lists him (he plays within 21
  days), or one where he's Available / Probable and sits. Those closures are `end_reason='report_cleared'`.
- **Tables:** `nba_player_injury_cycles` = report episodes only (2021-10-19 on); `player_injury_cycles` =
  prosports episodes starting before 2021-10-19 (`BLEND_CUTOVER`, the first report) + report episodes after;
  a report episode inside a prosports episode still open at the cutover is dropped. Column `source` says which.
  Needs `sql_files/migrations/2026-12-29_nba_injury_cycles.sql` (run 2026-12-29; it saved the prosports-only
  table as `player_injury_cycles_prosports_20261229`).
- **Why a cutover, not a merge** (comparison 2026-12-29, 2021-10-19 → 2026-11-23): 96% of prosports
  episodes have a report counterpart, 96% start within a day, regions agree 98.5%. The report adds 1,287
  episodes (rest, not with team, trade pending, one-game absences) and has no out-for-season /
  out-indefinitely / stated-window wording, so those covariates are 0 for every episode from 2021-10-19 on.
  The cutover is also the model's reference era (2021+).

**`injury_probabilities_basketball.py`**:
- Fits four candidates on seasons before 2023 and scores them on 2023+:
  KM per group, log-normal AFT, Weibull AFT, and spline PH (Royston-Parmar).
- Metrics: IPCW Brier and integrated Brier, C-index, and calibration against KM.
- Covariates: group, era, out-for-season / out-indefinitely / stated window,
  surgery, DTD, concurrent, age, injury history, an empirical-Bayes player
  frailty, and `pre_mpg_10` (minutes per game in his last 10 games within 365 days
  before the episode, written by `injury_mapping.py`; centred at 20, clipped 0–40,
  missing flagged). Bench players miss games for non-injury reasons too, so their
  episodes looked longer. Holdout with it: IBS 0.0801 → 0.0796, C-index 0.6245 → 0.6311.
  The published population curves use `pre_mpg_10` = max(his value, 20), i.e. a rotation player.
- Refits the lowest-IBS model on everything (log-normal AFT as of 2026-11-08), then checks its published curves
  against each current-era group's Kaplan-Meier at days 7 / 14 / 30 (groups with 40+ episodes): mean gap > 0.10
  or any group > 0.35 rejects it and the next model on the holdout is tried (`curves_ok`). Spline PH won the
  holdout on the blended episodes on 2026-12-29 but its full refit diverged (every median 3 days, mean gap 0.13);
  log-normal passed at 0.067. With `--champion` the check only warns.
- Writes one population-average curve per group at the current era, days 0–150,
  with `DELETE` + `INSERT` in one transaction.
- `injury` now holds a curve group (`knee:sprain`, `injury:other`,
  `unspecified`), with `n_episodes` and `model` columns. The app reads it as
  `injury_curves_qry` (numeric) and `inj_prob_qry` (percent text, for the AI
  context).
- Records every candidate's holdout scores (`source='refit_holdout'`) and one
  `source='refit'` row naming the published champion in `injury_model_evaluations`.
  These used to live only in the overwritten `tmp_data/injury_model_comparison.csv`.
  A failed write there is printed, never fatal.

**`injury_player_curves.py`** (nightly, from `run_injury_chain`): refits the champion named by the latest
`refit` row (`fit_champion`, else log-normal AFT) and writes one curve per player with an injury episode open
today, from **that absence's own inputs** (group, stated window, surgery, DTD, age, history, frailty,
`pre_mpg_10`), days 0–150 from the episode start, to `injury_player_curves` (replaced every run; ~70 players).
The Injuries tab draws it next to the group curve; `points_forecast` uses it for "back by game k".

### The NBA injury report

`pipeline/raw_nba_injury_history.py` stores the league's official injury report as printed. Since 2026-12-29 it's
the injury chain's source (nightly from `run_injury_chain`; `injury_mapping` builds the episodes).
- **Source:** PDFs at `Injury-Report_YYYY-MM-DD_HH_MM{AM|PM}.pdf` (from 2025-12-22, every 15 minutes) or
  `_HH{AM|PM}.pdf` (hourly; the `_05PM` file is titled 05:30 PM). They exist back to 2021-10-19 and stay online.
- **Missing vs blocked:** a missing file is a 403 with S3's `AccessDenied` XML. Any other 403, or a 4th
  timeout / 429 / 5xx after 30 / 60 / 120 s waits, stops the run with exit 1.
- **What it fetches:** each report covers that day's and the next day's games, so the default `--slots last`
  (the day's last report, one request per day) gives each game a previous-night and a final status.
  `--slots last,17:00` adds the day-before deadline report.
- **Pace:** 4–6 s between requests. Offseason dates are never requested (regular season + 75 days).
- **Resume:** each report commits on its own; with no dates it resumes after the latest stored report.
- **Rows:** game date / time / matchup / team are carried down from their group. A team that hasn't filed is
  one row with reason `NOT YET SUBMITTED`. Available players often have reason `-`. The 15-minute era drops the
  `;` in reasons ("Left Thumb Sprain" vs "Left Thumb; Sprain").
- **Env:** needs `pdfplumber` 0.11.8, installed into `basketball-env-useme-v11052026` on 2026-12-03 (it added
  pdfplumber, pdfminer.six and pypdfium2; nothing else changed), all three pinned in `requirements-pipeline.txt`.
- **Loaded:** 2021-10-19 → 2026-12-28, every regular-season game day (backfilled 2026-12-29, 1,219 reports,
  ~130k rows, ~2 h at the scraper's pace). The 97 days with no report are All-Star breaks and June after the Finals.

### Injury drift monitoring

`pipeline/injury_drift_monitor.py` checks whether the published curves still describe recent
injuries. It runs every night from the workflow, but only does the checks when the last run is
7+ days old (`EVERY_DAYS`); otherwise it just prints the latest summary. It takes ~10 s.
Flags: `--force`, `--dry-run`, `--summary-only`. It needs
`sql_files/migrations/2026-11-20_injury_model_monitoring.sql` (run 2026-11-20). That migration
creates `injury_model_monitoring` (one row per check × unit × metric per run, `ok` / `alert` /
`info`) and `injury_model_evaluations`, and backfills one `refit` row dated by
`injury_probabilities`' last write (2026-11-15). Without the tables it prints a note and exits 0.
`sql_files/migrations/` is gitignored, so the file is local only.

The four checks:
- **data_quality**: the NBA injury report and box scores are fresh in season (>2 / >2 days is an alert).
  It also flags game days in the last 60 days with no box scores or no same-day NBA report, and an
  unmatched-episode share above 2%. (It read `hist_player_inj` until 2026-12-29.)
- **season_backtest**: fits the published model on seasons before the latest completed one and
  scores that season. Alert if IBS rises >10% over the previous season's backtest, or calibration
  MAE is >0.06. C-index is info only. Rows go to `injury_model_evaluations` as `season_backtest`.
- **calibration**: KM of episodes started in the last 365 days vs the mean published S(t), at
  days 7 / 14 / 30. Units are groups with ≥40 episodes, then `<region>:* (pooled)`, then
  "everything else (pooled)". A time is skipped below 10 at risk. Alert when the gap is >0.10
  **and** the curve is outside the KM 95% CI.
- **mix_labels**: the last 90 days vs the latest completed season. It checks PSI of category and
  curve group (>0.2), the out-indefinitely / stated-window / surgery / DTD rates (beyond ×2
  either way), the LLM-labelled share (>15%) and the unspecified share (>10 pp).

Results go to `$GITHUB_STEP_SUMMARY` as "Model health: injury survival curves", with up to 10
`::warning` annotations. The app badge reads the same table.

⚠️ **The first run (2026-11-20) alerted, and part of it is label drift, not injuries.** Recent
episodes come back faster than the curves say at day 7 for foot/knee unspecified, illness and
shoulder (observed below the curve by 0.13–0.15). The mix check found recent notes tagged
"(DTD)" in 69% of episodes vs 29% in 2025-26, and out-indefinitely ×10.9. 2025-26 tagged DTD far
less than 2024-25 or 2026-27, so the reference season itself is the odd one. Seasonality is small:
PSI between a season's first 90 days and the whole season was 0.05. Check the labels before
refitting on a calibration alert.

⚠️ **Both scripts need `sql_files/migrations/2026-11-08_injury_episodes.sql` run
once first.** It renames the old table to `player_injury_cycles_legacy`, creates
the new `player_injury_cycles` and `injury_note_classification`, and adds two
columns to `injury_probabilities`. Before that, `--dry-run` works and a real
run exits without changing anything.

⚠️ **The spline PH model is fitted on in-season days + 1.** lifelines builds its
spline baseline on log(T), and it goes non-monotone (survival back up to 1) with
same-day returns at T < 1. The fit diverged before the shift. If you change the
time scale, re-check that model's curves.

⚠️ **The prosportstransactions scrape needs a local Unflare container running.**
`shared/injury_pipeline.py` points `_StrictUnflareHandler` at
`http://localhost:5002/scrape` and builds the handler **once at import time** so
the Cloudflare clearance cookie is reused. Before running the injury script:
`docker start unflare`. Each day is committed individually, so a re-run resumes
from `MAX(day)`.
⚠️ The library's `UnflareRequestHandler` returns `None` on **every** failure, and `Search` turns that into
an empty frame, which looks exactly like a day with no transactions. So a failed day was skipped, and once
a later day loaded, resume-from-`MAX(day)` never revisited it (2026-10-28, 15 rows, lost this way).
`_StrictUnflareHandler` raises on `None` or a Cloudflare challenge page instead, so `_fetch_page` retries
(10 / 20 / 40 s) and the script halts. A genuinely empty day still comes back as HTML with no table
(`No tables found`) and is skipped. The script turns on `logging` so the library's reason is printed, and
the workflow prints `docker logs unflare` when a run fails.

### The model stack (points forecasting)

```
pipeline/forecast_models.py   features, 15 models, rolling-origin backtest, champion rules
pipeline/deep_models.py       TFT + DeepAR per position (pytorch-forecasting), weekly-cached models
pipeline/points_forecast.py   the runner: MySQL in, MySQL + MLflow out (a few min on cached deep models,
                              ~1.5 h on a week's retrain day)
```

Run in `basketball-env-useme-v11052026`, after `pipeline.historicals`:
`python -m pipeline.points_forecast` (`--dry-run`, `--no-mlflow`, `--players slug,slug`,
`--deep auto|retrain|load|skip`).
Needs `sql_files/migrations/2026-11-11_points_forecasts.sql` (run 2026-11-11) and
`2026-11-21_forecast_inputs.sql` (run 2026-11-20: `nba_injury_status`, `injury_player_curves`,
`player_injury_cycles.pre_mpg_10`, `points_forecasts.p_play / expected_points / play_note`). `run_scripts.py`
runs it last, after the injury chain.

- **Target:** points in each of the team's next 5 scheduled games (`high_level_nba_team_schedules`,
  UTC `start_time` converted to US/Eastern dates). Everything is in real points; nothing is scaled.
  `prediction` is **points if he plays**; `p_play` is the chance he plays and `expected_points` = the two
  multiplied (a missed game scores 0).
- **Team-game grid** (`player_grid`, `grid_features`): bbref lists only players who got on the floor, so a
  missed game had no row and DNPs were invisible. The grid has every team game in each team stint (the
  latest stint runs to today while ESPN lists him on that team), `played` = has a box score. Missed games are
  tagged from `player_injury_cycles`: injury, non_medical, or unexplained (coach's decision, rest, G League,
  an unlogged DTD). 126,918 rows, 33% missed. Horizons are team games, so XGB's `h` and `min_lag5` now mean
  the h-th **team** game in training, backtest and forecast (they used to count games played).
- **Playing time** (`fit_play_model`, `play_backtest_and_fit`): an XGBoost classifier, direct multi-horizon
  (targets ≤ 21 days ahead), from the open episode (days out, DTD, out-for-season / indefinitely, stated
  window left), runs of missed and unexplained games, games played of the last 5 / 10, minutes, games since
  return, b2b. Backtest models at the same cutoffs as XGB. Roster backtest Brier 0.110 vs 0.141 for "share
  of last 10 played", AUC 0.635. Champion MAE over every team game: expected points 6.64 vs 6.79 assuming
  he plays. `play_forecast` then applies **today's ESPN status** as caps (no status history to train on
  yet): OUT / SUSPENSION → each game ≤ P(back by that game | out today) from his `injury_player_curves`
  curve, and game 1 ≤ the historical OUT rate (17%); DAY_TO_DAY → game 1 ≤ the historical day-to-day rate
  (46%, `status_play_rates`); ACTIVE while the transaction log still has an episode open → the episode is
  ignored (the log lags a return). A snapshot more than a day old is not used. `play_note` says why.
- **Models:** baselines NAIVE, SEASON_MEAN, MEAN_10, SES; statistical ETS_DAMPED, THETA, ARIMA
  (KPSS for d, then p,q ≤ 2 by AICc), ARIMAX (ARMA errors + inputs), LOCAL_LEVEL (Kalman), NEGBIN
  (count GLM + inputs, recency-weighted), MIN_X_PPM (minutes × points per minute), MIN_X_PPM_EB (pts/min
  shrunk toward the player's longer-run rate, then toward the position average); ML **XGB**: one
  XGBoost per position group (PG/SG/SF/PF/C from ESPN eligibility; a player is in every group they're
  eligible for), trained on every eligible player's games since 3 seasons ago, direct multi-horizon (h is
  a feature), `reg:absoluteerror`. A multi-position player gets the mean of their groups' models.
  DL **TFT** (quantile loss 10/50/90, median = point forecast) and **DEEPAR** (negative binomial, 200
  sample paths), one of each per position group, same segmentation, same cutoffs and origins as XGB.
  One step = one game played; up to 30 games of history per window; slug is a static embedding.
  Decoder (known) inputs: home, rest, b2b, opp_def, opp_pace, `min_lag5` (minutes EWM through the game
  5 before the target, so no future minutes leak), `tm_out_usg`. TFT's encoder also sees minutes,
  FGA/FTA/3PA, usage share, days since last game, `started`, `games_on_team`; DeepAR can only observe the
  target (its RNN needs identical encoder/decoder inputs). Backtest windows' decoders are the team's next 5
  games from the grid. `deep_models.SPEC` is **3** (2026-11-20), so the first nightly run after this deploys
  is a retrain day (~1.5 h).
  Target scale is per window, from its own history (`FlooredEncoderNormalizer`: TFT mean/std, DeepAR
  mean only, floored at 1 point). The SPEC-1 per-player `GroupNormalizer` froze each player's level at
  training time and lost the backtest to XGB by 0.35 pts while matching it on validation.
- **Inputs:** `min_lag5`, home, team rest days (capped at 4), back-to-back, `opp_def` = opponent
  **defensive rating** (points allowed per 100 possessions over its last 15 games minus the 30-day league
  average; points allowed per game also measured pace, correlation with `opp_pace` 0.63 → 0.16), `opp_pace`,
  and `tm_out_usg` = teammates out (sum of usage share × minutes share of teammates with an injury /
  non-medical episode open, plus at forecast time those ESPN lists OUT; `teammate_absence`,
  `teammates_out_now`). ARIMAX leaves `tm_out_usg` out (`EXOG`: it made ARIMAX worse, 6.27 → 6.30, too
  sparse for one series); NEGBIN uses it. XGB also gets usage share of team possessions (`usg_ewm`, not
  per-minute volume, which grew with pace), a starter proxy (`started_last`, `start_rate5`: top 5 on his
  team in minutes that game), and team-change features (`games_on_team`, `new_team`, `usg_ewm_team`;
  `ROLE_RESET` for a player traded since his last game). After a trade, MIN_X_PPM(_EB) project minutes from
  the new team's games once there are 3. ARIMAX / NEGBIN drop their inputs below 20 training games
  (`EXOG_MIN_TRAIN`: a near-constant column made NEGBIN explode to MAE 177,939). Opponent form is taken
  **as of the origin** in XGB rows; the per-player ARIMAX/NEGBIN backtest uses it as of the day before
  each game (a few days' look-ahead, documented).
- **Series:** regular-season games only (`season_calendar.is_in_season`), since last season's start
  (the whole 3-season window if fewer than 30 games).
- **Backtest:** the last 20 (+4 partial) games are origins; every statistical model is refit at each and
  forecasts the **team's** next 5 games after the origin, scored on the games he played (predictions for
  every game are kept for the expected-points score). This is a harder target set than before (XGB 5.73 →
  5.77 on the same code), so compare runs only from 2026-11-20 on.
  XGB / TFT / DeepAR backtest models train only on targets on or before a cutoff. A player's safe cutoff
  is the last game before their first origin (`player_cutoff`). One roster-wide cutoff (the earliest) was
  2025-10-24 on 2026-11-12, set by a long-injured player, against a median of 2026-03-10, so most players
  were scored by models 4–12 months stale. Now `backtest_cutoffs` picks up to `N_CUTOFFS = 3` cutoffs
  minimising total staleness in **in-season** days (exact DP), and each player uses the newest one at or
  before their own (`newest_cutoff`): mean staleness 117 → 15 in-season days. Each model's
  `params.backtest_cutoff` shows which one scored the player.
- **Champion:** the roster default is the best mean skill (1 − MAE/naive MAE) across players; a player
  switches to their own best model only if a Diebold-Mariano test (Newey-West, H−1 lags) beats the
  default at p < 0.10 / (number of challengers) — Bonferroni, because their best is the minimum of all
  of them. Without it 12 of 32 players "switched"; with it, 1.
- **80% range:** 10th/90th percentile of the model's own signed backtest errors (all horizons pooled;
  the roster's pooled errors when a player has fewer than 15). TFT / DeepAR use their own 10/90
  quantiles instead when those cover 70–90% of the roster's backtest actuals (else the error range).
- **Forecast log:** `points_forecasts` keeps every run (`DELETE` + `INSERT` for today's `run_date` only),
  so the page's "Live MAE" joins it to `historical_player_data` on `(slug, game_date)`.
- **MLflow:** `mlflow/mlflow.db` (SQLite) + `mlflow/artifacts/` (gitignored). One parent run per
  execution, nested runs per player (metrics per model, params JSON) and per position model; the five
  XGBoost models are registered as `points_xgb_<POS>`; TFT / DeepAR as `points_tft_<POS>` /
  `points_deepar_<POS>`, only on runs that retrained them. Browse with
  `mlflow ui --backend-store-uri sqlite:///mlflow/mlflow.db`. Statistical models are **not** pickled:
  they refit in milliseconds, so only their parameters are stored (`model_runs.params`).
- **Retention** (`pipeline/mlflow_retention.py`, called by `points_forecast` after it writes; a failure is
  only printed): for every `points_*` registered model, keep the newest 30 versions, the last version of
  each ISO week for 52 weeks (tagged `retention=weekly`), and any version with an alias (set one to pin a
  version forever). Every other version is deleted from the registry along with its
  `artifacts/<run_id>/artifacts/model` folder; the run (params, val MAE, feature importance) stays.
  Steady state ≈ 80 versions × 5 positions, ~400 MB, instead of ~1.8 GB a year of nightly XGBoost.
  It only deletes inside `mlflow/artifacts/` (the runner's version sources are `/home/runner/...` paths, so
  it falls back to `<artifacts>/<run_id>/`). `python -m pipeline.mlflow_retention --dry-run [--keep N]`.
- ⚠️ xgboost on this arm64 env needs `libomp.dylib`; the base conda is osx-64 and can't install
  `llvm-openmp`, so `<env>/lib/libomp.dylib` is a symlink to `sklearn/.dylibs/libomp.dylib`. Installing
  mlflow bumped `protobuf` past mysql-connector 8.1.0's pin; it's back at 4.21.12 (pip warns about
  databricks-sdk, which only the Databricks backend uses).
- **Deep-model cache:** `mlflow/deep_cache/{tft,deepar}_<POS>_{final,backtest0,backtest1,backtest2}.ckpt`
  + `.json` metadata (`backtest<k>` = cutoff slot k). `--deep auto` reuses a checkpoint until it is 7 days
  old or `deep_models.SPEC` changes; a backtest slot is also retrained if the cutoff it was trained to is
  later than that slot's cutoff today (a roster change can move cutoffs back), which would leak scored
  games. A retrain day is ~1.5 h (3 backtest models + 1 final per position and type). Bump `SPEC` whenever inputs or
  architecture change. Training is CPU (`accelerator='cpu'`): MPS was >10× slower.
- ⚠️ **pytorch-forecasting gotchas** (1.4.0 / torch 2.8 / lightning 2.6, pip-installed into the env
  without touching pandas 1.3.5): `predict(trainer_kwargs=d)` `setdefault`s its callback **into `d`**,
  so reusing one dict makes every later call return a list; pass a fresh copy. torch ≥ 2.6 loads
  checkpoints `weights_only=True` and rejects the pickled loss; our own checkpoints load with
  `weights_only=False`. `GroupNormalizer(groups=…)` must name columns that are in `group_ids` (why
  `group_ids=['slug', 'series']`; backtest windows are pseudo-series `slug|k`). `EncoderNormalizer(center=False)`
  divides by the history mean with **no epsilon**, and the `softplus` transformation maps 0 points to
  log(eps) ≈ −16, hence the floored subclass and no transformation.

### Forecast drift monitoring

`pipeline/forecast_drift_monitor.py` scores every logged forecast once its game is played, against the error
its own run's backtest promised (`model_runs.mae_h<k>` at the forecast's horizon). It runs from the workflow
every night but only does the checks when the last run is 7+ days old, or every night in a season's first 30
in-season days. It takes ~15 s. Flags: `--force`, `--dry-run`, `--summary-only`, `--since DATE`. It needs
`sql_files/migrations/2026-11-22_forecast_model_monitoring.sql` (run 2026-11-22: `forecast_model_monitoring`, the
same columns as `injury_model_monitoring`). Without the table it prints a note and exits 0.

What it scores:
- **Which runs:** only runs since the first one with `p_play` (2026-11-21, the team-game definitions). `--since`
  scores older runs too, for testing.
- **Which games:** game dates in the last 63 days, only games the team actually played and box scores are loaded for.
- **Repeats:** a game forecast at the same horizon by several runs counts once, from the latest run.
- **Weeks:** 7-day windows ending on the last box-score day, so the weekday the check runs doesn't matter.
- **Intervals:** bootstrap, resampling player-games (1000 draws).

Because the backtest is redone nightly and XGB refits nightly, staleness is mostly absorbed. A live error
above the backtest's usually means one of three things:
- an optimistic backtest: ARIMAX / NEGBIN see opponent form a few days ahead;
- a forecast-time-only input: `min_lag5` projection, ESPN teammates out, status caps;
- a real change.

The checks (alerts need 30 player-games in a week):
- **data_inputs**: box scores ≤ 2 days old, forecast run and ESPN snapshot ≤ 1 day, schedule covers the next week,
  roster positions missing ≤ 20%, PSI ≤ 0.2 of `min_lag5`, `min_ewm`, `usg_ewm`, `pts_ewm`, `opp_def`, `opp_pace`,
  `tm_out_usg`, `rest` (last 14 days vs everything before, league-wide, built with `points_forecast.load` + the
  `forecast_models` feature code).
- **live_vs_backtest** (the main one): live skill = 1 − MAE / NAIVE's MAE on the same forecasts vs the skill the
  backtest promised. Dividing by NAIVE cancels a hard week for every model. Alert: gap < −0.05 with the 95%
  interval below 0, in each of the last 2 weeks.
- **bias**: |forecast − points| mean > 0.75, interval on one side of 0, 2 weeks, same sign.
- **coverage**: 80% range outside 70–90%, 2 weeks.
- **ranking**: each model paired against the roster default (most players' champion) on the same
  player-games; alert if one beats it at p < 0.10 / (number of challengers) in each of the last 3 weeks.
- **playing_time** (last 14 days):
  - `p_play` Brier > 0.13, or a band 15 points off;
  - expected points no better than "assume he plays";
  - over 28 days, players ESPN listed OUT / DAY_TO_DAY on the run date: game-1 played rate vs the `p_play` given,
    > 10 points off. This is the only validation the status caps get.
- **season_start**: champion live / backtest MAE for players with no games last season, on a new team, or with
  < 10 games this season. Alerts (> ×1.25, interval above 1) only through in-season day 45.

Results go to `$GITHUB_STEP_SUMMARY` as "Model health: points forecasts", with up to 10 `::warning` annotations.
Page 1 shows a "Live check <date> · on track / drifting / collecting data" badge on the scoreboard. It reads
drifting on any model-check alert; data / input alerts only go in its tooltip.

⚠️ **The first run (2026-11-22) had nothing to score** (the first `p_play` run was 2026-11-21, and box scores
stopped at 2026-11-19). It alerted on two inputs:
- box scores 3 days old: Nov 20 and 21 games were never loaded;
- `opp_def` PSI 0.209, recent mean +1.66 vs 0.18. Early in a season a team's 15-game rolling defensive rating
  still includes last season's games, while the league average is 30 days of this season, so the feature runs
  high until about game 15. Weekly mean this season: +7.6 (opening week), +4.1, +2.7, +1.4, +0.3 (Nov 16-22).
  The alert clears by itself. XGB trains on earlier season starts that have the same offset, so it is not a
  forecast-time-only input, but a season-aware league average would remove it.

Scoring the older runs (`--since 2026-11-11`) worked end to end:
- XGB live skill +28% vs backtest +21% in the week to Nov 19;
- live MAE ×1.10 the backtest's, NAIVE's ×1.20.

**Retired 2026-11-11:** `base_model.py`, `machine_learning_models.py`, `model_pooling.py` and
`my_time_series.py` were moved to `archived/pipeline/` (gitignored, local copy only). The tables they fed
(`predictions`, `model_evaluation`) and the frozen display tables `myteam_next_5_games` /
`player_historical_web_app_display` (built by the retired `player_app_display` procedure, whose "next 5
games" were past games after `2024-04-04`) were **dropped**; CSV + DDL backups are in
`archived/retired_tables/`. Their 1.1 GB of per-player artifacts (`tmp_data/basketball_espn/`,
`tmp_data/basketball_yahoo/`) were deleted. Their bugs, for the record: ML and statistical MAEs were compared
on different scales (0–1 vs points), the ML forecasts were fed the literal `[[1,2,3,4,5]]`, the smoothing
"forecasts" were `predict(1,5)` (the first five career games), "double exponential" had `trend=None`, the
rolling forecasts never saw test data, and the training query had no `ORDER BY`. The model-folder helpers in
`shared/my_functions.py` (`create_player_folder`, `is_statistical_model`, `prepare_predictions_table`, …) are
now unused.

---

## The Dash app

```
app/index.py        routes, gunicorn entry point (app.index:server)
app/dash_create.py  the Dash instance (app_inst) — keep minimal
app/landing.py      page0, the landing page
app/layouts.py      page1–page4 shells (pages 1–3 are stubs over predictions / screener / team_performance)
app/callbacks.py    the free-agent + roster data load, the shared pool, page 4's callbacks
app/predictions.py  page 1 in full: forecast chart, next 5 games, scoreboard, parameter cards
app/screener.py     page 2 in full: ranked table, player drawer, My needs view, callbacks
app/team_performance.py  page 3 in full: data prep, figures, tabbed layout, callbacks
app/ai_chatbox.py   Anthropic client, context builder, system prompt
```

| route | page | content |
|---|---|---|
| `/` (and anything unrecognised) | `page0` | landing |
| `/apps/fantasy-predictions` | `page1` | points forecast (Draft A): chart with opponents on future ticks, next 5 games, model scoreboard, fitted parameters |
| `/apps/free-agent-screening` | `page2` | free-agent screener: ranked table coloured by percentile, player drawer, My needs |
| `/apps/team-performance` | `page3` | three `dcc.Tabs`: Team overview, Player detail, Injuries |
| `/apps/ai-assistant` | `page4` | chatbox |

Theme is Bootstrap **DARKLY** plus Inter from Google Fonts, patched by
`assets/custom.css`. Dash auto-serves `assets/`, and `dash_create.py` points
`assets_folder` one level up from `app/` to reach it. In-file styling uses the
`corporate_colors` dict at the top of `layouts.py`.

### ⚠️ All data loads at import time, and the app is not a module boundary

`layouts.py` imports `app.team_performance`, `app.predictions` and `app.screener`, which all import
`callbacks.py`, so importing layouts executes callbacks first. `callbacks.py` builds the one
`pooling.MySQLConnectionPool` (`"sports_db_pool"`, `pool_size=5`) and runs the startup batch
(`data_imports.optimize_code()`), including `espn_query` / `yahoo_query` (~40k / ~60k rows, under 1 s each
since 2026-12-12; `espn_query` was a 10 s `UNION ALL` of ~80k rows before). It used to run twice per
boot: `layouts.py` had its own pool and an `optimize_code_layouts()` copy for the old screener's frozen
default heatmap and Player Checklist. Both are gone (2026-11-22).

`team_performance.py` then runs its own batch (`data_imports.team_performance_data()`:
league totals since `season_start`, injury curves, roster status, this season's
`hist_player_inj` moves) on the callbacks pool, and `screener.py` a small one (`screener_data()`: every
ESPN player's positions, the latest `nba_injury_status` snapshot). Boot is ~30 s locally. This is
why the Procfile carries `-t 120 --preload`.

⚠️ **Running ANY pipeline script changes nothing on the live site until the dyno
restarts** (`heroku restart -a fantasy-basketball-team-dash`, or Heroku's own
~daily cycling). The frames are module globals, never refreshed, with no cache
TTL — there is no "reload data" path short of a restart. A fresh table plus a
stale dyno is easy to mistake for a code bug: on 2026-10-30, `live_free_agents`
had 163 players all inside the last 10 days, while the dyno still served a
226-player snapshot from an older load. The screener's header line is the quickest tell: it shows the
free-agent count and "box scores through <date>" from the boot snapshot.


### Fantasy Predictions (page 1)

`app/predictions.py` owns the page (Draft A). It loads `forecast_page_data()` once at boot: the roster,
the latest `model_runs` and `points_forecasts` run, live scores of past forecasts, and ~15 months of the
rostered players' box scores. Filters: league, player, models (multi; the champion is always drawn, with
its 80% band), history window. Below the chart: next 5 games (rest / B2B, opponent defence rank per 100
possessions, **Plays** = `p_play`, champion forecast **if playing**, **Expected** = `expected_points`, and
the `play_note` above the footnote; the three columns appear once a run has written them), the scoreboard (backtest MAE, skill, MAE by horizon as a sparkline, live MAE, live ÷ backtest from 10+ games, red above
×1.15, and the **Live check** badge from `forecast_drift_monitor`, `forecast_health_qry`), and one parameter
card per selected model. Until the migration has run or a forecast run exists, the page shows a message.
The AI assistant's context gets the champion forecasts (`forecast_champion_qry`).

### Current Team Performance (page 3)

`app/team_performance.py` owns the whole page. Its layout is `filter_bar()` (league
ESPN/Yahoo + window season/30/14/7 days, both global) plus `tabs_body()`:

- **Team overview**: a player × 12-category heatmap. Cells show per-game values;
  colour is a z-score against **league rotation players** (≥3 GP, ≥20 MPG this
  season, from `league_totals_qry` over `historical_player_data`). FG%/FT%/3P% are
  ranked on volume-weighted impact (makes − league% × attempts) and TO is
  inverted. Below it, under one category picker: minute-weighted production,
  share of team for the latest week, and the weekly trend.
- **Position depth** (Team overview, below the heatmap; follows the league filter): one stacked block
  per player at each lineup slot they're eligible for, from `espn_player_positions.player_roles` (ESPN
  `eligibleSlots`, a Python list literal), one frame per league in `POSITION_ROSTER`:
  - **ESPN**: `espn_positions_qry`, joined to `live_espn_players`.
  - **Yahoo**: `yahoo_positions_qry`, joined to `live_yahoo_players`. This is ESPN's eligibility applied
    to the Yahoo roster: no Yahoo position data is stored, and Yahoo's own eligibility can occasionally
    differ. `espn_player_positions` strips name suffixes, so the join maps "Jaren Jackson Jr." by hand.
    Accents match anyway under MySQL's default collation.
  - The query must return the **`live_yahoo_players` spelling** as `name` (`l.name`), because
    `_positions()` looks roles up by the roster name. Returning `p.player_name` gives "Luka Doncic" for
    "Luka Dončić", and that player falls back to UTIL only.

  Slots per league are `POSITIONS` / `SLOTS`. ESPN: 1 each, UTIL 5, from the league's `lineupSlotCounts`.
  Yahoo: a placeholder of 1 each, UTIL 2, until the league's real lineup is confirmed. G and F slots can be
  added, since ESPN's eligibility lists include them. The caption is built from `SLOTS`. Injured = any
  non-healthy `injury_status`, so day-to-day counts; the toggle defaults to Exclude. `pipeline.espn_player_positions` writes every active ESPN player from one
  request to ESPN's fantasy player list (view `kona_player_info`, ~2 s; it used to be one `player_info`
  call + 4 s sleep per player, ~30 min; `get_pro_players()` has no injury status), names in the live-table
  spelling (suffixes stripped). Slugs for `nba_injury_status` match ESPN's **raw** full name
  (`remove_name_suffixes` turns "Jimmy Butler III" into "Jimmy Butler I"). A player without a row counts at
  UTIL only.
- **Player detail**: box + strip per player (last 5 games coloured), small
  multiples, and a hot/cold table (last 5 vs window average).
- **Injuries**: the players currently out, each a button that loads the matched
  `injury_probabilities` curve (grey dotted, "typical") and, when there is one, his own
  `injury_player_curves` curve (green), with a "day N" marker, plus key-day odds
  conditional on days already out, S(d+k)/S(d), from his own curve when there is one
  ("· fitted to this injury"). Next to "Injury outlook", a badge
  reads "Curves refit on <date> · calibration OK / drifting"
  (`model_health_badge`, from `injury_refit_qry` / `injury_health_qry`). It shows
  drifting on any calibration or season-backtest alert, with the details in its
  hover tooltip, and "not checked yet" when there's no monitor run. Its CSS class is
  `tp-health`, because `tp-badge` is already the "Out" chip.

The free-agent screener (page 2) uses the same per-player curves for free agents (`tp.fa_injury_odds()`, from
`fa_injury_curves_qry`: `injury_player_curves` joined to `live_free_agents.name_code`): chance back within
7 / 14 days given the days already out, and the median further days. They feed the table's injury chips and
the collapsed "Full injury outlook" table (`tp.injured_free_agents()`).

Injury **status** comes from `live_*_players.injury_status` (ESPN `injuryStatus` /
Yahoo `status`, written by `my_team_stats.py`). That column is added by
`sql_files/migrations/2026-11-07_live_players_injury_status.sql`. Until the
migration runs, `team_performance_data()` falls back to names only and the page
works out "out" from `hist_player_inj` instead (latest `relinquished` after the
last `acquired`). In that mode it prints `1054 Unknown column 'injury_status'`
twice at boot. Injury **type** and days out always come from `hist_player_inj`.
Once `injury_probabilities` holds group curves, the stint's latest note goes
through `injury_note_classification` (else the regex). It falls back from group to
`<region>:other`, then `injury:other`, then `unspecified`, and days out are counted
in in-season days (`days_since`). While the table still holds the old raw-note
curves, the legacy word-overlap matcher and calendar days are used
(`GROUP_CURVES` picks).

Group-bys there use plain sums/`agg`, never `groupby().apply()`, so the code
behaves the same on pandas 1.3.5 and 2.2.3. Don't put `'responsive': True` in the
graph config: Plotly then sizes each chart to its heightless card, the cards
collapse to 0 px and the charts overlap. Each figure sets its own height instead.

### The free-agent screener (page 2)

`app/screener.py` owns the page. Feature #2 lives in `aggregate()`. Under the default stat type
("Per game · minute-weighted", `weights`) it computes, per player, `sum(stat × minutes) / sum(minutes)` with
plain group sums. Percentages are the minute-weighted makes over the minute-weighted attempts. This is a
per-game stat where longer games count more, **not** production per minute. The other stat types:

- per game (`mean`);
- totals (`sum`);
- consistency (`std`): the per-game SD, not coloured.

- **Grouping:** players are grouped by **slug** (`espn_query` / `yahoo_query` now select it). The history
  rows carry bbref's spelling, so names can differ from the live one. The display name prefers the
  current-season spelling.
- **Source rows:** both leagues read `historical_player_data` only, regular-season games (inside a season's
  `nba_season_dates` window, or its special window) from the last 3 years, up to the current season's end.
  ESPN: players in `live_free_agents`. Yahoo: everyone with a game this season minus the Yahoo roster
  (`live_yahoo_players` via `master_names_list_temp`), a stand-in while `live_free_agents_yahoo` is stale.
  The current season is the latest `nba_season_dates` row that has started; neither query takes parameters.
  The old filter `NOT BETWEEN LAST_DAY(DATE_FORMAT(date, '%Y-04-%d')) AND ...` dropped every game on the
  31st of a month (`'2026-04-31'` is not a date, so `LAST_DAY` is NULL) and kept April play-in / playoff
  games; don't bring it back.
- **Windows:** 7 / 14 / 30 days and season use current-season rows. Prior seasons uses the history rows and
  "Last 3 years" (value `all`, labelled "All seasons" until 2026-12-12) uses every row, both within the
  queries' rolling 3 years.
- **Colour:** each stat cell is coloured by its percentile among free agents with 3+ games in the window (2+
  for 7 days; everyone if fewer than 10 qualify). TO and PF are inverted. FG% / FT% / 3P% are coloured and
  sorted on volume-weighted impact (makes − league% × attempts, `tp.LEAGUE_PCT`).
- **Scores:** Value = mean percentile over the 12 league categories (`tp.CAT_LABELS`). Fit (the My needs view)
  = mean percentile over the ticked categories. Those are pre-ticked with the roster's three weakest
  categories (mean `tp.zscores` vs league rotation players, season to date).
- **Sorting:** players under the games threshold are dimmed and sorted after everyone else.
- **Positions:** from `espn_player_positions` by `name_key` (that table strips suffixes; `live_free_agents`
  keeps them).
- **Injury chip:** today's `nba_injury_status` wins. ESPN "active" means healthy even when an episode is
  still open in the transaction log, as in `points_forecast`.
- **Player drawer:** compares the player with the weakest rostered player (lowest `tp.zscores` TOTAL) at one
  of his positions, per game over the same window. Prior / all seasons fall back to season to date.
  - Both leagues compare by position. `weakest_rostered()` reads the roster's positions from
    `tp.POSITION_ROSTER[league]`, the frames behind page 3's Position depth chart. Yahoo uses ESPN's
    eligibility applied to the Yahoo roster.
  - It falls back to the weakest player overall when no rostered player shares a position with him.
  - ⚠️ `screener.py` reads `tp.POSITION_ROSTER` directly: rename it in both files. It used to be
    `tp.ESPN_POSITIONS`, and renaming it only in `team_performance.py` broke the ESPN screener with a 500
    on 2026-12-02.
- **Clicks:** header sorts and row clicks are pattern-matching ids (`fa-sort`, `fa-row`). Re-rendered
  components arrive with `n_clicks=0` and are ignored, the same trick as `tp.select_out_player`.

---

## Hard-won gotchas

Each of these costs real time. Do not rediscover them.

- **`my_team_stats.py` rebuilds all four of its tables from scratch every run.**
  Per league it replaces the live table with the current roster, then replaces
  the stats table with this season's regular-season game log
  (`regular_season_player_box_scores`, one bbref request per player) for exactly
  the players in the live table. So dropped players vanish, new pickups get
  their whole season, and the first run with a new `season_year` wipes last
  season. There is no incremental `MAX(date)` loop any more. Everything is fetched
  before anything is written, and each table is replaced with `DELETE` + `INSERT`
  in one transaction (not `TRUNCATE`, which can't roll back), so a bbref failure
  leaves the old contents. The ESPN team is found by matching the `swid` env var
  to `team.owners[*].id`, **not** by list index (it used to be `league.teams[i]`,
  which drifted 11 → 10 → 9 → 4 and silently ingested other managers' rosters).
  Live-table names keep their old shape (ESPN suffixes stripped via
  `remove_name_suffixes`, Yahoo raw) because `base_model.py` /
  `machine_learning_models.py` / `model_pooling.py` join them to
  `basketball_references_players.BBRefName`. Stats rows store the **live-table
  spelling** in `name` (the app's Yahoo query filters on `name IN live_yahoo_players`)
  and resolve slugs via a loose `name_key()` against this season's
  `players_season_totals`, falling back to the crosswalk table.
- ⚠️ **Yahoo league keys are hard-coded in `free_agents_yahoo_basketball.py`**
  (`428.l.18598`, 2023-24). It calls `gm.league_ids(year=season_year)` and then
  **throws the result away** on the next line. `my_team_stats.py` already derives
  both keys: `gm.league_ids(year=season_year - 1)` (Yahoo labels a season by its
  **start** year; `season_year` is the end year) and `lg.team_key()` for the
  logged-in user's team. Do the same here instead of editing literals. Neither has
  run since Yahoo access lapsed, so treat the Yahoo path as untested.
- ⚠️ **`advanced_stats.py` TRUNCATEs before it fetches.** The table is emptied,
  *then* the ESPN FA list and the bbref advanced-totals scrape run. A rate-limit
  or auth failure leaves `advanced_stats` **empty**, and the app shows no error —
  just nothing. (`free_agents_yahoo_basketball.py` has the safe order: fetch
  first, then truncate and load.)
- ⚠️ **`execute_query_and_fetch_df()` swallows every exception**, prints it, and
  returns **`None`**. A failed query therefore surfaces far away as
  `TypeError: 'NoneType' is not subscriptable` inside whatever module-level code
  unpacks the dict — not as a database error. When the app dies at import with a
  `None` complaint, look at the printed line above it. The same helper reads
  `cursor.description` **after** the `with` block has closed the cursor; it works
  on mysql-connector 8.1.0 but will break on a connector that clears it.
- ⚠️ **Do NOT escape the `%` in `DATE_FORMAT`.** mysql-connector 8.1.0 substitutes
  parameters with `RE_PY_PARAM = re.compile(b'(%s)')` — a regex sub on `%s` only,
  **not** Python `%`-formatting. So `DATE_FORMAT(date, '%Y-04-%d')` sitting in the
  same query as a `%s` placeholder is correct as written (`yahoo_query_paused`,
  `sql_files/scratch.sql`). "Fixing" them to `%%Y` would change the SQL and corrupt the
  date comparison.
- **MySQL `DECIMAL` arrives as `decimal.Decimal` and will not do arithmetic with
  floats.** Frames are built from the cursor
  (`pd.DataFrame(result, columns=[col[0] for col in cursor.description])`) rather
  than `pd.read_sql`, which used to hide this. That is what
  `my_functions.convert_fields_to_float()` exists for — call it on any numeric
  columns you intend to compute with, not just the ones already listed.
- **`LOAD DATA` needs `OPTIONALLY ENCLOSED BY '"'`.** Every loader in this repo
  has it. Injury `notes` contain commas ("fined $25,000"); without the clause the
  row splits and every later column shifts.
  `historical_basketball_injury_data_updated.py` also names its target columns
  explicitly, so the load never depends on CSV column order — follow that.
- **`subprocess.call()` returns an exit code; it does not raise.** A `try/except`
  around it never fires — which is exactly why `run_scripts.py` reports success on
  scripts that failed. Check `returncode`.
- **Bare `except:` hides failures** — `run_scripts.py` and several ETL loops. When
  touching one, print the actual exception. `advanced_stats.py`'s per-player
  handler already does (`f'{fa} not captured — {type(e).__name__}: {e}'`).
- ⚠️ **basketball-reference-web-scraper fails SILENTLY when bbref changes its
  HTML** — a parser that can't find its table returns an empty list, not an
  error. bbref renamed the advanced-totals table `advanced_stats` → `advanced`;
  scraper 4.12.1 (what `basketball-env-useme` had) returns **0 rows for every
  season**, while 4.15.4 (pinned in `requirements-dev.txt`) parses it. In
  `advanced_stats.py` that surfaces as `KeyError: 'slug'` at the
  `main_free_agents_df['slug']` line — the frame is still the empty
  `pd.DataFrame()` because no lookup ever matched. Check the env's installed
  version against `requirements-dev.txt` before debugging the script. Box-score
  calls (`player_box_scores`, `regular_season_player_box_scores`) were unaffected
  as of 2026-11-05. A day with 0 box scores may just be a day with no games
  (e.g. Election Day 2026-11-03).
- ⚠️ **basketball-reference-web-scraper 4.15 added `plus_minus` to `player_box_scores`,
  just before `game_score`.** `historicals.py` used to `LOAD DATA` by position, so every
  `historical_player_data` row from 2025-10-21 to 2026-11-08 landed one column right:
  - `game_score` held plus/minus;
  - `points` held the rounded game score;
  - `season` held the computed points as text, e.g. `18.9999`.

  That broke this season's points in the screener and the prediction models' training data,
  and `espn_player_positions.py`'s `WHERE season = (latest season)`.
  `sql_files/migrations/2026-11-09_historical_player_data_repair.sql` recomputes points and
  game score from the counting stats and relabels every season by date. `historicals.py`
  now loads `HIST_COLS` by name, computes points exactly (`box_points`), and labels
  seasons with `season_calendar.season_label(day)`. **Any loader fed by the scraper should
  name its columns.** Also: `historicals.py` runs its ingest at import time, so never
  `import pipeline.historicals` to check it. Parse it with `ast` instead.
- **`free_agents_backfill.py` no longer scrapes per player.** It used to call
  `regular_season_player_box_scores` once per ESPN free agent with a 4 s sleep (~700 requests,
  ~50 min). Those games are already in `historical_player_data`, so it now runs one query (~3 s)
  and replaces `live_free_agents` with `DELETE` + `INSERT` in one transaction (`--dry-run` skips the
  write). The per-player scrape was also **silently returning 0 games for some players** (e.g.
  `drumman01` on 2026-11-10, with 9 games in the daily box scores), so ~36 free agents were missing.
  Trade-offs: a stat bbref corrects after `historicals.py` loaded that day isn't picked up, and
  `plus_minus` is NULL. **Names match this season's box-score names first** (`shared.my_functions.name_key`:
  accents, case, punctuation, Jr./II ignored), then a unique same-last-name nickname (Ron / Ronald), then
  the old `master_names_list_temp` substring rule. The crosswalk alone missed rookies and suffixed or
  accented names (46 free agents with games on 2026-11-10) and had wrong slugs (Taylor Hendricks listed
  as `hendrita01`; his games are `hendrta01`). Names that still match nothing, mostly retired players
  ESPN keeps listing, land in `tmp_data/non_shows_list.csv`. `name_key` has older copies in
  `my_team_stats.py`, `injury_mapping.py` and `team_performance.py`.
- **Basketball-reference rate-limits hard.** Scripts carry `time.sleep(4)` between
  requests; the comments in `advanced_stats.py` record the measured ceiling
  (~20 requests/min is where blocking starts). Don't lower the delays.
- ⚠️ **Incremental day-loops resume from `MAX(date) + 1`, so a skipped day is
  skipped forever.** Scripts that walk `pd.date_range(MAX(date)+1, yesterday)` and
  catch every exception per day treat "bbref returned 503" the same as "no games
  that day", move on, and load later days, so `MAX(date)` jumps past the hole. On
  2026-11-05 a Sports Reference outage ("Sports Reference is temporarily offline",
  Cloudflare 503 on every page) left 10 missing October/November days in
  `high_level_nba_team_stats` while 5 days in between loaded.
  `high_level_nba_team_stats.py` now catches `requests.exceptions.RequestException`
  separately and **`break`s**, so it halts at the first HTTP failure and the next run
  resumes there. An empty no-game day still surfaces as `KeyError: 'team'` (empty
  frame) and is skipped, which is correct. (`my_team_stats.py` no longer
  day-loops; it rebuilds per player, see above.) Other day-loops
  (`historicals.py`, …) have not been checked for the
  same hazard. **To backfill a hole**, uncomment the
  `last_data_date='YYYY-MM-DD'` override in the script's `else` branch and set it
  to the day before the gap. Re-loading days that already loaded is safe wherever
  the table's primary key includes `date` (`high_level_nba_team_stats` is
  `(team, date)`), because `LOAD DATA ... REPLACE` overwrites instead of
  duplicating. Remove the override afterwards.
- ⚠️ **`espn-api` 0.46 needs `year` as an `int`.** Its `EspnFantasyRequests` does
  `if year < 2018`, so passing the raw `os.environ.get('season_year')` string raises
  `TypeError: '<' not supported between instances of 'str' and 'int'`. 0.32 (the
  old `basketball-env-useme`) accepted the string, so this surfaced only after
  moving to `basketball-env-useme-v11052026`. Every live pipeline script that
  builds a `League(...)` now does `season_year=int(season_year)` (only the
  reference-only `basketball-work.py` and `my_team_performance_dash.py` don't);
  keep that in any new one.
- **Paths are repo-relative.** Pipeline scripts build CSV handoff paths from
  `shared.paths.REPO_ROOT` (which also creates `tmp_data/`), so any checkout works,
  including the GitHub Actions runner. They used to hard-code
  `/Users/franciscoavalosjr/Desktop/basketball-folder/...`; only the reference-only
  `basketball-work.py` / `my_team_performance_dash.py` still do. Don't add new
  absolute paths. `tmp_data/` is gitignored, and nothing on Heroku can read it.

---

## Three requirements files

- `requirements.txt` — **what Heroku installs**: Dash, Plotly, pandas,
  mysql-connector, `anthropic`, `beautifulsoup4`. No sports APIs, no statsmodels,
  no TensorFlow. The app cannot ingest or fit; that is deliberate.
- `requirements-dev.txt` — the local superset: adds espn-api, yahoo-fantasy-api,
  basketball-reference-web-scraper, statsmodels, scikit-survival, prophet,
  matplotlib/seaborn, scipy, sklearn. Loosely maintained: its pandas / espn-api pins
  don't match the working env.
- `requirements-pipeline.txt` — **what the nightly GitHub Action installs**: an exact
  `pip list --format=freeze` of `basketball-env-useme-v11052026` minus notebook / Dash /
  browser / test packages, installed with `--no-deps` (the env has two pin conflicts
  pip would refuse). Regenerate it the same way when the env changes.

⚠️ `Flask==2.2.5` / `Werkzeug==2.2.3` are pinned because **Dash 2.13 breaks on
Flask 2.3+**. Don't bump them without bumping Dash.

---

## Repo layout

```
app/              the Dash app (see above)
pipeline/         ETL + modeling scripts; run as `python -m pipeline.<name>`
shared/           config.py (creds/season dates), data_imports.py (every app
                  query), my_functions.py (canonical helpers),
                  injury_pipeline.py (Unflare / prosportstransactions)
sql_files/        table DDL (commented out in table_creation_definitions.sql),
                  the injury-cycle chain, and scratch/inspection queries
assets/           custom.css + images, auto-served by Dash
data/             BBRefIDs.csv, ESPNIDs.csv
notebooks/        exploration
tmp_data/         CSV handoffs + per-player model artifacts  (gitignored)
archived/         retired scripts  (gitignored)
*.ipynb           large exploration notebooks at the root  (gitignored)
```

`sql_files/table_creation_definitions.sql` holds the `CREATE TABLE` for ~28
tables, **all commented out** — it is the schema reference, not a runnable
script. Read it before guessing at a column.
