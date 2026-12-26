"""Aggregate shared, self-reported evidence for the caretaker dashboard."""
from collections import defaultdict
from datetime import date, timedelta
import re


TOPICS = {
    "physical": ("Physical health", "days checked in"),
    "mood": ("Mood", "days shared"),
    "sleep": ("Sleep", "days shared"),
    "meals": ("Nutrition", "days with meal reports"),
    "activity": ("Activity", "days with reported activity"),
}
CONCERNS = {
    "pain": ("physical", "Pain or discomfort", "How has that discomfort been since we last spoke?"),
    "energy": ("physical", "Low energy", "Have you been feeling any different energy-wise lately?"),
    "low_mood": ("mood", "Difficult mood", "How have the last few days felt for you?"),
    "sleep": ("sleep", "Sleep difficulties", "How did you sleep last night?"),
    "appetite": ("meals", "Appetite or meal concerns", "How have meals been feeling lately?"),
    "activity": ("activity", "Activity getting harder", "What would make it easier to do something you enjoy?"),
}
QUESTIONS = {
    "physical": "How are you feeling since we last talked?",
    "mood": "What was the best part of your day?",
    "sleep": "How did you sleep last night?",
    "meals": "What was the nicest thing you ate recently?",
    "activity": "What did you enjoy about getting out or moving around?",
    "social": "Would you like to catch up with someone this week?",
}
SLEEP_HOURS = re.compile(r"(\d{1,2}(?:\.\d+)?)\s*(?:hours?\b|घंट[ेा]|ghant[ea])", re.I)
COMPLETED_ACTIVITY = re.compile(
    r"\b(?:went for a walk|took a walk|walked|went cycling|went swimming|exercised)\b|टहले|सैर की|टहलने गए",
    re.I,
)
SLEEP_CUE = re.compile(r"\b(?:sleep|slept|neend)\b|नींद|सोए|सोया", re.I)
MOOD_CUE = re.compile(r"\b(?:mood|felt (?:sad|happy|lonely|anxious))\b|मूड|उदास|मन खुश", re.I)
PHYSICAL_CUE = re.compile(r"\b(?:pain|ache|hurt|physical|knee|tired|dizzy)\b|दर्द|घुटन|थकान", re.I)


def sleep_minutes(evidence):
    match = SLEEP_HOURS.search(evidence)
    if not match:
        return None
    minutes = round(float(match[1]) * 60)
    return minutes if 0 < minutes <= 24 * 60 else None


def metric_topic(fact):
    topic = fact["topic"]
    if topic != "wellbeing":
        return topic
    for value, cue in (("sleep", SLEEP_CUE), ("mood", MOOD_CUE), ("physical", PHYSICAL_CUE)):
        if cue.search(fact["detail"]):
            return value
    return None


def add_measurements(field, fact, evidence, received):
    """Store optional metrics only with a compatible report and supporting source."""
    topic = metric_topic(fact)
    if fact["status"] not in ("reported", "correction"):
        if topic == "activity" and fact["status"] == "declined":
            fact["outcome"] = "no_activity"
        return
    outcome = field.get("outcome")
    if topic == "activity" and outcome in ("active", "no_activity"):
        fact["outcome"] = outcome
    concern = field.get("concern")
    if isinstance(concern, str) and concern in CONCERNS and CONCERNS[concern][0] == topic:
        fact["concern"] = concern
    if topic == "sleep" and field.get("sleep_duration_reported") is True:
        minutes = sleep_minutes(evidence)
        if minutes is not None:
            fact["sleep_minutes"] = minutes
    raw_day = field.get("event_day")
    if isinstance(raw_day, str) and field.get("explicit_date") is True:
        try:
            day = date.fromisoformat(raw_day)
            if day <= received:
                fact["event_day"] = day.isoformat()
        except ValueError:
            pass
    if field.get("historical_unspecified") is True and "event_day" not in fact:
        fact["undated"] = True


def dashboard(facts, start, today, previous, open_incidents):
    buckets = {key: defaultdict(list) for key in TOPICS}
    concerns = defaultdict(list)
    for fact in facts:
        if fact["status"] == "planned" or fact.get("undated"):
            continue
        topic = metric_topic(fact)
        if topic not in buckets:
            continue
        day = date.fromisoformat(fact.get("event_day") or fact["at"][:10])
        if not (previous <= day <= today):
            continue
        if fact["status"] == "declined" and topic != "activity":
            continue
        buckets[topic][day].append(fact)
        if day >= start and fact.get("concern") in CONCERNS:
            concerns[fact["concern"]].append((day, fact))

    duration = (today - start).days + 1
    plot_count = min(30, duration)
    plot_days = [today - timedelta(days=i) for i in reversed(range(plot_count))]
    cards = []
    for key, (label, unit) in TOPICS.items():
        entries = buckets[key]
        current_days = {day: records for day, records in entries.items() if day >= start}
        prior_days = {day: records for day, records in entries.items() if day < start}

        def value(records):
            if key == "sleep":
                return next((item["sleep_minutes"] for item in reversed(records) if "sleep_minutes" in item), None)
            if key == "activity":
                if any(item.get("outcome") == "active" or (
                    not item.get("outcome") and item["status"] in ("reported", "correction")
                    and COMPLETED_ACTIVITY.search(item["detail"])
                ) for item in records):
                    return 1
                if any(item.get("outcome") == "no_activity" or item["status"] == "declined" for item in records):
                    return 0
                return None
            return len(records) or None

        current = [value(records) for records in current_days.values()]
        prior = [value(records) for records in prior_days.values()]
        current = [number for number in current if number is not None]
        prior = [number for number in prior if number is not None]
        if key == "sleep":
            main = round(sum(current) / len(current)) if current else None
            comparison = round(sum(prior) / len(prior)) if prior else None
        elif key == "activity":
            main = sum(current) if current else None
            comparison = sum(prior) if prior else None
        else:
            main = len(current) if current else None
            comparison = len(prior) if prior else None
        cards.append(dict(key=key, label=label, unit=unit, value=main, previous=comparison,
                          reported_days=len(current_days), measured_days=len(current), previous_days=len(prior),
                          points=[value(entries.get(day, [])) for day in plot_days]))
    attention = []
    for key, events in concerns.items():
        if len({day for day, _ in events}) >= 2:
            latest_day, latest = max(events, key=lambda entry: (entry[0], entry[1]["at"]))
            attention.append(dict(label=CONCERNS[key][1], days=len({day for day, _ in events}),
                                  detail=latest["detail"], at=latest_day.isoformat(), starter=CONCERNS[key][2]))
    attention.sort(key=lambda item: (item["days"], item["at"]), reverse=True)
    latest = sorted((fact for fact in facts if start <= date.fromisoformat(fact["at"][:10]) <= today
                     and fact["status"] != "planned"), key=lambda fact: fact["at"], reverse=True)
    notable = next((fact for fact in latest if fact["importance"] >= 2 and fact.get("concern")
                    not in {key for key, events in concerns.items() if len({day for day, _ in events}) >= 2}), None)
    starter = attention[0]["starter"] if attention else None
    if not starter:
        relevant = next((fact for fact in latest if metric_topic(fact) in QUESTIONS), None)
        if relevant:
            starter = QUESTIONS[metric_topic(relevant)]
    coverage_days = len({day for entries in buckets.values() for day in entries if day >= start})
    return dict(cards=cards, plot_days=[day.isoformat() for day in plot_days], coverage_days=coverage_days,
                period_days=duration, start=start.isoformat(), end=today.isoformat(),
                attention=attention[:3], notable=notable, starter=starter, open_incidents=open_incidents,
                comparison_available=previous < start)
