"""Build compact, exploratory baseball adjustment evidence from March 2026 trips."""

import argparse
from collections import defaultdict
from datetime import datetime, timedelta
import gzip
import json
import math
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.event_adjustment import ARTIFACT, END_OFFSETS, SLOT, START_OFFSETS, VENUE_ID, ceil_slot, evidence_key, floor_slot
from backend.event_documents import KST, _distance_km, load_corpus

START = datetime(2026, 3, 1, tzinfo=KST)
END = datetime(2026, 4, 1, tzinfo=KST)


def q80(values):
    return sorted(values)[math.ceil((len(values) - 1) * .8)]


def required_start(counts, origin, width):
    net = peak = 0
    for index in range(origin, origin + width // 30):
        rentals, returns = counts.get(index, (0, 0))
        peak = max(peak, net + rentals)
        net += rentals - returns
    return peak


def bin_index(when):
    return int(when.timestamp()) // 1800


def build(snapshot, destination):
    with gzip.open(snapshot, 'rt', encoding='utf-8') as stream:
        stations = json.load(stream)['stations']
    games = [row for row in load_corpus()[1] if row.get('venue_id') == VENUE_ID
             and row.get('status') == 'completed' and START.date().isoformat() <= row['start_date'] < END.date().isoformat()]
    game_days = {datetime.fromisoformat(row['start_date']).date() for row in games}
    venue = games[0]['latitude'], games[0]['longitude']
    station_ids = [str(row['id']) for row in stations if row.get('lat') is not None and row.get('lng') is not None
                   and _distance_km((row['lat'], row['lng']), venue) <= 1]
    path = ROOT / 'dataset/trip_ground_truth/trip_ground_truth.sqlite'
    first_bin, last_bin = bin_index(START), bin_index(END)
    scopes = defaultdict(list)
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
        valid = {row[0] for row in db.execute(
            'SELECT bin_idx FROM origins WHERE bin_idx >= ? AND bin_idx < ? AND valid_rentals_30m AND valid_returns_30m',
            (first_bin, last_bin))}
        for game in games:
            begins = datetime.fromisoformat(game['actual_start_at'])
            ends = datetime.fromisoformat(game['actual_end_at'])
            for phase, anchor, offsets in (('start', floor_slot(begins), START_OFFSETS),
                                            ('end', ceil_slot(ends), END_OFFSETS)):
                for offset in offsets:
                    when = anchor + offset * SLOT
                    if phase == 'start' and when >= ends:
                        continue
                    same_weekdays = [when + timedelta(weeks=w) for w in range(-4, 5) if w]
                    for width in (30, 60, 90):
                        is_valid = lambda dt: START <= dt < END and all(
                            index in valid for index in range(bin_index(dt), bin_index(dt) + width // 30))
                        if not is_valid(when):
                            continue
                        checks = [dt for dt in same_weekdays if dt.date() not in game_days and is_valid(dt)]
                        if checks:
                            key = evidence_key(game['season_type'], when, phase, offset, width)
                            scopes[key].append((game['id'], when, checks, width))
        rows = {}
        for station in sorted(set(station_ids)):
            first = db.execute('SELECT first_seen_seconds FROM stations WHERE station_id=?', (station,)).fetchone()
            if first is None or first[0] >= START.timestamp():
                continue
            counts = {index: (rentals, returns) for index, rentals, returns in db.execute(
                'SELECT bin_idx,rentals,returns FROM counts WHERE station_id=? AND bin_idx >= ? AND bin_idx < ?',
                (station, first_bin, last_bin))}
            values = {}
            for key, scope in scopes.items():
                event_values, all_controls, higher = [], {}, 0
                for _, when, checks, width in scope:
                    needed = required_start(counts, bin_index(when), width)
                    control = {dt: required_start(counts, bin_index(dt), width) for dt in checks}
                    event_values.append(needed)
                    all_controls.update(control)
                    higher += needed > q80(list(control.values()))
                values[key] = [
                    len(event_values), len({dt.date() for dt in all_controls}), len(all_controls),
                    q80(event_values), q80(list(all_controls.values())), higher,
                ]
            if values:
                rows[station] = values
    info = {'version': 1, 'period': '2026-03-01~2026-03-31', 'gameCount': len(games), 'rows': rows}
    destination.write_text(json.dumps(info, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    print(f'Comparisons for {len(rows)} stations and {len(games)} games from the March source period.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('station_snapshot', type=Path)
    parser.add_argument('--output', type=Path, default=ARTIFACT)
    args = parser.parse_args()
    build(args.station_snapshot, args.output)
