"""
The NBA's official injury report PDFs -> basketball.raw_nba_injury_history (raw rows, one per player
per report).

The league publishes the report as a PDF many times a day (hourly through 2025-12-21, every 15 minutes
since). Past reports stay online at fixed addresses, back to the 2021-22 season:

    https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-02_11_45PM.pdf   (15-minute era)
    https://ak-static.cms.nba.com/referee/injury/Injury-Report_2023-01-15_11PM.pdf      (hourly era)

An hourly-era file named _05PM is the report titled "05:30 PM". A report that doesn't exist comes back
as 403 with S3's own "AccessDenied" XML, which is how a missing slot is told apart from being blocked.

Each report lists that day's games and the next day's. So the day's **last** report holds the final
pre-game status of that day's games, plus an early status for the next day's: one request per day
gives two snapshots per game. --slots adds fixed times (e.g. 17:00, the day-before deadline report).

Raw rows only. Since 2026-12-29 this is the injury chain's source: run_scripts.py runs it nightly, then
pipeline/injury_mapping.py --source blend turns these rows into episodes (nba_player_injury_cycles, and
player_injury_cycles from 2021-10-19 on). hist_player_inj (prosportstransactions) is kept as history.

Columns kept as printed (whitespace collapsed): game_time "07:00 (ET)", team "Denver Nuggets",
player_name "Holmes II, DaRon", reason "Injury/Illness - Left Thumb; Sprain" (the 15-minute era drops
the ";"). Game date / time / matchup / team are printed once per group, so they're carried down to the
rows below them, across pages too. A team that hasn't filed yet is one row with player_name and
current_status empty and reason 'NOT YET SUBMITTED'.

Politeness: one request at a time, DELAY_S + up to JITTER_S seconds between every request (403s too),
and offseason dates are never requested. A timeout, connection error, 429 or 5xx waits 30 / 60 / 120 s;
a 403 that isn't S3's AccessDenied XML (i.e. a block page), or a fourth failure, stops the run with exit
code 1. Each report is committed on its own, so a re-run resumes where it stopped.

Needs pdfplumber (pip install pdfplumber==0.11.8; added to basketball-env-useme-v11052026 2026-12-03,
no other package changed).

Run from the repo root:
    python -m pipeline.raw_nba_injury_history                 # day after the latest stored report -> yesterday (ET)
    python -m pipeline.raw_nba_injury_history --start 2021-10-19 --end 2022-06-30   # backfill a range
    python -m pipeline.raw_nba_injury_history --slots last,17:00   # also the 5 p.m. report each day
    python -m pipeline.raw_nba_injury_history --dry-run       # fetch + parse + summary, no DB writes
    python -m pipeline.raw_nba_injury_history --parse FILE.pdf  # parse a local PDF and print it
    python -m pipeline.raw_nba_injury_history --create-table  # create the table and exit
"""
import argparse
import io
import os
import random
import re
import sys
import time
from datetime import date, datetime, timedelta

import mysql.connector as mysql
import pandas as pd
import pdfplumber
import requests

from shared.paths import TMP_DIR
from shared import season_calendar

BASE_URL = 'https://ak-static.cms.nba.com/referee/injury/'
TABLE = 'raw_nba_injury_history'
EARLIEST = date(2021, 10, 19)        # first season the PDFs exist for
FORMAT_CHANGE = date(2025, 12, 22)   # filenames gain minutes (_05_00PM) and the report goes to 15 minutes
PLAYOFF_DAYS = 75                    # days after the regular season's end that still get reports
DELAY_S, JITTER_S = 4.0, 2.0
BACKOFF_S = (30, 60, 120)
TIMEOUT_S = 30
EMPTY_WARN = 15                      # in-season dates in a row with no report: warn (format change? gap?)
USER_AGENT = 'Mozilla/5.0 (compatible; fantasy-basketball-pipeline/1.0; personal non-commercial use)'
PDF_DIR = os.path.join(TMP_DIR, 'nba_injury_pdfs')

# 'last' tries these slots in order and keeps the first that exists
LAST_SLOTS_NEW = ['23:45', '23:30', '23:15', '23:00']
LAST_SLOTS_OLD = ['23:00', '22:00', '21:00']
LAST_MIN_TIME = '21:00'              # a stored report at or after this time counts as the day's last

COLS = ['report_file', 'row_num', 'report_ts', 'page', 'game_date', 'game_time', 'matchup', 'team',
        'player_name', 'current_status', 'reason']
FIELDS = ['game_date', 'game_time', 'matchup', 'team', 'player_name', 'current_status', 'reason']
CARRY = ['game_date', 'game_time', 'matchup', 'team']
HEADER = ['Game', 'Date', 'Game', 'Time', 'Matchup', 'Team', 'Player', 'Name', 'Current', 'Status', 'Reason']
STATUSES = {'Out', 'Doubtful', 'Questionable', 'Probable', 'Available'}
NYS = 'NOT YET SUBMITTED'

DDL = f'''
CREATE TABLE IF NOT EXISTS basketball.{TABLE} (
    report_file     VARCHAR(80)  NOT NULL COMMENT 'PDF file name, e.g. Injury-Report_2026-12-02_11_45PM.pdf',
    row_num         SMALLINT     NOT NULL COMMENT 'row order within the report, from 1',
    report_ts       DATETIME     NOT NULL COMMENT 'report time from its title, US/Eastern',
    page            SMALLINT     NOT NULL,
    game_date       DATE         NULL,
    game_time       VARCHAR(20)  NULL     COMMENT 'as printed, e.g. 07:00 (ET)',
    matchup         VARCHAR(12)  NULL     COMMENT 'AWAY@HOME, e.g. DEN@PHI',
    team            VARCHAR(60)  NULL,
    player_name     VARCHAR(100) NULL     COMMENT 'Last, First as printed; NULL on a NOT YET SUBMITTED row',
    current_status  VARCHAR(20)  NULL     COMMENT 'Out / Doubtful / Questionable / Probable / Available',
    reason          VARCHAR(255) NULL,
    scraped_at      TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (report_file, row_num),
    KEY idx_report_ts (report_ts),
    KEY idx_game_date (game_date),
    KEY idx_player (player_name)
) DEFAULT CHARSET=utf8mb4
'''


class Blocked(Exception):
    """The site answered with something other than a PDF or S3's missing-file 403."""


# ---------------------------------------------------------------- database

def connect():
    return mysql.connect(host=os.environ.get('sports_db_admin_host'), user=os.environ.get('sports_db_admin_user'),
                         password=os.environ.get('sports_db_admin_pw'), port=os.environ.get('sports_db_admin_port'),
                         database='basketball')


def ensure_table(cn):
    cur = cn.cursor()
    cur.execute(DDL)
    cn.commit()
    cur.close()


def stored_reports(cn):
    """{report_file: report_ts} already in the table."""
    cur = cn.cursor()
    cur.execute(f'SELECT DISTINCT report_file, report_ts FROM basketball.{TABLE}')
    out = {f: ts for f, ts in cur.fetchall()}
    cur.close()
    return out


def write_report(cn, report_file, rows):
    """Replace one report's rows in a single transaction."""
    cur = cn.cursor()
    try:
        cur.execute(f'DELETE FROM basketball.{TABLE} WHERE report_file = %s', (report_file,))
        cur.executemany(f'INSERT INTO basketball.{TABLE} ({", ".join(COLS)}) VALUES ({", ".join(["%s"] * len(COLS))})',
                        [tuple(r[c] for c in COLS) for r in rows])
        cn.commit()
    except Exception:
        cn.rollback()
        raise
    finally:
        cur.close()


# ---------------------------------------------------------------- URLs and slots

def file_name(d, hhmm, new_format):
    """Injury-Report_2026-12-02_05_00PM.pdf (15-minute era) / Injury-Report_2023-01-15_05PM.pdf (hourly)."""
    t = datetime.strptime(hhmm, '%H:%M')
    hour = t.strftime('%I')
    ampm = t.strftime('%p')
    stamp = f'{hour}_{t.strftime("%M")}{ampm}' if new_format else f'{hour}{ampm}'
    return f'Injury-Report_{d.isoformat()}_{stamp}.pdf'


def candidates(d, slot):
    """File names to try for one slot on one date, in order. 'last' walks back from late evening."""
    new_first = d >= FORMAT_CHANGE
    if slot == 'last':
        new = [file_name(d, s, True) for s in LAST_SLOTS_NEW]
        old = [file_name(d, s, False) for s in LAST_SLOTS_OLD]
        # the other era's names last, in case the format date is off by a few days
        return (new + old[:1]) if new_first else (old + new[:1])
    hhmm = datetime.strptime(slot, '%H:%M').strftime('%H:%M')
    first, second = file_name(d, hhmm, new_first), file_name(d, hhmm, not new_first)
    return [first] if first == second else [first, second]


def slot_done(d, slot, stored):
    if slot == 'last':
        return any(ts.date() == d and ts.strftime('%H:%M') >= LAST_MIN_TIME for ts in stored.values())
    return any(f in stored for f in candidates(d, slot))


def in_window(d):
    """Regular season through PLAYOFF_DAYS after its end; never the offseason or preseason."""
    if d < EARLIEST:
        return False
    try:
        start, end = season_calendar.season_bounds(season_calendar.season_of(d))
    except Exception:
        return False
    return start.date() <= d <= (end + pd.Timedelta(days=PLAYOFF_DAYS)).date()


# ---------------------------------------------------------------- fetching

class Fetcher:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers['User-Agent'] = USER_AGENT
        self.last = 0.0
        self.requests = 0

    def _wait(self):
        gap = DELAY_S + random.uniform(0, JITTER_S) - (time.time() - self.last)
        if gap > 0:
            time.sleep(gap)
        self.last = time.time()

    def get(self, name):
        """PDF bytes, or None when the report doesn't exist. Raises Blocked when it should stop."""
        url = BASE_URL + name
        for attempt in range(len(BACKOFF_S) + 1):
            self._wait()
            self.requests += 1
            try:
                r = self.session.get(url, timeout=TIMEOUT_S)
            except requests.exceptions.RequestException as e:
                problem = f'{type(e).__name__}: {e}'
            else:
                if r.status_code == 200 and r.content[:5] == b'%PDF-':
                    return r.content
                if r.status_code in (403, 404) and b'<Code>AccessDenied</Code>' in r.content[:500]:
                    return None                                   # S3: no such file
                if r.status_code == 403 or r.status_code == 200:
                    raise Blocked(f'{name}: HTTP {r.status_code}, server {r.headers.get("Server")}, '
                                  f'{r.headers.get("Content-Type")}: {r.text[:200]!r}')
                problem = f'HTTP {r.status_code}'
                if r.status_code not in (408, 425, 429) and r.status_code < 500:
                    raise Blocked(f'{name}: {problem}: {r.text[:200]!r}')
            if attempt == len(BACKOFF_S):
                raise Blocked(f'{name}: {problem} after {attempt + 1} tries')
            print(f'  {name}: {problem}; waiting {BACKOFF_S[attempt]} s', flush=True)
            time.sleep(BACKOFF_S[attempt])


# ---------------------------------------------------------------- parsing

def _squash(s):
    return re.sub(r'\s+', ' ', s).strip()


def _header(words):
    """(column x boundaries, header bottom) from the 'Game Date ... Reason' line, or None."""
    for i, w in enumerate(words):
        if w['text'] != 'Matchup':
            continue
        line = sorted([v for v in words if abs(v['top'] - w['top']) < 2], key=lambda v: v['x0'])
        if [v['text'] for v in line] != HEADER:
            continue
        starts = [line[k]['x0'] for k in (0, 2, 4, 5, 6, 8, 10)]
        return [x - 3 for x in starts], max(v['bottom'] for v in line)
    return None


def _column(x, bounds):
    k = 0
    for i, b in enumerate(bounds):
        if x >= b:
            k = i
    return k


def _cell(ws):
    """Words of one cell, read line by line top to bottom."""
    ws = sorted(ws, key=lambda w: (round(w['top']), w['x0']))
    return _squash(' '.join(w['text'] for w in ws)) or None


def _split_band(ws, bounds):
    """A band normally holds one row. If it holds several status lines (a missing separator), split it."""
    status = sorted({round(w['top'], 0) for w in ws if _column(w['x0'], bounds) == 5 and w['text'] in STATUSES})
    if len(status) <= 1:
        return [ws]
    cuts = [(a + b) / 2 for a, b in zip(status, status[1:])]
    parts = [[] for _ in range(len(status))]
    for w in ws:
        mid = (w['top'] + w['bottom']) / 2
        parts[sum(mid > c for c in cuts)].append(w)
    return [p for p in parts if p]


def parse_report(pdf_bytes, report_file=None):
    """(report_ts, rows) from one report PDF; rows are dicts with FIELDS + page + row_num."""
    rows, report_ts, bounds = [], None, None
    carry = dict.fromkeys(CARRY)
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for pno, page in enumerate(pdf.pages, start=1):
            words = page.extract_words(x_tolerance=1, y_tolerance=2)
            text = ' '.join(w['text'] for w in words[:40])
            m = re.search(r'Injury Report:\s*(\d\d/\d\d/\d\d)\s+(\d\d:\d\d)\s*([AP]M)', text)
            if m and report_ts is None:
                report_ts = datetime.strptime(' '.join(m.groups()), '%m/%d/%y %I:%M %p')
            title_bottom = max([w['bottom'] for w in words if w['text'] in ('Injury', 'Report:')
                                and w['top'] < page.height * 0.2] or [0])
            hdr = _header(words)
            if hdr:
                bounds, top = hdr
            elif bounds is None:
                raise ValueError(f'{report_file}: no column header on page {pno}')
            else:
                top = title_bottom
            foot = [w['top'] for w in words if w['text'] == 'Page' and w['top'] > page.height * 0.8]
            bottom = min(foot) if foot else page.height
            data = [w for w in words if w['top'] > top + 0.5 and w['bottom'] < bottom - 0.5]
            if not data:
                continue
            # row separators: horizontal rules crossing the player-name column
            px = (bounds[4] + bounds[5]) / 2
            rules = sorted({round(l['top'], 1) for l in page.lines
                            if abs(l['top'] - l['bottom']) < 1 and min(l['x0'], l['x1']) <= px <= max(l['x0'], l['x1'])
                            and top < l['top'] < bottom})
            if rules:
                edges = [top] + rules + [bottom]
                bands = [[w for w in data if a <= (w['top'] + w['bottom']) / 2 < b] for a, b in zip(edges, edges[1:])]
            else:                                     # no rules: one band per text line
                tops = sorted({round(w['top']) for w in data})
                bands = [[w for w in data if round(w['top']) == t] for t in tops]
            for band in bands:
                for ws in _split_band(band, bounds) if band else []:
                    cells = {f: _cell([w for w in ws if _column(w['x0'], bounds) == i]) for i, f in enumerate(FIELDS)}
                    joined = _squash(' '.join(filter(None, (cells['player_name'], cells['current_status'], cells['reason']))))
                    if joined.replace(' ', '').upper() == NYS.replace(' ', ''):
                        cells.update(player_name=None, current_status=None, reason=NYS)
                    if not any(cells.values()):
                        continue
                    if cells['matchup'] and cells['matchup'] != carry['matchup']:
                        carry['team'] = None                  # a new game: don't carry the last team in
                    for f in CARRY:
                        if cells[f]:
                            carry[f] = cells[f]
                        else:
                            cells[f] = carry[f]
                    if not (cells['player_name'] or cells['reason']):
                        continue                              # a group label with nothing under it
                    if cells['player_name'] is None and cells['reason'] != NYS and rows:
                        # a reason line that spilled past its band: attach it to the row above
                        rows[-1]['reason'] = _squash(f"{rows[-1]['reason'] or ''} {cells['reason']}")
                        continue
                    cells['page'] = pno
                    rows.append(cells)
    if report_ts is None:
        raise ValueError(f'{report_file}: no "Injury Report: <date> <time>" title')
    for i, r in enumerate(rows, start=1):
        r['row_num'] = i
        r['game_date'] = datetime.strptime(r['game_date'], '%m/%d/%Y').date() if r['game_date'] else None
        r['report_ts'] = report_ts
        r['report_file'] = report_file
    return report_ts, rows


def check_rows(rows):
    """Warnings for rows that look mis-parsed (left in, so nothing is silently dropped)."""
    bad = [r for r in rows if r['reason'] != NYS and (r['current_status'] not in STATUSES or not r['player_name']
                                                       or not r['matchup'] or not r['team'] or not r['game_date'])]
    return bad


# ---------------------------------------------------------------- main

def eastern_today():
    return pd.Timestamp.now(tz='US/Eastern').date()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--start', type=date.fromisoformat, help='first report date (default: day after the latest stored)')
    ap.add_argument('--end', type=date.fromisoformat, help='last report date (default: yesterday, US/Eastern)')
    ap.add_argument('--slots', default='last', help="comma list of 'last' and/or HH:MM (24 h, ET); default 'last'")
    ap.add_argument('--dry-run', action='store_true', help='fetch and parse, no DB writes')
    ap.add_argument('--keep-pdfs', action='store_true', help=f'save each PDF under {PDF_DIR}')
    ap.add_argument('--parse', metavar='PDF', help='parse a local PDF, print its rows, and exit')
    ap.add_argument('--create-table', action='store_true', help='create the table and exit')
    args = ap.parse_args()

    if args.parse:
        with open(args.parse, 'rb') as fh:
            ts, rows = parse_report(fh.read(), os.path.basename(args.parse))
        df = pd.DataFrame(rows)[['page', 'row_num'] + FIELDS]
        with pd.option_context('display.max_rows', None, 'display.width', 250, 'display.max_colwidth', 60):
            print(f'{ts}  {len(rows)} rows'); print(df.to_string(index=False))
        bad = check_rows(rows)
        print(f'{len(bad)} rows look incomplete' + (':' if bad else ''))
        for r in bad[:20]:
            print('  ', {k: r[k] for k in FIELDS})
        return 0

    slots = [s.strip() for s in args.slots.split(',') if s.strip()]
    for s in slots:
        if s != 'last':
            datetime.strptime(s, '%H:%M')

    cn = connect()
    if args.create_table or not args.dry_run:
        ensure_table(cn)
        if args.create_table:
            print(f'basketball.{TABLE} ready')
            cn.close()
            return 0
    try:
        stored = stored_reports(cn)        # a dry run still reads it, so the default range resumes correctly
    except mysql.Error as e:
        if not args.dry_run:
            raise
        print(f'(dry run: {TABLE} not readable, starting from scratch: {e})')
        stored = {}

    end = args.end or (eastern_today() - timedelta(days=1))
    if args.start:
        start = args.start
    elif stored:
        start = max(ts for ts in stored.values()).date() + timedelta(days=1)
    else:
        start = season_calendar.season_bounds(season_calendar.season_of(end))[0].date()
    start = max(start, EARLIEST)
    if start > end:
        print(f'nothing to fetch: latest stored report is already {start - timedelta(days=1)}')
        return 0

    dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    todo = [d for d in dates if in_window(d)]
    print(f'{start} -> {end}: {len(todo)} in-season dates of {len(dates)}, slots {slots}'
          f'{" (dry run)" if args.dry_run else ""}', flush=True)
    if args.keep_pdfs:
        os.makedirs(PDF_DIR, exist_ok=True)

    fetcher = Fetcher()
    n_reports = n_rows = n_missing = n_bad = 0
    empty_run, t0 = 0, time.time()
    try:
        for d in todo:
            got_any = False
            for slot in slots:
                if slot_done(d, slot, stored):
                    got_any = True
                    continue
                found = None
                for name in candidates(d, slot):
                    if name in stored:
                        found = name
                        break
                    pdf = fetcher.get(name)
                    if pdf is None:
                        continue
                    if args.keep_pdfs:
                        with open(os.path.join(PDF_DIR, name), 'wb') as fh:
                            fh.write(pdf)
                    try:
                        ts, rows = parse_report(pdf, name)
                    except Exception as e:
                        print(f'  {name}: could not parse ({type(e).__name__}: {e}); skipped', flush=True)
                        n_bad += 1
                        found = name
                        break
                    bad = check_rows(rows)
                    if not args.dry_run:
                        write_report(cn, name, rows)
                    stored[name] = ts
                    n_reports += 1
                    n_rows += len(rows)
                    n_bad += bool(bad)
                    print(f'  {name}: {ts:%Y-%m-%d %I:%M %p}, {len(rows)} rows'
                          + (f', {len(bad)} incomplete' if bad else ''), flush=True)
                    found = name
                    break
                if found:
                    got_any = True
                else:
                    n_missing += 1
                    print(f'  {d} {slot}: no report', flush=True)
            empty_run = 0 if got_any else empty_run + 1
            if empty_run == EMPTY_WARN:
                print(f'  WARNING: {EMPTY_WARN} in-season dates in a row with no report (through {d}). '
                      'A filename format change, or a long break in the schedule?', flush=True)
    except Blocked as e:
        print(f'STOPPED: {e}\nThe site may be limiting requests. Re-run later; it resumes after the last stored report.')
        return 1
    finally:
        print(f'{n_reports} reports, {n_rows} rows{" (not written: dry run)" if args.dry_run else ""}; '
              f'{n_missing} slots with no report; {n_bad} reports with parse warnings; '
              f'{fetcher.requests} requests in {(time.time() - t0) / 60:.1f} min', flush=True)
        if cn is not None:
            cn.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
