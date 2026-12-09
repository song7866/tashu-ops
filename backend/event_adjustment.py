"""Pilot inventory guidance backed by station-level historical trip counts."""

from datetime import datetime, timedelta
from functools import lru_cache
import json
import math

from .event_documents import KST, load_corpus
from .paths import ROOT


ARTIFACT = ROOT / "rag/event_adjustment_evidence.json"
VENUE_ID = "daejeon-hanwha-life-ballpark"
SLOT = timedelta(minutes=30)
START_OFFSETS = range(-2, 6)
END_OFFSETS = range(2)
MIN_EVENT_DAYS = 3
MIN_CONTROL_DAYS = 4
EVIDENCE_LABEL = "같은 대여소·요일·시간대의 경기일과 비경기일 비교"


def floor_slot(when):
    return when.replace(minute=when.minute // 30 * 30, second=0, microsecond=0)


def ceil_slot(when):
    rounded = floor_slot(when)
    return rounded if when == rounded else rounded + SLOT


def evidence_key(season, when, anchor, offset, window_minutes):
    day_type = "weekday" if when.weekday() < 5 else "weekend"
    return f"{season}|{day_type}|{anchor}|{offset}|{window_minutes}"


@lru_cache(maxsize=1)
def _load_evidence():
    try:
        data = json.loads(ARTIFACT.read_text(encoding="utf-8"))
        if data.get("version") == 1:
            return data
    except (OSError, ValueError):
        pass
    return {"rows": {}}


@lru_cache(maxsize=1)
def _events_by_id():
    return {record["id"]: record for record in load_corpus()[1]}


def _event_window(record, when, horizon_minutes):
    """Match the base inventory model's enclosing 30-minute buckets."""
    start_text = record.get("actual_start_at") or record.get("scheduled_start_at")
    if not start_text:
        return None
    starts = datetime.fromisoformat(start_text)
    end_text = record.get("actual_end_at")
    ends = datetime.fromisoformat(end_text) if end_text else None
    rounded = floor_slot(when)
    width = horizon_minutes + (0 if rounded == when else 30)
    if ends is None or when < ends:
        offset = (rounded - floor_slot(starts)) // SLOT
        if offset in START_OFFSETS and starts - 2 * SLOT <= when:
            phase = "경기 전" if when < starts else "경기 초·중반" if ends else "경기 예정 시각 이후"
            return "start", offset, width, phase
    elif when < ends + 2 * SLOT:
        offset = (rounded - ceil_slot(ends)) // SLOT
        if offset in END_OFFSETS:
            return "end", offset, width, "경기 종료 후"
    return None


def _empty(status, reason, event=None, evidence=None):
    event = event or {}
    return {
        "status": status, "reason": reason, "pilot": True,
        "additionalBikes": None, "adjustedTarget": None,
        "eventId": event.get("id"), "eventTitle": event.get("title"),
        "method": EVIDENCE_LABEL if event else None, "evidence": evidence,
    }


def get_adjustment(station_id, horizon_minutes, events, decision_at, base_target):
    """Return an event adjustment for review without changing any work plan."""
    events = list(events)
    if not events:
        return _empty("no_event", "검색 범위에서 연결할 행사 근거가 없습니다.")
    if not isinstance(base_target, int) or isinstance(base_target, bool) or base_target < 0:
        return _empty("no_baseline", "대여소의 기본 목표 재고를 확인해야 합니다.", events[0])
    if isinstance(decision_at, str):
        try:
            decision_at = datetime.fromisoformat(decision_at)
        except ValueError:
            decision_at = None
    if (not isinstance(decision_at, datetime) or decision_at.tzinfo is None
            or horizon_minutes not in (30, 60)):
        return _empty("insufficient", "운영 판단 시각 또는 예측 범위를 확인해야 합니다.", events[0])
    when = decision_at.astimezone(KST)
    data = _load_evidence()
    rows = data["rows"].get(str(station_id), {})
    result = _empty("insufficient", "이 대여소·행사·시간대의 과거 비교 표본이 부족합니다.", events[0])
    supported = []
    for event in events:
        record = _events_by_id().get(event.get("id"), {})
        if record.get("venue_id") != VENUE_ID or record.get("event_type") != "프로야구":
            continue
        window = _event_window(record, when, horizon_minutes)
        if window is None:
            continue
        anchor, offset, width, phase = window
        season = record.get("season_type")
        key = evidence_key(season, when, anchor, offset, width)
        historical = rows.get(key)
        if historical is None:
            continue
        games, days, controls, event_q80, control_q80, higher = historical
        evidence = {
            "eventSamples": games, "comparisonSamples": days, "comparisonWindows": controls,
            "eventQ80": event_q80, "comparisonQ80": control_q80, "eventAboveComparisonSamples": higher,
            "period": data.get("period"), "phase": phase, "windowMinutes": width,
            "seasonType": season, "sameDayType": key.split("|")[1],
            "limits": "2026년 3월 완료 이용 건수의 탐색적 비교입니다. 날씨와 재고 부족으로 이용하지 못한 수요는 반영하지 않습니다.",
        }
        if games < MIN_EVENT_DAYS or days < MIN_CONTROL_DAYS:
            result = _empty("insufficient", "같은 유형의 경기일 또는 비교일 표본이 부족합니다.", event, evidence)
            continue
        lift_supported = event_q80 > control_q80 and higher >= math.ceil(2 * games / 3)
        target = max(base_target, event_q80) if lift_supported else base_target
        reason = ("경기일 목표 재고를 기본 목표와 비교해 높은 값을 사용합니다."
                  if lift_supported else "경기일 자료에서 일관된 추가 수요 증가가 확인되지 않았습니다.")
        supported.append({
            **_empty("supported", reason, event, evidence),
            "additionalBikes": target - base_target, "adjustedTarget": target,
        })
    # Overlapping event effects are not additive without joint historical data.
    return max(supported, key=lambda candidate: candidate["additionalBikes"]) if supported else result
