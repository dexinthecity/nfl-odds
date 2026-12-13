"""Pull NFL odds from The Odds API v4, keep the raw response, validate, and store.

Every run writes exactly one row to `runs` with a status:
  OK                   data is usable
  DEGRADED             data stored, but some checks failed (few books, stale book updates)
  DATA_SOURCE_FAILURE  nothing usable: HTTP error, empty slate when games are expected,
                       schema error, or the sharp reference book is missing
  NO_GAMES_EXPECTED    empty response and no games known to be upcoming (legit off-day)
A green workflow is NOT the same as valid data; downstream steps read `runs.status`.
"""
import datetime as dt, gzip, hashlib, json, os, sys, uuid
import requests
from . import db

API = 'https://api.the-odds-api.com/v4/sports/americanfootball_nfl/odds'
CODE_VERSION = 'collector-v1'

def utcnow():
    return dt.datetime.now(dt.timezone.utc)

def iso(t):
    return t.strftime('%Y-%m-%dT%H:%M:%SZ')

def parse_t(s):
    return dt.datetime.strptime(s.replace('.000', ''), '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc)

def fetch(api_key, regions, markets, timeout=30):
    r = requests.get(API, params={'apiKey': api_key, 'regions': regions, 'markets': markets,
                                  'oddsFormat': 'american', 'dateFormat': 'iso'}, timeout=timeout)
    return r.status_code, r.content, r.headers

def validate(events, cfg, now, games_expected):
    """Return (status, reason, stats). Pure function: easy to test."""
    if not isinstance(events, list):
        return 'DATA_SOURCE_FAILURE', 'schema: response is not a list', {}
    if len(events) == 0:
        return ('DATA_SOURCE_FAILURE', 'empty response while games are expected', {}) if games_expected \
            else ('NO_GAMES_EXPECTED', 'empty response, no upcoming games known', {})
    books, sharp_events, stale, problems = set(), 0, 0, []
    for e in events:
        for k in ('id', 'commence_time', 'home_team', 'away_team', 'bookmakers'):
            if k not in e:
                return 'DATA_SOURCE_FAILURE', f'schema: event missing {k}', {}
        bks = {b['key'] for b in e['bookmakers']}
        books |= bks
        if cfg['sharp_book'] in bks:
            sharp_events += 1
        for b in e['bookmakers']:
            if (now - parse_t(b['last_update'])).total_seconds() / 60 > cfg['max_book_update_age_min']:
                stale += 1
    # only games inside the decision window count: Pinnacle posts next week's games late
    horizon = now + dt.timedelta(hours=cfg.get('coverage_window_h', 72))
    upcoming = [e for e in events if now < parse_t(e['commence_time']) <= horizon]
    sharp_events = sum(1 for e in upcoming if cfg['sharp_book'] in {b['key'] for b in e['bookmakers']})
    stats = {'n_events': len(events), 'n_books': len(books), 'sharp_events': sharp_events}
    if upcoming and sharp_events == 0 and any(parse_t(e['commence_time']) > now for e in events):
        return 'DATA_SOURCE_FAILURE', f"sharp book {cfg['sharp_book']} absent from all events", stats
    if len(books) < cfg['min_books']:
        problems.append(f'only {len(books)} books')
    if upcoming and sharp_events < len(upcoming) * 0.8:
        problems.append(f'sharp book on {sharp_events}/{len(upcoming)} events')
    if stale:
        problems.append(f'{stale} stale book quotes')
    return ('DEGRADED' if problems else 'OK'), '; '.join(problems), stats

def rows_from(events, run_id, fetched):
    for e in events:
        for b in e['bookmakers']:
            for m in b.get('markets', []):
                for o in m.get('outcomes', []):
                    yield (run_id, fetched, e['id'], e['commence_time'], e['home_team'], e['away_team'],
                           b['key'], m.get('last_update', b['last_update']), m['key'],
                           o['name'], o.get('point'), int(o['price']))

def games_expected_from_db(con, now):
    """Games are expected if any previously seen event kicks off in the next 7 days."""
    q = "SELECT COUNT(DISTINCT event_id) FROM odds WHERE commence_utc > ? AND commence_utc < ?"
    return con.execute(q, (iso(now), iso(now + dt.timedelta(days=7)))).fetchone()[0] > 0

def run(cfg, con, raw_dir, api_key=None, fetcher=fetch, now=None):
    now = now or utcnow()
    run_id = now.strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:6]
    rec = dict(run_id=run_id, started_utc=iso(now), status=None, reason='', http_status=None,
               n_events=0, n_books=0, sharp_present=0, credits_remaining=None, credits_used=None,
               raw_path=None, raw_sha256=None, code_version=CODE_VERSION)
    try:
        if not api_key:
            raise RuntimeError('ODDS_API_KEY not set')
        status, body, headers = fetcher(api_key, cfg['regions'], cfg['markets'])
        rec['http_status'] = status
        rec['credits_remaining'] = headers.get('x-requests-remaining')
        rec['credits_used'] = headers.get('x-requests-used')
        os.makedirs(raw_dir, exist_ok=True)
        rec['raw_path'] = os.path.join(raw_dir, f'{run_id}.json.gz')
        with gzip.open(rec['raw_path'], 'wb') as f:
            f.write(body)
        rec['raw_sha256'] = hashlib.sha256(body).hexdigest()
        if status != 200:
            raise RuntimeError(f'HTTP {status}: {body[:200]!r}')
        events = json.loads(body)
        st, reason, stats = validate(events, cfg, now, games_expected_from_db(con, now))
        rec.update(status=st, reason=reason, n_events=stats.get('n_events', 0),
                   n_books=stats.get('n_books', 0), sharp_present=stats.get('sharp_events', 0))
        if st in ('OK', 'DEGRADED'):
            con.executemany('INSERT OR IGNORE INTO odds VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                            list(rows_from(events, run_id, iso(now))))
    except Exception as ex:  # any failure is recorded, never silently swallowed
        rec.update(status='DATA_SOURCE_FAILURE', reason=str(ex)[:300])
    rec['finished_utc'] = iso(utcnow())
    cols = ','.join(rec)
    con.execute(f'INSERT INTO runs ({cols}) VALUES ({",".join("?" * len(rec))})', list(rec.values()))
    con.commit()
    return rec

if __name__ == '__main__':
    cfg = json.load(open(os.environ.get('RULES', 'rules_v1.json')))['collector']
    con = db.connect(os.environ.get('DB', 'data/odds.sqlite'))
    rec = run(cfg, con, os.environ.get('RAW_DIR', 'data/raw'), os.environ.get('ODDS_API_KEY'))
    print(json.dumps(rec))
    # exit non-zero on failure so the workflow turns red instead of green
    sys.exit(1 if rec['status'] == 'DATA_SOURCE_FAILURE' else 0)
