"""
season_dates.csv (repo root) -> basketball.nba_season_dates, one row per season, as in the file.

Columns are the CSV's own: start, end, special_start, special_end (regular-season start / end;
the special pair is the 2019-20 bubble restart and the 2020-21 play-in, empty otherwise).
Dates are stored as DATE; empty cells as NULL. The table is created if missing, then replaced
with DELETE + INSERT in one transaction, so re-run it whenever the CSV changes.

Run from the repo root:
    python -m pipeline.nba_season_dates            # replace the table
    python -m pipeline.nba_season_dates --dry-run  # parse + print, no DB writes
"""
import argparse
import os

import pandas as pd
import mysql.connector as mysql

from shared.paths import REPO_ROOT

CSV = os.path.join(REPO_ROOT, 'season_dates.csv')
COLS = ['start', 'end', 'special_start', 'special_end']

DDL = """
CREATE TABLE IF NOT EXISTS basketball.nba_season_dates (
    `start`         DATE NOT NULL,
    `end`           DATE NOT NULL,
    `special_start` DATE NULL,
    `special_end`   DATE NULL,
    PRIMARY KEY (`start`)
)
"""


def read_csv():
    df = pd.read_csv(CSV, dtype=str)
    df.columns = [c.strip() for c in df.columns]
    if list(df.columns) != COLS:
        raise ValueError(f'unexpected columns in {CSV}: {list(df.columns)}')
    for c in COLS:
        df[c] = pd.to_datetime(df[c].str.strip(), format='%m/%d/%Y').dt.date
    if df[['start', 'end']].isna().any().any():
        raise ValueError('a row has no start or end date')
    return df


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    df = read_csv()
    print(f'{len(df)} seasons, {df["start"].min()} to {df["end"].max()}')
    if args.dry_run:
        print(df.to_string(index=False))
        return

    rows = [tuple(None if pd.isna(v) else v for v in r) for r in df[COLS].itertuples(index=False)]
    conn = mysql.connect(host=os.environ.get('sports_db_admin_host'), user=os.environ.get('sports_db_admin_user'),
                         password=os.environ.get('sports_db_admin_pw'), port=os.environ.get('sports_db_admin_port'),
                         database='basketball')
    try:
        cur = conn.cursor()
        cur.execute(DDL)
        conn.start_transaction()
        cur.execute('DELETE FROM basketball.nba_season_dates')
        cur.executemany('INSERT INTO basketball.nba_season_dates (`start`, `end`, `special_start`, `special_end`) '
                        'VALUES (%s, %s, %s, %s)', rows)
        conn.commit()
        print(f'nba_season_dates replaced: {len(rows)} rows')
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == '__main__':
    main()
