"""
ai_tools.py
-----------
The data the AI assistant (page 4) can use: a short header sent with every question, and two
tools Claude calls when it needs rankings. Both read the frames pages 2 and 3 already loaded.
"""
import numpy as np
import pandas as pd

from app import screener as sc, team_performance as tp, predictions as pr
from shared.my_functions import name_key      # with the other imports

WINDOWS = ['7', '14', '30', 'season']
CATEGORIES = tp.CAT_LABELS
SCORED = {                                   # what each league scores; used when no category is chosen
    'ESPN': ['FG%', 'FTM', 'FT%', '3PM', '3P%', 'REB', 'AST', 'STL', 'BLK', 'TO', 'PTS'],
    'Yahoo': ['FG%', 'FT%', '3PM', 'PTS', 'REB', 'AST', 'STL', 'BLK', 'TO'],
}
INJURED = {'Yes': 'all', 'No': 'healthy', 'Only': 'only'}
TOP, BOTTOM, MAX_DAYS_OUT = 15, 5, 7
MIN_FIT_WINDOWS = 2                          # windows with enough games needed for an Avg Fit


def _today():
    return pd.Timestamp.now(tz='US/Eastern').tz_localize(None).normalize()


def _pos(name):
    return '/'.join(sc.roles_of(name)) or '-'


def _table(rows):
    """Rows of dicts -> a compact pipe-separated table."""
    cols = list(rows[0])
    return '\n'.join(['|'.join(cols)] + ['|'.join(str(r[c]) for c in cols) for r in rows])


def _status(league):
    """Roster name -> injury label, '' when healthy."""
    s = tp.STATUS[league]
    raw = s['injury_status'].fillna('').astype(str).str.upper()
    return {n: '' if r in tp.HEALTHY else tp.STATUS_LABELS.get(r, r.title()) for n, r in zip(s['name'], raw)}

NO_FORECAST = {'next_game_date': '-', 'pts_if_plays': '-', 'pts_range80': '-', 'exp_pts_next5': '-',
               'plays_next': '-', 'games_next5': 0, 'play_note': '-'}

def _forecast(league, slug):
    """Background columns from the nightly XGBoost-by-position points forecast; '-' when there is none."""
    f = sc.FORECAST[league]
    if f.empty or slug not in f.index:
        return NO_FORECAST
    r = f.loc[slug]
    return {'next_game_date': f"{pd.Timestamp(r['next_game_date']):%b %-d}" if pd.notna(r['next_game_date']) else '-',
            'pts_if_plays': round(r['pts_if_plays'], 1), 'pts_range80': f"{r['pts_lo80']:.0f}-{r['pts_hi80']:.0f}",
            'exp_pts_next5': round(r['expected_pts_next5'], 1), 'plays_next': f"{r['p_play_next']:.0%}",
            'games_next5': int(r['n_games']),
            'play_note': r['play_note'] if isinstance(r['play_note'], str) and r['play_note'] else '-'}

MAX_FORECAST_AGE = 2                         # days; an older forecast run is not shown

def _roster_forecast(league, name):
    """Background columns for a rostered player from page 1's forecasts: his champion model in the latest
    run (app/predictions.py ROSTER + FC). Same columns as _forecast; NO_FORECAST when there is none."""
    if not pr.READY or (_today() - pd.Timestamp(pr.RUN_DATE)).days > MAX_FORECAST_AGE:
        return NO_FORECAST
    me = pr.ROSTER[(pr.ROSTER['league'] == league.lower()) & (pr.ROSTER['name'] == name)]
    if me.empty:
        return NO_FORECAST
    f = pr.FC[(pr.FC['slug'] == me['slug'].iloc[0]) & (pr.FC['champion'] == 1)].sort_values('horizon')
    if f.empty:
        return NO_FORECAST
    p1, note = f['p_play'].iloc[0], f['play_note'].iloc[0]
    return {'next_game_date': f"{f['game_date'].iloc[0]:%b %-d}",
            'pts_if_plays': round(f['prediction'].mean(), 1),
            'pts_range80': f"{f['lo80'].mean():.0f}-{f['hi80'].mean():.0f}",
            'exp_pts_next5': round(f['expected_points'].sum(min_count=1), 1),
            'plays_next': '-' if pd.isna(p1) else f'{p1:.0%}',
            'games_next5': len(f),
            'play_note': note if isinstance(note, str) and note else '-'}

def screen_free_agents(league, categories, injured='No', top_n=20, exclude=None):
    """Free agents in the top_n by Fit in any of the 4 windows, one row each."""
    skip = {name_key(n) for n in exclude or []}
    hide = [s for s, n in sc.NAME[league].items() if name_key(n) in skip]
    frames = {}
    for w in WINDOWS:
        out, _ = sc.screen(league, w, 'weights', categories, hide, INJURED[injured])
        if out is not None:
            out = sc.sort_frame(out, 'Fit', 'weights')
            frames[w] = out.assign(rank=range(1, len(out) + 1))
    if not frames:
        return 'No free agents match these filters.'
    slugs = {s for f in frames.values() for s in f.index[:top_n]}
    rows = []
    for s in slugs:
        seen = {w: f.loc[s] for w, f in frames.items() if s in f.index}
        any_row = next(iter(seen.values()))
        fits = [r['Fit'] for r in seen.values() if r['qualified']]
        row = {'player': any_row['name'], 'pos': _pos(any_row['name']),
               'injury': any_row['injury'][0] if isinstance(any_row['injury'], tuple) else '',
               'avg_fit': round(float(np.mean(fits)), 1) if len(fits) >= MIN_FIT_WINDOWS else '-',
               'top15_in': ','.join(w for w, r in seen.items() if r['rank'] <= TOP) or 'none'}
        row.update(_forecast(league, s))
        for w in WINDOWS:
            r = seen.get(w)
            row[f'rank_{w}'] = '-' if r is None else int(r['rank'])
            row[f'fit_{w}'] = '-' if r is None else round(r['Fit'], 1)
            row[f'gp_{w}'] = 0 if r is None else int(r['gp'])
            row[f'mpg_{w}'] = '-' if r is None else round(r['mpg'], 1)
            for c in categories:
                row[f'{c}_{w}'] = '-' if r is None else sc.fmt(c, r[c], 'weights')
        rows.append(row)
    rows.sort(key=lambda r: (r['avg_fit'] == '-', 0 if r['avg_fit'] == '-' else -r['avg_fit']))
    note = ('\nNote: this Yahoo pool is every player not on the user\'s own roster, so some may already be '
            'on another team. Tell the user to check availability.') if league == 'Yahoo' else ''
    return f'{league} free agents | categories {categories} | injured: {injured}{note}\n' + _table(rows)


def rank_my_roster(league, categories=None):
    """My roster ranked from the bottom by Value in the 4 windows, after the injury rule."""
    cats = categories or SCORED[league]
    status, last = _status(league), tp.GAMES[league].groupby('name')['date'].max()
    days = {n: (_today() - last[n]).days if n in last.index else None for n in status}
    removed = [n for n in status if status[n] and (days[n] is None or days[n] > MAX_DAYS_OUT)]
    rows = {n: {'player': n, 'pos': _pos(n), 'injury': status[n], 'days_since_last_game': days[n], 'bottom5_in': []}
            for n in status if n not in removed}
    for w in WINDOWS:
        tot = tp.player_totals(tp.window_games(league, w))
        tot = tot[tot.index.isin(list(rows))]
        value = tp.zscores(tot)[cats].sum(axis=1)
        rank = value.rank(method='min').astype(int)
        shown = {c: tp.category_value(tot, c) for c in cats}
        for n, row in rows.items():
            here = n in rank.index
            row[f'rank_from_bottom_{w}'] = int(rank[n]) if here else '-'
            row[f'value_{w}'] = f'{value[n]:+.1f}' if here else '-'
            row[f'gp_{w}'] = int(tot.at[n, 'gp']) if here else 0
            row[f'mpg_{w}'] = round(tot.at[n, 'minutes_played'] / tot.at[n, 'gp'], 1) if here else '-'
            for c in (cats if categories else []):
                row[f'{c}_{w}'] = tp.fmt(c, shown[c][n]) if here else '-'
            if here and rank[n] <= BOTTOM:
                row['bottom5_in'].append(w)
    for n, row in rows.items():
        row['bottom5_in'] = ','.join(row['bottom5_in']) or 'none'
        row.update(_roster_forecast(league, n))
    out = [f'{n} ({status[n]}, last game {days[n]} days ago)' for n in removed]
    return (f'{league} roster | categories {cats}\nRemoved before ranking (injured, no game in the last '
            f'{MAX_DAYS_OUT} days): {", ".join(out) or "none"}\n' + _table(list(rows.values())))


def header():
    """Sent with every question: dates, and each roster with positions and injuries."""
    lines = [f'Today: {_today().date()}',
             f'Injury statuses as of: {sc.SNAPSHOT.date() if sc.SNAPSHOT is not None else "unknown"}',
             'Free-agent points forecasts as of: ' + ', '.join(
                 f'{lg} {f.attrs["run_date"] if not f.empty else "none"}' for lg, f in sc.FORECAST.items()),
             f'Roster points forecasts as of: {pr.RUN_DATE or "none"}']

    for lg in ('ESPN', 'Yahoo'):
        st = _status(lg)
        lines += [f'{lg} box scores through: {tp.GAMES[lg]["date"].max().date()}',
                  f'{lg} roster: ' + ', '.join(f'{n} ({_pos(n)}{", " + s if s else ""})' for n, s in st.items()),
                  f'{lg} weakest categories this season: {", ".join(sc.NEEDS[lg])}']
    return '\n'.join(lines)


_LEAGUE = {'type': 'string', 'enum': ['ESPN', 'Yahoo']}
_CATS = {'type': 'array', 'items': {'type': 'string', 'enum': CATEGORIES}}
TOOLS = [
    {'name': 'screen_free_agents',
     'description': 'Rank free agents by Fit for the chosen categories in all 4 time windows (7, 14, 30, season). '
                    'Returns one row per player who is in the top_n of any window, best avg_fit first: avg_fit '
                    "(averaged over the windows where he has enough games; '-' means too few games to judge, so "
                    "don't suggest him), the windows where he ranks 15 or better (top15_in), and his rank, Fit, "
                    'games and stats per window.'
                    " Each row also has background points forecasts for his team's next games_next5 games (up to 5) "
                    'from a nightly XGBoost-by-position model: pts_if_plays (average points per game if he plays), '
                    'pts_range80 (80% range for one game if he plays), exp_pts_next5 (expected total, counting the '
                    'chance he sits), plays_next (chance he plays the next game), next_game_date and play_note (why '
                    "the chance is low). Per window: games played (gp_<window>) and minutes per game (mpg_<window>). "
                    "'-' means no forecast.",
     'input_schema': {'type': 'object', 'required': ['league', 'categories', 'injured'],
                      'properties': {'league': _LEAGUE, 'categories': dict(_CATS, minItems=1),
                                     'injured': {'type': 'string', 'enum': list(INJURED)},
                                     'top_n': {'type': 'integer', 'description': 'Default 20.'},
                                     'exclude': {'type': 'array', 'items': {'type': 'string'},'description': 'Full names of players to leave out.'}}}},
    {'name': 'rank_my_roster',
     'description': "Rank the user's roster from the bottom by Value in all 4 time windows. The injury rule is already "
                    'applied; removed players are listed. bottom5_in lists the windows where a player is in the bottom 5. '
                    "Leave categories out to use the league's scored categories. Each row also has background "
                    "points forecasts from each player's own best model (the dashboard's forecast page): "
                    'next_game_date, pts_if_plays (average points per game if he plays), pts_range80 (80% range for '
                    'one game if he plays), exp_pts_next5 (expected total over his next games_next5 games, counting '
                    'the chance he sits), plays_next (chance he plays the next game) and play_note (why the chance is '
                    "low). Per window: games played (gp_<window>) and minutes per game (mpg_<window>). '-' means no forecast.",
     'input_schema': {'type': 'object', 'required': ['league'],
                      'properties': {'league': _LEAGUE, 'categories': _CATS}}},
]
_RUN = {'screen_free_agents': screen_free_agents, 'rank_my_roster': rank_my_roster}


def run_tool(name, args):
    """One tool call -> the content / is_error fields of its tool_result."""
    print(f'AI tool {name}: {args}', flush=True)
    try:
        return {'content': _RUN[name](**args)}
    except Exception as e:
        print(f'AI tool {name} failed: {type(e).__name__}: {e}')
        return {'content': f'{name} failed: {type(e).__name__}: {e}', 'is_error': True}
