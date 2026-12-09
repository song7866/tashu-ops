"""Build a compact pilot event evidence table from the local trip archive.

Run from the project directory:
    .venv-model/bin/python -m modeling.build_event_adjustment
"""

from collections import defaultdict
from datetime import date, datetime, timedelta
import json

import numpy as np

from backend.event_adjustment import ARTIFACT, END_OFFSETS, SLOT, START_OFFSETS, VENUE_ID, ceil_slot, evidence_key, floor_slot
from backend.event_documents import _distance_km, load_corpus
from modeling.build_demand_profiles import BIN, HORIZONS, ROOT, read_source, requirements, timestamp
from modeling.stock_features import first_seen_coordinates


START = "2026-03-01"
END_EXCLUSIVE = "2026-04-01"
VENUE_RADIUS_KM = 1.0


def event_samples(documents):
    first, last = date.fromisoformat(START), date.fromisoformat(END_EXCLUSIVE)
    venue = next(doc for doc in documents if doc.get("venue_id") == VENUE_ID)
    center = (venue["latitude"], venue["longitude"])
    conflicts = set()
    games, game_days = [], set()
    for doc in documents:
        start_date, end_date = doc.get("start_date"), doc.get("end_date")
        if not start_date or not end_date or not doc.get("map_eligible") or doc.get("status") == "cancelled":
            continue
        day = date.fromisoformat(start_date)
        if doc.get("venue_id") == VENUE_ID and doc.get("event_type") == "프로야구":
            game_days.add(day)
            if first <= day < last and doc.get("actual_start_at") and doc.get("actual_end_at"):
                games.append(doc)
        if doc.get("event_type") in {"축제", "행사"} and _distance_km(center, (doc["latitude"], doc["longitude"])) <= VENUE_RADIUS_KM:
            day, stop = max(day, first), min(date.fromisoformat(end_date), last - timedelta(days=1))
            while day <= stop:
                conflicts.add(day)
                day += timedelta(days=1)
    return center, [game for game in games if date.fromisoformat(game["start_date"]) not in conflicts], game_days | conflicts, conflicts


def comparison_windows(games, blocked_dates, source):
    first, last = date.fromisoformat(START), date.fromisoformat(END_EXCLUSIVE)
    period_days = [first + timedelta(days=delta) for delta in range((last - first).days)]
    arrays = defaultdict(list)
    for game in games:
        opens = datetime.fromisoformat(game["actual_start_at"]).replace(tzinfo=None)
        closes = datetime.fromisoformat(game["actual_end_at"]).replace(tzinfo=None)
        deltas = [("start", floor_slot(opens), START_OFFSETS), ("end", ceil_slot(closes), END_OFFSETS)]
        for anchor, start, offsets in deltas:
            for offset in offsets:
                when = start + offset * SLOT
                if anchor == "start" and when >= closes:
                    continue
                controls = [
                    datetime.combine(day, when.time()) for day in period_days
                    if day.weekday() == when.weekday() and day not in blocked_dates
                ]
                for width_index, minutes in enumerate(HORIZONS):
                    positions = []
                    for sample in [when, *controls]:
                        position = (timestamp(sample) - source["times"][0]) // BIN
                        valid = 0 <= position < len(source["times"]) and source["valid"][width_index, position]
                        positions.append(int(position) if valid else None)
                    observed, *references = positions
                    references = [pos for pos in references if pos is not None]
                    if observed is not None and len(references) >= 2:
                        key = evidence_key(game["season_type"], when, anchor, offset, minutes)
                        arrays[key].append((observed, references))
    return arrays


def estimate_rows(source, stations, samples):
    rows = {station: {} for station in stations}
    ids = source["stations"].station_id.tolist()
    selected = [ids.index(station) for station in stations]
    first_seen = source["stations"].first_seen_seconds.to_numpy()[selected]
    rents, returns = source["rent"][selected], source["ret"][selected]
    for key, groups in samples.items():
        width = int(key.split("|")[-1]) // 30
        positions = sorted({pos for observed, controls in groups for pos in [observed, *controls]})
        required, _, _ = requirements(rents, returns, np.array(positions), width)
        columns = {position: index for index, position in enumerate(positions)}
        for row, station in enumerate(stations):
            observed = []
            non_event = {}
            consistently_higher = 0
            for event_position, controls in groups:
                valid_controls = [pos for pos in controls if first_seen[row] < source["times"][pos]]
                if first_seen[row] >= source["times"][event_position] or len(valid_controls) < 2:
                    continue
                event_value = int(required[row, columns[event_position]])
                compared = [int(required[row, columns[pos]]) for pos in valid_controls]
                observed.append(event_value)
                non_event.update(zip(valid_controls, compared))
                consistently_higher += int(event_value > np.median(compared))
            if observed:
                days = {int(source["times"][pos]) // 86400 for pos in non_event}
                event_q80 = int(np.quantile(observed, 0.8, method="higher"))
                control_q80 = int(np.quantile(list(non_event.values()), 0.8, method="higher"))
                rows[station][key] = [len(observed), len(days), len(non_event), event_q80, control_q80, consistently_higher]
    return rows


def main():
    source = read_source(ROOT, START, END_EXCLUSIVE)
    _, documents = load_corpus()
    center, games, blocked_dates, conflicts = event_samples(documents)
    coords, _ = first_seen_coordinates(ROOT, set(source["stations"].station_id))
    stations = sorted(station for station, coords in coords.items() if _distance_km(center, coords) <= VENUE_RADIUS_KM)
    if not stations or not games:
        raise ValueError("No historic near-venue stations or non-overlapping games found")
    rows = estimate_rows(source, stations, comparison_windows(games, blocked_dates, source))
    payload = {
        "version": 1,
        "period": {"start": START, "endExclusive": END_EXCLUSIVE},
        "venue": VENUE_ID,
        "radiusKm": VENUE_RADIUS_KM,
        "seasonEventDays": {season: sum(game["season_type"] == season for game in games) for season in ("exhibition", "regular")},
        "nearbyOtherEventDaysExcluded": sorted(day.isoformat() for day in conflicts),
        "rowFields": ["eventDays", "distinctControlDays", "controlWindows", "eventQ80", "controlQ80", "aboveMatchedMedianDays"],
        "rows": rows,
    }
    ARTIFACT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{len(stations)} nearby stations, {len(games)} usable baseball days, {sum(map(len, rows.values()))} evidence groups")


if __name__ == "__main__":
    main()
