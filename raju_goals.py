"""Per-parent care goals, reply decisions and durable scheduled work."""
from datetime import datetime, timedelta, timezone
import json
import re
import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from raju_timing import quiet_now, timing
import raju_family as family
from raju_conversation import KNEE, walking_focus
from raju_goal_agent import FAMILY_QUESTIONS, goal_questions

FIXED = {"medicine", "supplement"}
WELLBEING = {"physical", "mood", "change"}
CLOSED = {"reported", "done", "declined"}
RESULTS = CLOSED | {"not yet", "unclear"}
CHECK_STATES = {"no reply", "not yet", "unclear", "pending"}
LEASE_SECONDS = 120
ADAPTIVE_DAILY_LIMIT = 4
QUESTION = {
    "medicine": ("Were you able to follow your plan?", "क्या आप अपनी योजना के अनुसार कर पाए?"),
    "supplement": ("Were you able to follow your plan?", "क्या आप अपनी योजना के अनुसार कर पाए?"),
    "meal": ("What did you eat or drink?", "आपने क्या खाया या पिया?"),
    "physical": ("How are you feeling physically?", "आज शरीर कैसा महसूस कर रहा है?"),
    "mood": ("How are you feeling today?", "आज आपका मन कैसा है?"),
    "change": ("Has anything changed that you’d like to tell me about?", "क्या कोई बदलाव है जिसके बारे में आप बताना चाहेंगे?"),
}
SUGGESTIONS = {
    "medicine": "Is there anything that would make the routine easier?",
    "supplement": "How is the usual routine going?",
    "meal": "What did you enjoy eating today?",
    "physical": "How have you been feeling today?",
    "mood": "How has your day been?",
    "change": "Would you like to talk about what has changed?",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS goals(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phone TEXT NOT NULL REFERENCES members(phone) ON DELETE CASCADE,
    kind TEXT NOT NULL, label TEXT NOT NULL, instructions TEXT NOT NULL, source TEXT NOT NULL,
    times TEXT NOT NULL, window_start TEXT, window_end TEXT, quiet_start TEXT, quiet_end TEXT,
    max_checks INTEGER NOT NULL, follow_up_minutes INTEGER,
    share_requested INTEGER NOT NULL, updates TEXT NOT NULL,
    missed_policy TEXT NOT NULL DEFAULT 'skip',
    state TEXT NOT NULL DEFAULT 'proposed', sharing INTEGER NOT NULL DEFAULT 0,
    revision INTEGER NOT NULL DEFAULT 1, active_since INTEGER
);
CREATE INDEX IF NOT EXISTS goals_by_phone ON goals(phone,state);
CREATE TABLE IF NOT EXISTS goal_revisions(
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL, configured_at INTEGER NOT NULL, configuration TEXT NOT NULL,
    PRIMARY KEY(goal_id,revision)
);
CREATE TABLE IF NOT EXISTS goal_profiles(
    phone TEXT PRIMARY KEY REFERENCES members(phone) ON DELETE CASCADE,
    quiet_start TEXT, quiet_end TEXT, window_start TEXT, window_end TEXT,
    read_aloud INTEGER NOT NULL DEFAULT 0, large_text INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS goal_jobs(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phone TEXT NOT NULL REFERENCES members(phone) ON DELETE CASCADE,
    goal_id INTEGER REFERENCES goals(id) ON DELETE CASCADE,
    revision INTEGER, action_key TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, local_day TEXT,
    due_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, arguments TEXT NOT NULL DEFAULT '{}',
    attempts INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'queued',
    lease_until INTEGER, claim TEXT, outcome TEXT
);
CREATE INDEX IF NOT EXISTS goal_jobs_due ON goal_jobs(kind,state,due_at);
CREATE TABLE IF NOT EXISTS goal_occurrences(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL, action_key TEXT NOT NULL UNIQUE, local_day TEXT NOT NULL,
    local_slot TEXT, due_at INTEGER NOT NULL, sent_at INTEGER, kind TEXT NOT NULL,
    question TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'no reply',
    source_message INTEGER, waiting_message INTEGER,
    clarified INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS goal_occurrences_scope ON goal_occurrences(goal_id,revision,local_day);
CREATE TABLE IF NOT EXISTS goal_observations(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL, occurrence_id INTEGER NOT NULL REFERENCES goal_occurrences(id) ON DELETE CASCADE,
    source_message INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    recorded_at INTEGER NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL,
    UNIQUE(goal_id,source_message)
);
CREATE TABLE IF NOT EXISTS goal_events(
    id INTEGER PRIMARY KEY,
    phone TEXT NOT NULL REFERENCES members(phone) ON DELETE CASCADE,
    goal_id INTEGER REFERENCES goals(id) ON DELETE CASCADE,
    revision INTEGER, at INTEGER NOT NULL, action TEXT NOT NULL, reason TEXT NOT NULL,
    source_message INTEGER, occurrence_id INTEGER
);
CREATE TABLE IF NOT EXISTS goal_contacts(
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL, local_day TEXT NOT NULL, requested_at INTEGER NOT NULL,
    PRIMARY KEY(goal_id,revision,local_day)
);
CREATE TABLE IF NOT EXISTS goal_updates(
    phone TEXT NOT NULL REFERENCES members(phone) ON DELETE CASCADE,
    local_day TEXT NOT NULL, goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL, source_message INTEGER NOT NULL, requested_at INTEGER NOT NULL,
    PRIMARY KEY(phone,local_day)
);
CREATE TABLE IF NOT EXISTS goal_suggestions(
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL, source_message INTEGER NOT NULL,
    text TEXT NOT NULL, PRIMARY KEY(goal_id,revision,source_message)
);
"""

GoalKind = Literal["medicine", "supplement", "meal", "physical", "mood", "change"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=800)]


class GoalInput(BaseModel):
    kind: GoalKind
    label: Name
    instructions: Notes = ""
    source: Notes = ""
    times: list[str] = Field(default_factory=list, max_length=3)
    window_start: str | None = None
    window_end: str | None = None
    quiet_start: str | None = None
    quiet_end: str | None = None
    max_checks: int = Field(default=1, ge=1, le=3)
    follow_up_minutes: int | None = Field(default=None, ge=5, le=120)
    share_requested: bool = False
    updates: Literal["digest", "important"] = "digest"
    missed_policy: Literal["skip", "catch_up"] = "skip"
    revision: int | None = Field(default=None, ge=1)


class GoalNoteInput(BaseModel):
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]


class ConsentInput(BaseModel):
    accept: bool
    sharing: bool = False
    revision: int = Field(ge=1)


class ProfileInput(BaseModel):
    quiet_start: str | None = None
    quiet_end: str | None = None
    window_start: str | None = None
    window_end: str | None = None
    read_aloud: bool = False
    large_text: bool = False


GOALS = """
    SELECT g.*,m.owner,m.language,m.name,m.state AS membership_state
    FROM goals g JOIN members m ON m.phone=g.phone
"""

OCCURRENCES = """
    SELECT o.*,g.phone,g.state,g.revision AS current_revision,m.state AS membership_state,g.label,g.kind AS goal_kind
    FROM goal_occurrences o JOIN goals g ON g.id=o.goal_id JOIN members m ON m.phone=g.phone
"""


def initialize(db):
    db.executescript(SCHEMA)


def utc(moment):
    return int(moment.timestamp())


def day(moment):
    return moment.date().isoformat()


def at(local_day, clock, moment):
    return datetime.fromisoformat(f"{local_day}T{clock}").replace(tzinfo=moment.tzinfo)


def checked_clock(value):
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise HTTPException(422, "Choose times in HH:MM format.")
    return value


def validate_window(start, end, *, daytime=False):
    if (start is None) != (end is None):
        raise HTTPException(422, "Choose both the start and end of the time range.")
    if start is not None:
        checked_clock(start)
        checked_clock(end)
        if start == end or (daytime and start > end):
            raise HTTPException(422, "Choose a time range that ends after it starts.")


def config(body):
    fields = body.model_dump(exclude={"revision"})
    validate_window(body.quiet_start, body.quiet_end)
    if body.kind in FIXED:
        if not body.instructions or not body.source or not body.times:
            raise HTTPException(422, "Add the approved instructions, their source and at least one time.")
        fields.update(times=sorted({checked_clock(value) for value in body.times}),
                      window_start=None, window_end=None, quiet_start=None, quiet_end=None)
        fields["max_checks"] = len(fields["times"])
    else:
        validate_window(body.window_start, body.window_end, daytime=True)
        if body.window_start is None:
            raise HTTPException(422, "Choose a window for the check-in.")
        fields.update(times=[], missed_policy="skip")
    if body.kind not in WELLBEING:
        fields["updates"] = "digest"
    return fields


def view(row):
    private = {"phone", "owner", "language", "name", "membership_state", "active_since"}
    result = {key: row[key] for key in row.keys() if key not in private}
    result["times"] = json.loads(result["times"])
    result["share_requested"] = bool(result["share_requested"])
    result["sharing"] = bool(result["sharing"])
    return result


def get_goal(db, goal_id):
    return db.execute(f"{GOALS} WHERE g.id=?", (goal_id,)).fetchone()


def scoped_goal(db, goal_id, phone, *, owner=False):
    row = get_goal(db, goal_id)
    if not row or (row["owner"] != phone if owner else row["phone"] != phone or row["membership_state"] != "active"):
        raise HTTPException(404, "This goal is unavailable.")
    return row


def goal_active(row, revision):
    return bool(row and row["state"] == "active" and row["membership_state"] == "active"
                and row["revision"] == revision)


def revision_guard(row, revision):
    if revision is not None and row["revision"] != revision:
        raise HTTPException(409, "This goal changed. Refresh before updating it.")


def event(db, phone, moment, action, reason, *, goal_id=None, revision=None, source_message=None, occurrence_id=None):
    db.execute("""
        INSERT INTO goal_events(phone,goal_id,revision,at,action,reason,source_message,occurrence_id)
        VALUES(?,?,?,?,?,?,?,?)
    """, (phone, goal_id, revision, utc(moment), action, reason, source_message, occurrence_id))


def goal_event(db, row, moment, action, reason, **links):
    event(db, row["phone"], moment, action, reason, goal_id=row["id"], revision=row["revision"], **links)


def save_revision(db, goal_id, revision, fields, moment):
    db.execute("INSERT INTO goal_revisions VALUES(?,?,?,?)", (goal_id, revision, utc(moment), json.dumps(fields)))


def cancel_goal_jobs(db, goal_id, reason):
    found = db.execute("""
        SELECT * FROM goal_jobs WHERE goal_id=? AND kind='inbound' AND state IN ('queued','running')
    """, (goal_id,)).fetchall()
    for job in found:
        clear_inbound(db, job)
    db.execute("""
        UPDATE goal_jobs SET state='stopped',outcome=?,lease_until=NULL,claim=NULL
        WHERE goal_id=? AND state IN ('queued','running')
    """, (reason, goal_id))


def attach_routes(app, database, identity, now, suggest_goals):
    router = APIRouter()

    def owned_member(db, target, owner):
        if not db.execute("SELECT 1 FROM members WHERE phone=? AND owner=?", (target, owner)).fetchone():
            raise HTTPException(404, "This parent is unavailable.")

    def active_member(db, phone):
        if not db.execute("SELECT 1 FROM members WHERE phone=? AND state='active'", (phone,)).fetchone():
            raise HTTPException(404, "Join your home first.")

    @router.get("/home/members/{target}/goals")
    def list_owner_goals(target: str, phone=Depends(identity)):
        with database() as db:
            owned_member(db, target, phone)
            return {"goals": [view(row) for row in db.execute(
                f"{GOALS} WHERE g.phone=? ORDER BY g.id DESC", (target,))]}

    @router.post("/home/members/{target}/goals/suggest")
    def draft_goals(target: str, body: GoalNoteInput, phone=Depends(identity)):
        with database() as db:
            owned_member(db, target, phone)
            existing = db.execute(
                f"{GOALS} WHERE g.phone=? AND g.state IN ('active','proposed') ORDER BY g.id DESC LIMIT 12",
                (target,),
            ).fetchall()
            context = {"language": db.execute("SELECT language FROM members WHERE phone=?", (target,)).fetchone()[0],
                       "preferences": profile(db, target), "existing_kinds": sorted({row["kind"] for row in existing}),
                       "existing_goals": []}
            for row in existing:
                shared = latest_result(db, row) if row["share_requested"] and row["sharing"] else None
                context["existing_goals"].append({
                    "kind": row["kind"], "label": row["label"], "state": row["state"],
                    "latest_shared_status": shared["status"] if shared else None,
                })
        return {"drafts": suggest_goals(body.note, context)}

    @router.post("/home/members/{target}/goals")
    def add_goal(target: str, body: GoalInput, phone=Depends(identity)):
        fields = config(body)
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            owned_member(db, target, phone)
            names = ",".join(fields)
            values = [json.dumps(value) if key == "times" else value for key, value in fields.items()]
            parameters = ",".join("?" for _ in values)
            goal_id = db.execute(f"INSERT INTO goals(phone,{names}) VALUES(?,{parameters})",
                                 (target, *values)).lastrowid
            row = get_goal(db, goal_id)
            moment = now()
            save_revision(db, goal_id, row["revision"], fields, moment)
            goal_event(db, row, moment, "propose", "caretaker_submitted")
            return {"goal": view(row)}

    @router.put("/home/goals/{goal_id}")
    def edit_goal(goal_id: int, body: GoalInput, phone=Depends(identity)):
        fields = config(body)
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = scoped_goal(db, goal_id, phone, owner=True)
            revise = row["revision"] + 1
            revision_guard(row, body.revision)
            names = ",".join(f"{key}=?" for key in fields)
            values = [json.dumps(value) if key == "times" else value for key, value in fields.items()]
            db.execute(f"""UPDATE goals SET {names},state='proposed',revision=?,sharing=0,active_since=NULL
                            WHERE id=?""", (*values, revise, goal_id))
            cancel_goal_jobs(db, goal_id, "goal_revised")
            moment = now()
            save_revision(db, goal_id, revise, fields, moment)
            row = get_goal(db, goal_id)
            goal_event(db, row, moment, "propose", "caretaker_revised")
            return {"goal": view(row)}

    @router.post("/home/goals/{goal_id}/pause")
    def pause(goal_id: int, phone=Depends(identity)):
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = scoped_goal(db, goal_id, phone, owner=True)
            if row["state"] in ("active", "proposed"):
                db.execute("UPDATE goals SET state='paused',active_since=NULL WHERE id=?", (goal_id,))
                cancel_goal_jobs(db, goal_id, "caretaker_paused")
                goal_event(db, row, now(), "pause", "caretaker_paused")
            return {"goal": view(get_goal(db, goal_id))}

    @router.get("/me/goals")
    def parent_goals(phone=Depends(identity)):
        with database() as db:
            return {"goals": [view(row) for row in db.execute(
                f"{GOALS} WHERE g.phone=? AND m.state='active' ORDER BY g.id DESC", (phone,))]}

    @router.put("/me/goals/{goal_id}")
    def parent_consent(goal_id: int, body: ConsentInput, phone=Depends(identity)):
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = scoped_goal(db, goal_id, phone)
            revision_guard(row, body.revision)
            if body.accept and row["state"] not in ("active", "proposed"):
                raise HTTPException(409, "Ask your caretaker to propose the goal again.")
            moment = now()
            state = "active" if body.accept else "declined"
            share = bool(body.accept and body.sharing and row["share_requested"])
            if state != row["state"] or share != row["sharing"]:
                active_since = (row["active_since"] or utc(moment)) if body.accept else None
                db.execute("UPDATE goals SET state=?,sharing=?,active_since=? WHERE id=?",
                           (state, share, active_since, goal_id))
                reason = "parent_sharing_changed" if state == row["state"] else f"parent_{state}"
                goal_event(db, row, moment, "consent", reason)
            if not body.accept:
                cancel_goal_jobs(db, goal_id, "parent_declined")
            return {"goal": view(get_goal(db, goal_id))}

    @router.post("/me/goals/{goal_id}/help")
    def ask_family(goal_id: int, phone=Depends(identity)):
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = scoped_goal(db, goal_id, phone)
            if not goal_active(row, row["revision"]) or not can_notify_family(row):
                raise HTTPException(409, "Sharing and important updates must be approved for this goal.")
            moment = now()
            inserted = db.execute("INSERT OR IGNORE INTO goal_contacts VALUES(?,?,?,?)",
                                  (goal_id, row["revision"], day(moment), utc(moment))).rowcount
            if inserted:
                alert(db, row["owner"], moment, f"goal:help:{goal_id}:{row['revision']}")
                goal_event(db, row, moment, "family_update", "parent_requested")
            return {"requested": True}

    @router.get("/me/preferences")
    def preferences(phone=Depends(identity)):
        with database() as db:
            active_member(db, phone)
            return {"preferences": profile(db, phone)}

    @router.patch("/me/preferences")
    def save_preferences(body: ProfileInput, phone=Depends(identity)):
        validate_window(body.quiet_start, body.quiet_end)
        validate_window(body.window_start, body.window_end, daytime=True)
        fields = body.model_dump()
        with database() as db:
            active_member(db, phone)
            db.execute("""
                INSERT INTO goal_profiles(phone,quiet_start,quiet_end,window_start,window_end,read_aloud,large_text)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(phone) DO UPDATE SET quiet_start=excluded.quiet_start,
                quiet_end=excluded.quiet_end,window_start=excluded.window_start,window_end=excluded.window_end,
                read_aloud=excluded.read_aloud,large_text=excluded.large_text
            """, (phone, *fields.values()))
        return {"preferences": fields}

    app.include_router(router)


def profile(db, phone):
    row = db.execute("SELECT * FROM goal_profiles WHERE phone=?", (phone,)).fetchone()
    return ProfileInput(**dict(row)).model_dump() if row else ProfileInput().model_dump()


def alert(db, phone, moment, kind):
    db.execute("INSERT OR IGNORE INTO alerts(phone,day,kind) VALUES(?,?,?)", (phone, day(moment), kind))


def can_notify_family(row):
    return bool(row["kind"] in WELLBEING and row["share_requested"] and row["sharing"]
                and row["updates"] == "important")


def scoped_occurrence(db, phone, occurrence_id):
    return db.execute(f"{OCCURRENCES} WHERE o.id=? AND g.phone=?", (occurrence_id, phone)).fetchone()


def valid_target(db, phone, occurrence_id):
    row = scoped_occurrence(db, phone, occurrence_id)
    return bool(row and row["state"] == "active" and row["membership_state"] == "active"
                and row["revision"] == row["current_revision"] and row["status"] != "missed")


def alert_allowed(db, phone, kind, moment):
    parts = kind.split(":")
    if len(parts) != 4 or not parts[2].isdigit():
        return False
    if parts[1] == "care":
        occurrence_id = int(parts[2])
        if not valid_target(db, phone, occurrence_id):
            return False
        occurrence = scoped_occurrence(db, phone, occurrence_id)
        if occurrence["status"] not in ("no reply", "not yet", "unclear"):
            return False
        age = utc(moment)
        if parts[3] == "reminder":
            since = occurrence["sent_at"]
            if since is None:
                return False
            limit = since + 180
            due = occurrence["due_at"]
            if occurrence["goal_kind"] in FIXED and since < due + 60:
                limit = min(limit, due + 60)
            return age < limit
        if parts[3] == "follow-up":
            sent = db.execute("""
                SELECT at FROM goal_events WHERE occurrence_id=? AND action='follow_up'
                AND reason='confirmation_asked' ORDER BY id DESC LIMIT 1
            """, (occurrence_id,)).fetchone()
            return bool(sent and age < sent["at"] + 180)
        return False
    if parts[1] in ("help", "update") and parts[3].isdigit():
        goal_id, revision = int(parts[2]), int(parts[3])
        row = get_goal(db, goal_id)
        if not goal_active(row, revision) or row["owner"] != phone or not can_notify_family(row):
            return False
        if parts[1] == "help":
            return bool(db.execute("SELECT 1 FROM goal_contacts WHERE goal_id=? AND revision=? AND local_day=?",
                                   (goal_id, revision, day(moment))).fetchone())
        entry = db.execute("""
            SELECT source_message FROM goal_updates WHERE phone=? AND local_day=? AND goal_id=? AND revision=?
        """, (row["phone"], day(moment), goal_id, revision)).fetchone()
        result = latest_result(db, row)
        return bool(entry and result and entry["source_message"] == result["source_message"])
    return False


def pending_targets(db, phone, moment):
    return [
        {"goal_occurrence_id": row["id"], "label": row["label"], "kind": row["goal_kind"],
         "due": datetime.fromtimestamp(row["due_at"], timezone.utc).isoformat()}
        for row in db.execute(f"""
            {OCCURRENCES} WHERE g.phone=? AND g.state='active' AND m.state='active'
            AND o.revision=g.revision AND o.local_day=? AND o.kind='check'
            AND o.status IN ('no reply','not yet','unclear','pending')
            ORDER BY o.due_at DESC
        """, (phone, day(moment)))
    ]


def has_active_meal(db, phone):
    return bool(db.execute("""SELECT 1 FROM goals WHERE phone=? AND kind='meal' AND state='active' LIMIT 1""",
                           (phone,)).fetchone())


def stop(db, phone, moment):
    rows = db.execute(f"{GOALS} WHERE g.phone=? AND g.state IN ('active','proposed')", (phone,))
    for row in rows.fetchall():
        db.execute("UPDATE goals SET state='declined',sharing=0,active_since=NULL WHERE id=?", (row["id"],))
        cancel_goal_jobs(db, row["id"], "parent_stopped")
        goal_event(db, row, moment, "stop", "parent_stopped")
    unbound = db.execute("""
        SELECT * FROM goal_jobs WHERE phone=? AND goal_id IS NULL AND kind='inbound'
        AND state IN ('queued','running')
    """, (phone,)).fetchall()
    for job in unbound:
        clear_inbound(db, job)
        record_outcome(db, job, moment, "parent_stopped", state="stopped")


def allowed_periods(db, row, local_day, moment):
    prefs = profile(db, row["phone"])
    starts = [value for value in (row["window_start"], prefs["window_start"]) if value]
    ends = [value for value in (row["window_end"], prefs["window_end"]) if value]
    if not starts or not ends:
        return []
    start = utc(at(local_day, max(starts), moment))
    end = utc(at(local_day, min(ends), moment))
    periods = [(start, end)] if start < end else []
    for limits in (row, prefs):
        if not limits["quiet_start"] or not limits["quiet_end"]:
            continue
        quiet_start = utc(at(local_day, limits["quiet_start"], moment))
        quiet_end = utc(at(local_day, limits["quiet_end"], moment))
        if quiet_start < quiet_end:
            cuts = [(quiet_start, quiet_end)]
        else:
            midnight = utc(at(local_day, "00:00", moment))
            cuts = [(midnight, quiet_end), (quiet_start, midnight + 86400)]
        for cut_start, cut_end in cuts:
            trimmed = []
            for left, right in periods:
                if right <= cut_start or left >= cut_end:
                    trimmed.append((left, right))
                else:
                    if left < cut_start:
                        trimmed.append((left, cut_start))
                    if right > cut_end:
                        trimmed.append((cut_end, right))
            periods = trimmed
    return periods


def next_period(db, row, local_day, moment, first_time):
    for start, end in allowed_periods(db, row, local_day, moment):
        if first_time < end:
            return max(start, first_time), end
    return None


def queue(db, phone, key, kind, due, expires, *, goal_id=None, revision=None, local_day=None, arguments=None):
    db.execute("""
        INSERT OR IGNORE INTO goal_jobs(phone,goal_id,revision,action_key,kind,local_day,due_at,expires_at,arguments)
        VALUES(?,?,?,?,?,?,?,?,?)
    """, (phone, goal_id, revision, key, kind, local_day, due, expires, json.dumps(arguments or {})))


def queue_goal(db, row, local_day, kind, key, due, expires, **arguments):
    queue(db, row["phone"], key, kind, due, expires, goal_id=row["id"],
          revision=row["revision"], local_day=local_day, arguments=arguments)


def seed_fixed(db, row, moment):
    local_day = day(moment)
    for slot in json.loads(row["times"]):
        due = utc(at(local_day, slot, moment))
        if due < row["active_since"] // 60 * 60:
            continue
        # The default permits normal scheduling jitter but never reissues a stale dose reminder.
        allowed_delay = 15 * 60 if row["missed_policy"] == "catch_up" else 60
        expires = min(due + allowed_delay, utc(at(local_day, "00:00", moment)) + 86400)
        queue_goal(db, row, local_day, "fixed", f"fixed:{row['id']}:{row['revision']}:{local_day}:{slot}",
                   due, expires, slot=slot)


def seed_adaptive(db, row, moment):
    local_day = day(moment)
    period = next_period(db, row, local_day, moment, row["active_since"])
    if period is None:
        return
    due, expiry = period
    queue_goal(db, row, local_day, "plan", f"plan:{row['id']}:{row['revision']}:{local_day}", due, expiry)


def finish(db, job, outcome, *, state="done"):
    db.execute("UPDATE goal_jobs SET state=?,outcome=?,lease_until=NULL,claim=NULL WHERE id=?",
               (state, outcome, job["id"]))


def record_outcome(db, job, moment, reason, *, state="done", source=None, occurrence_id=None):
    finish(db, job, reason, state=state)
    event(db, job["phone"], moment, job["kind"], reason, goal_id=job["goal_id"], revision=job["revision"],
          source_message=source, occurrence_id=occurrence_id)


def check_state(db, row, local_day):
    return db.execute("""
        SELECT
            SUM(CASE WHEN kind='check' AND sent_at IS NOT NULL THEN 1 ELSE 0 END) as sent,
            MAX(CASE WHEN status IN ('no reply','not yet','unclear','pending') AND sent_at IS NOT NULL THEN 1 ELSE 0 END) AS open,
            MAX(CASE WHEN status IN ('reported','done','declined') THEN 1 ELSE 0 END) AS answered
        FROM goal_occurrences WHERE goal_id=? AND revision=? AND local_day=?
    """, (row["id"], row["revision"], local_day)).fetchone()


def parent_adaptive_count(db, phone, moment):
    start = utc(at(day(moment), "00:00", moment))
    return db.execute("""
        SELECT COUNT(*) FROM goal_events e JOIN goals g ON g.id=e.goal_id
        WHERE e.phone=? AND e.at>=? AND e.at<? AND g.kind NOT IN ('medicine','supplement')
        AND (e.action='prompt' AND e.reason='sent' OR e.action='follow_up' AND e.reason='confirmation_asked'
             OR e.action='clarification' AND e.reason='sent')
    """, (phone, start, start + 86400)).fetchone()[0]


def adaptive_block(db, row, local_day, moment):
    if row["kind"] not in FIXED and quiet_now(moment, profile(db, row["phone"])):
        return "quiet_hours"
    state = check_state(db, row, local_day)
    if state["answered"]:
        return "already_reported"
    if state["open"]:
        return "question_outstanding"
    if (state["sent"] or 0) >= row["max_checks"]:
        return "daily_limit"
    if parent_adaptive_count(db, row["phone"], moment) >= ADAPTIVE_DAILY_LIMIT:
        return "parent_daily_limit"
    return None


def make_occurrence(db, job, row, question, moment, *, slot=None, missed=False):
    db.execute("""
        INSERT OR IGNORE INTO goal_occurrences
        (goal_id,revision,action_key,local_day,local_slot,due_at,sent_at,kind,question,status)
        VALUES(?,?,?,?,?,?,?,'check',?,?)
    """, (row["id"], row["revision"], job["action_key"], job["local_day"], slot,
          job["due_at"], None if missed else utc(moment), question, "missed" if missed else "no reply"))
    return db.execute("SELECT * FROM goal_occurrences WHERE action_key=?", (job["action_key"],)).fetchone()


def can_follow(db, row, occurrence, moment):
    if (occurrence["status"] not in ("no reply", "not yet") or occurrence["waiting_message"] is not None
            or occurrence["clarified"]):
        return False
    if row["kind"] in FIXED:
        # A fixed-dose follow-up never asks the person to take another dose.
        return day(moment) == occurrence["local_day"]
    return (parent_adaptive_count(db, row["phone"], moment) < ADAPTIVE_DAILY_LIMIT
            and any(lower <= utc(moment) < upper for lower, upper in
                    allowed_periods(db, row, occurrence["local_day"], moment)))


def enqueue_follow_up(db, row, occurrence, expires):
    minutes = row["follow_up_minutes"]
    if minutes is None:
        return
    due = occurrence["sent_at"] + minutes * 60
    if due < expires:
        queue_goal(db, row, occurrence["local_day"], "follow_up", f"follow:{occurrence['id']}",
                   due, expires, occurrence_id=occurrence["id"])


def question_for(row):
    focused = goal_questions(row["kind"], row["language"], row["instructions"])
    return focused[0] if focused else QUESTION[row["kind"]][row["language"] == "hi"]


def deliver_job(db, job, moment, message):
    row = get_goal(db, job["goal_id"])
    if not goal_active(row, job["revision"]):
        record_outcome(db, job, moment, "goal_changed", state="stopped")
        return
    args = json.loads(job["arguments"])
    expired = utc(moment) >= job["expires_at"] or job["local_day"] != day(moment)
    if job["kind"] == "fixed":
        existing = db.execute("""
            SELECT 1 FROM goal_occurrences WHERE goal_id=? AND local_day=? AND local_slot=?
              AND sent_at IS NOT NULL
        """, (row["id"], job["local_day"], args["slot"])).fetchone()
        if existing:
            record_outcome(db, job, moment, "already_delivered")
            return
        question = question_for(row)
        late = utc(moment) >= job["due_at"] + 60
        if late and not expired:
            slot = args["slot"]
            question = (f"क्या आप {slot} बजे की तय योजना का पालन कर पाए?" if row["language"] == "hi"
                        else f"Were you able to follow your scheduled routine at {slot}?")
        occurrence = make_occurrence(db, job, row, question, moment, slot=args["slot"], missed=expired)
        if expired:
            record_outcome(db, job, moment, "missed_reminder", state="expired", occurrence_id=occurrence["id"])
            return
        body = question if late else row["instructions"] + "\n\n" + question
        follow_expires = utc(at(job["local_day"], "00:00", moment)) + 86400
    elif job["kind"] == "prompt":
        if args.get("companion") and not db.execute(
            "SELECT reminders FROM members WHERE phone=?", (row["phone"],)
        ).fetchone()[0]:
            record_outcome(db, job, moment, "reminders_paused", state="stopped")
            return
        block = adaptive_block(db, row, job["local_day"], moment)
        window = next_period(db, row, job["local_day"], moment, utc(moment))
        if expired or block or window is None or window[0] > utc(moment):
            record_outcome(db, job, moment, block or "outside_allowed_window", state="stopped")
            return
        question = args.get("question") or question_for(row)
        occurrence = make_occurrence(db, job, row, question, moment)
        body = question
        follow_expires = window[1]
    else:
        occurrence = db.execute("SELECT * FROM goal_occurrences WHERE id=?", (args["occurrence_id"],)).fetchone()
        if expired or not occurrence or not can_follow(db, row, occurrence, moment):
            record_outcome(db, job, moment, "no_follow_up_needed", state="stopped")
            return
        message(db, row["phone"], None, "raju", occurrence["question"],
                goal_occurrence_id=occurrence["id"], prompt_target=True)
        alert(db, row["phone"], moment, f"goal:care:{occurrence['id']}:follow-up")
        record_outcome(db, job, moment, "confirmation_asked", occurrence_id=occurrence["id"])
        return

    message(db, row["phone"], None, "raju", body, goal_occurrence_id=occurrence["id"], prompt_target=True)
    alert(db, row["phone"], moment, f"goal:care:{occurrence['id']}:reminder")
    if not args.get("companion") or row["kind"] in FIXED:
        enqueue_follow_up(db, row, occurrence, follow_expires)
    elif row["follow_up_minutes"]:
        due = utc(moment) + row["follow_up_minutes"] * 60
        if due < follow_expires:
            queue_goal(db, row, job["local_day"], "plan", f"follow:{occurrence['id']}", due, follow_expires,
                       occurrence_id=occurrence["id"], companion=True, purpose="review existing question")
    record_outcome(db, job, moment, "sent", occurrence_id=occurrence["id"])


def schedule(db, moment, message):
    """Seed daily work and deliver due deterministic jobs in one scheduler transaction."""
    for row in db.execute(f"{GOALS} WHERE g.state='active' AND m.state='active'").fetchall():
        if row["kind"] in FIXED:
            seed_fixed(db, row, moment)
        else:
            seed_adaptive(db, row, moment)
    jobs = db.execute("""
        SELECT * FROM goal_jobs WHERE kind IN ('fixed','prompt','follow_up') AND state='queued' AND due_at<=?
        ORDER BY due_at,id LIMIT 100
    """, (utc(moment),)).fetchall()
    for job in jobs:
        deliver_job(db, job, moment, message)


def enqueue_inbound(db, phone, message_id, target, moment, *, converse=False):
    item = db.execute("SELECT id FROM messages WHERE id=? AND phone=? AND sender='you'", (message_id, phone)).fetchone()
    if not item:
        return False
    if target is not None:
        if not valid_target(db, phone, target):
            return False
        occurrence = scoped_occurrence(db, phone, target)
        db.execute("UPDATE goal_occurrences SET waiting_message=? WHERE id=?", (message_id, target))
        group = {"goal_id": occurrence["goal_id"], "revision": occurrence["revision"]}
    elif not converse:
        exists = db.execute(f"""
            {GOALS} WHERE g.phone=? AND g.state='active' AND m.state='active'
            AND g.kind NOT IN ('medicine','supplement') LIMIT 1
        """, (phone,)).fetchone()
        if not exists:
            return False
        group = {}
    else:
        group = {}
    queue(db, phone, f"inbound:{message_id}", "inbound", utc(moment), utc(moment) + 2 * 86400,
          local_day=day(moment), arguments={"source": message_id, "target": target, "converse": converse}, **group)
    db.execute("UPDATE messages SET processing='agent_pending' WHERE id=? AND phone=?", (message_id, phone))
    return True


def clear_inbound(db, job, *, failed=False):
    if job["kind"] == "inbound":
        source = json.loads(job["arguments"])["source"]
        db.execute("UPDATE messages SET processing=?,media=NULL WHERE id=? AND phone=?",
                   ("failed" if failed else "done", source, job["phone"]))
        db.execute("UPDATE goal_occurrences SET waiting_message=NULL WHERE waiting_message=?", (source,))


def claim_job(db, moment):
    epoch = utc(moment)
    db.execute("BEGIN IMMEDIATE")
    db.execute("""
        UPDATE goal_jobs SET state='queued',lease_until=NULL,claim=NULL
        WHERE kind IN ('plan','inbound','family_review') AND state='running' AND lease_until<=? AND attempts<3
    """, (epoch,))
    expired = db.execute("""
        SELECT * FROM goal_jobs WHERE kind IN ('plan','inbound','family_review')
        AND (state='queued' AND expires_at<=? OR state='running' AND lease_until<=? AND attempts>=3)
        LIMIT 100
    """, (epoch, epoch)).fetchall()
    for job in expired:
        clear_inbound(db, job, failed=True)
        record_outcome(db, job, moment, "job_expired", state="expired")
    row = db.execute("""
        SELECT * FROM goal_jobs WHERE state='queued' AND kind IN ('plan','inbound','family_review')
        AND due_at<=? AND expires_at>? ORDER BY CASE kind WHEN 'inbound' THEN 0 ELSE 1 END,due_at,id LIMIT 1
    """, (epoch, epoch)).fetchone()
    if row is None:
        return None
    claim = secrets.token_hex(16)
    db.execute("""
        UPDATE goal_jobs SET state='running',lease_until=?,attempts=attempts+1,claim=? WHERE id=?
    """, (epoch + LEASE_SECONDS, claim, row["id"]))
    return db.execute("SELECT * FROM goal_jobs WHERE id=?", (row["id"],)).fetchone()


def latest_result(db, row, local_day=None):
    scope = " AND g.local_day=?" if local_day is not None else ""
    parameters = (row["id"], row["revision"]) if local_day is None else (row["id"], row["revision"], local_day)
    return db.execute(f"""
        SELECT r.*,g.local_day FROM goal_observations r JOIN goal_occurrences g ON r.occurrence_id=g.id
        WHERE r.goal_id=? AND r.revision=? {scope} ORDER BY r.source_message DESC LIMIT 1
    """, parameters).fetchone()


def context(db, row, local_day, *, targeted=False, question=None, remaining_minutes=0):
    latest = latest_result(db, row, local_day)
    earlier = db.execute("""
        SELECT r.status,r.recorded_at FROM goal_observations r
        WHERE r.goal_id=? AND r.revision=? ORDER BY r.id DESC LIMIT 4
    """, (row["id"], row["revision"])).fetchall()
    return {
        "goal_id": row["id"], "revision": row["revision"], "kind": row["kind"], "label": row["label"],
        "instructions": row["instructions"], "language": row["language"],
        "question": question or question_for(row), "remaining_minutes": remaining_minutes,
        "latest_status": latest["status"] if latest else "no reply", "targeted": targeted,
        "open": bool(check_state(db, row, local_day)["open"]), "local_day": local_day,
        "window_start": row["window_start"], "window_end": row["window_end"],
        "recent": [dict(value) for value in earlier],
    }


def planner_inputs(db, job, moment):
    row = get_goal(db, job["goal_id"])
    if not goal_active(row, job["revision"]):
        return None, "goal_changed"
    window = next_period(db, row, job["local_day"], moment, utc(moment))
    if job["local_day"] != day(moment) or window is None:
        return None, "outside_allowed_window"
    block = adaptive_block(db, row, job["local_day"], moment)
    if block:
        return None, block
    available = max(0, (window[1] - window[0]) // 60)
    return context(db, row, job["local_day"], remaining_minutes=available), None


def apply_plan(db, job, moment, proposal):
    model_context, reason = planner_inputs(db, job, moment)
    if reason:
        record_outcome(db, job, moment, reason, state="stopped")
        return
    if not isinstance(proposal, dict) or proposal.get("action") not in ("ask", "defer", "skip"):
        record_outcome(db, job, moment, "invalid_proposal", state="stopped")
        return
    if proposal["action"] == "skip":
        record_outcome(db, job, moment, "planner_skipped")
        return
    delay = proposal.get("delay_minutes", 0) if proposal["action"] == "defer" else 0
    if type(delay) is not int or delay < 0 or delay > model_context["remaining_minutes"]:
        record_outcome(db, job, moment, "invalid_delay", state="stopped")
        return
    row = get_goal(db, job["goal_id"])
    when = utc(moment) + delay * 60
    window = next_period(db, row, job["local_day"], moment, when)
    if window is None or window[0] > when and delay:
        record_outcome(db, job, moment, "outside_allowed_window", state="stopped")
        return
    due, expiry = window
    proposed_question = proposal.get("question")
    allowed = goal_questions(row["kind"], row["language"], row["instructions"])
    question = proposed_question if proposed_question in allowed else question_for(row)
    queue_goal(db, row, job["local_day"], "prompt", f"prompt:{job['action_key']}", due, expiry,
               question=question)
    record_outcome(db, job, moment, "planner_deferred" if delay else "planner_approved")


def inbound_inputs(db, job):
    args = json.loads(job["arguments"])
    item = db.execute("""SELECT r.*,m.language FROM messages r JOIN members m ON r.phone=m.phone
                      WHERE r.id=? AND r.phone=? AND r.sender='you' AND m.state='active'""",
                      (args["source"], job["phone"])).fetchone()
    if not item:
        return None, [], None
    target_id = args["target"]
    occurrence = None
    contexts = []
    if target_id is not None:
        occurrence = scoped_occurrence(db, job["phone"], target_id)
        if not valid_target(db, job["phone"], target_id) or occurrence["waiting_message"] != item["id"]:
            return item, [], None
        row = get_goal(db, occurrence["goal_id"])
        contexts.append(context(db, row, occurrence["local_day"], targeted=True, question=occurrence["question"]))
    rows = db.execute(f"""
        {GOALS} WHERE g.phone=? AND g.state='active' AND m.state='active'
        AND g.kind NOT IN ('medicine','supplement') AND g.id!=? ORDER BY g.id DESC LIMIT ?
    """, (job["phone"], occurrence["goal_id"] if occurrence else 0, 8 - len(contexts))).fetchall()
    contexts.extend(context(db, row, job["local_day"]) for row in rows)
    return item, contexts, occurrence


def conversation_context(db, item, candidates, moment):
    rows = db.execute("""
        SELECT sender,body,created FROM messages WHERE phone=? AND id<? AND body!='' AND created>=?
        ORDER BY id DESC LIMIT 8
    """, (item["phone"], item["id"], (moment - timedelta(days=3)).isoformat())).fetchall()
    recent = [{"speaker": "parent" if row["sender"] == "you" else "raju", "text": row["body"][:360], "sent_at": row["created"]}
              for row in reversed(rows)]
    focused = []
    for candidate in candidates:
        if candidate["kind"] in FIXED:
            continue
        if not candidate["instructions"] and not candidate["targeted"]:
            continue
        observations = db.execute("""
            SELECT detail FROM goal_observations WHERE goal_id=? AND revision=? AND detail!=''
              AND recorded_at>=? AND source_message<?
            ORDER BY source_message DESC LIMIT 2
        """, (candidate["goal_id"], candidate["revision"], utc(moment - timedelta(days=3)), item["id"])).fetchall()
        focused.append({"label": candidate["label"], "focus": candidate["instructions"][:240],
                        "recent_reports": [row["detail"][:180] for row in observations]})
        if len(focused) == 3:
            break
    return {"recent": recent, "goals": focused, "timing": timing(db, item["phone"], moment, profile(db, item["phone"]), item)}


def input_body(item, transcribe, *, read_voice=None):
    if item["kind"] == "text":
        return item["body"].strip()
    if item["kind"] == "voice" and transcribe is not None and item["media"]:
        return transcribe(item["media"]).strip()
    if item["kind"] == "voice" and read_voice is not None and item["media"]:
        return read_voice(item).strip()
    return ""


def observation_occurrence(db, row, local_day, moment, target):
    if target:
        return target
    latest = db.execute("""
        SELECT * FROM goal_occurrences WHERE goal_id=? AND revision=? AND local_day=?
        AND status!='missed' ORDER BY due_at DESC,id DESC LIMIT 1
    """, (row["id"], row["revision"], local_day)).fetchone()
    if latest:
        return latest
    key = f"reported:{row['id']}:{row['revision']}:{local_day}"
    result = db.execute("""
        INSERT INTO goal_occurrences(goal_id,revision,action_key,local_day,due_at,kind,question)
        VALUES(?,?,?,?,?,'report',?) RETURNING *
    """, (row["id"], row["revision"], key, local_day, utc(moment), question_for(row)))
    return result.fetchone()


def cancel_redundant(db, row, occurrence, moment):
    stages = db.execute("""
        SELECT * FROM goal_jobs WHERE goal_id=? AND revision=? AND local_day=?
        AND state IN ('queued','running') AND (action_key=? OR kind IN ('plan','prompt'))
    """, (row["id"], row["revision"], occurrence["local_day"], f"follow:{occurrence['id']}")).fetchall()
    for stage in stages:
        record_outcome(db, stage, moment, "already_reported", state="stopped", occurrence_id=occurrence["id"])


def note_family_review(db, row, occurrence, previous, source, status, moment):
    if not can_notify_family(row) or status not in ("reported", "done", "declined"):
        return
    local_day = day(moment)
    if db.execute("SELECT 1 FROM goal_updates WHERE phone=? AND local_day=?", (row["phone"], local_day)).fetchone():
        return
    changed = status != previous if previous else row["kind"] == "change" and status == "reported"
    if changed:
        since = utc(at(local_day, "00:00", moment))
        queue_goal(db, row, local_day, "family_review", f"family:{row['id']}:{row['revision']}:{local_day}",
                   utc(moment), since + 86400, source=source, previous_status=previous, occurrence_id=occurrence["id"])


def save_observation(db, row, item, occurrence, status, detail, moment):
    if occurrence["source_message"] and occurrence["source_message"] >= item["id"]:
        return False
    previous = latest_result(db, row)
    changed = db.execute("""
        INSERT OR IGNORE INTO goal_observations
        (goal_id,revision,occurrence_id,source_message,recorded_at,status,detail) VALUES(?,?,?,?,?,?,?)
    """, (row["id"], row["revision"], occurrence["id"], item["id"], utc(moment), status, detail)).rowcount
    if not changed:
        return False
    db.execute("UPDATE goal_occurrences SET source_message=?,status=? WHERE id=?",
               (item["id"], status, occurrence["id"]))
    goal_event(db, row, moment, "observation", status.replace(" ", "_"), source_message=item["id"],
               occurrence_id=occurrence["id"])
    if status in CLOSED:
        cancel_redundant(db, row, occurrence, moment)
        note_family_review(db, row, occurrence, previous["status"] if previous else None, item["id"], status, moment)
    return True


def acknowledge(db, row, occurrence, status, moment, message):
    hindi = row["language"] == "hi"
    if status == "unclear":
        if occurrence["clarified"] or not occurrence["sent_at"]:
            return
        if row["kind"] not in FIXED and parent_adaptive_count(db, row["phone"], moment) >= ADAPTIVE_DAILY_LIMIT:
            return
        db.execute("UPDATE goal_occurrences SET clarified=1 WHERE id=?", (occurrence["id"],))
        body = ("पक्का करने के लिए फिर पूछ रहा हूँ: " if hindi else "Just to confirm: ") + occurrence["question"]
        goal_event(db, row, moment, "clarification", "sent", occurrence_id=occurrence["id"])
    else:
        templates = {
            "done": ("Thanks. I recorded that you did it.", "ठीक है, दर्ज कर लिया।"),
            "reported": ("Thanks, I saved your update.", "धन्यवाद, मैंने आपका जवाब दर्ज किया।"),
            "not yet": ("I recorded that it hasn’t happened yet.", "ठीक है, अभी नहीं दर्ज किया।"),
            "declined": ("Okay, I recorded that you skipped it.", "ठीक है, दर्ज किया कि आपने ऐसा नहीं किया।"),
        }
        body = templates[status][hindi]
    message(db, row["phone"], None, "raju", body, goal_occurrence_id=occurrence["id"],
            prompt_target=status == "unclear")


def apply_inbound(db, job, snapshot, body, decisions, conversation_reply, moment, message):
    item, contexts, target = inbound_inputs(db, job)
    source = json.loads(job["arguments"])["source"]
    if not item or not contexts and not json.loads(job["arguments"]).get("converse"):
        clear_inbound(db, job)
        record_outcome(db, job, moment, "target_changed", source=source, state="stopped")
        return
    if item["kind"] == "voice":
        if not body:
            clear_inbound(db, job, failed=True)
            reply = ("आवाज़ साफ़ नहीं सुनाई दी। फिर से बोलें या लिखकर भेजें।" if item["language"] == "hi"
                     else "I couldn’t hear any words in that recording. Try speaking again or type your message.")
            message(db, job["phone"], None, "raju", reply)
            record_outcome(db, job, moment, "voice_unreadable", source=source, state="failed")
            return
        db.execute("UPDATE messages SET body=? WHERE id=? AND phone=?", (body[:2000], source, job["phone"]))
        family.capture_help(db, job["phone"], source, body, moment)
    candidates = {entry["goal_id"]: entry["revision"] for entry in snapshot}
    permitted = {entry["goal_id"] for entry in contexts}
    decisions = decisions if isinstance(decisions, list) else []
    if target and not any(isinstance(decision, dict) and decision.get("goal_id") == target["goal_id"]
                          for decision in decisions):
        decisions = [*decisions, {"goal_id": target["goal_id"], "status": "unclear", "detail": ""}]
    applied = []
    seen = set()
    for decision in decisions:
        if not isinstance(decision, dict):
            continue
        goal_id, status = decision.get("goal_id"), decision.get("status")
        if (type(goal_id) is not int or goal_id in seen or goal_id not in permitted or goal_id not in candidates
                or not isinstance(status, str) or status not in RESULTS):
            continue
        seen.add(goal_id)
        row = get_goal(db, goal_id)
        if not goal_active(row, candidates[goal_id]):
            continue
        selected = target if target and goal_id == target["goal_id"] else None
        if row["kind"] in FIXED and (selected is None or status == "reported"):
            continue
        if selected is None and status == "unclear":
            continue
        occurrence = observation_occurrence(db, row, job["local_day"], moment, selected)
        detail = decision.get("detail")
        if not isinstance(detail, str) or len(detail) > 240 or detail not in body:
            detail = ""
        if save_observation(db, row, item, occurrence, status, detail, moment):
            applied.append((row, occurrence, status))
    current = {(entry["goal_id"], entry["revision"]) for entry in contexts}
    original = {(entry["goal_id"], entry["revision"]) for entry in snapshot}
    if conversation_reply and original == current and not any(status == "unclear" for _, _, status in applied):
        message(db, job["phone"], None, "raju", conversation_reply)
    elif len(applied) > 1:
        body = "मैंने आपके जवाब दर्ज किए।" if applied[0][0]["language"] == "hi" else "Thanks, I saved your updates."
        message(db, job["phone"], None, "raju", body)
        for row, occurrence, status in applied:
            if status == "unclear":
                acknowledge(db, row, occurrence, status, moment, message)
    elif applied:
        acknowledge(db, *applied[0], moment, message)
    elif target is None:
        body = "आपका संदेश मिल गया।" if item["language"] == "hi" else "I received your message."
        message(db, job["phone"], None, "raju", body)
    clear_inbound(db, job)
    record_outcome(db, job, moment, "observation_saved" if applied else "no_matching_observation", source=source)


def family_inputs(db, job, moment):
    row = get_goal(db, job["goal_id"])
    if not goal_active(row, job["revision"]) or not can_notify_family(row) or day(moment) != job["local_day"]:
        return None, "sharing_disabled"
    args = json.loads(job["arguments"])
    latest = latest_result(db, row)
    if not latest or latest["source_message"] != args["source"]:
        return None, "superseded_result"
    if db.execute("SELECT 1 FROM goal_updates WHERE phone=? AND local_day=?",
                  (row["phone"], job["local_day"])).fetchone():
        return None, "update_limit"
    previous = args["previous_status"]
    return {
        "goal_id": row["id"], "kind": row["kind"], "language": row["language"],
        "status": latest["status"], "previous_status": previous,
        "changed": latest["status"] != previous if previous else row["kind"] == "change",
        "notify_allowed": True,
    }, None


def apply_update(db, job, moment, result):
    context, reason = family_inputs(db, job, moment)
    if reason:
        record_outcome(db, job, moment, reason, state="stopped")
        return
    row = get_goal(db, job["goal_id"])
    source = json.loads(job["arguments"])["source"]
    outcome = result.get("action") if isinstance(result, dict) else None
    suggestion = result.get("suggestion") if isinstance(result, dict) else None
    options = FAMILY_QUESTIONS.get(row["kind"], ())
    if suggestion in options:
        db.execute("INSERT OR IGNORE INTO goal_suggestions VALUES(?,?,?,?)",
                   (row["id"], row["revision"], source, suggestion))
    if outcome != "notify" or not context["changed"]:
        record_outcome(db, job, moment, "planner_skipped" if outcome == "skip" else "included_in_digest")
        return
    created = db.execute("INSERT OR IGNORE INTO goal_updates VALUES(?,?,?,?,?,?)",
                         (row["phone"], day(moment), row["id"], row["revision"], source, utc(moment))).rowcount
    if created:
        alert(db, row["owner"], moment, f"goal:update:{row['id']}:{row['revision']}")
    record_outcome(db, job, moment, "family_update_queued" if created else "update_limit", source=source)


def process_job(database, now, message, plan, interpret, transcribe=None, update=None, compose=None, companion=None,
                *, read_voice=None, normalize=None):
    """Claim one due model job, run the callback outside the write transaction, and validate its result."""
    moment = now()
    with database() as db:
        job = claim_job(db, moment)
    if job is None:
        return False
    try:
        if companion and companion(job, moment):
            return True
        with database() as db:
            if job["kind"] == "plan":
                payload, reason = planner_inputs(db, job, moment)
            elif job["kind"] == "family_review":
                payload, reason = family_inputs(db, job, moment)
            else:
                item, candidates, _target = inbound_inputs(db, job)
                converse = bool(json.loads(job["arguments"]).get("converse"))
                reason = "target_changed" if not item or not candidates and not converse else None
                history = conversation_context(db, item, candidates, moment) if not reason and compose else {}
                payload = (item, candidates, history)
        if not reason and job["kind"] == "plan":
            result = plan(payload)
        elif not reason and job["kind"] == "family_review":
            result = update(payload) if update else {"action": "digest"}
        elif not reason:
            item, candidates, history = payload
            body = input_body(item, transcribe, read_voice=read_voice)
            language = item["language"]
            model_text = normalize(body, item["body_language"] or language) if normalize else body
            prior = history.get("recent", [])
            if prior and prior[-1]["speaker"] == "raju" and "?" in prior[-1]["text"]:
                last_question = prior[-1]["text"]
                physical = [candidate for candidate in candidates if candidate["kind"] == "physical"]
                if (len(physical) == 1 and not any(candidate["targeted"] for candidate in candidates)
                        and (KNEE.search(last_question) or walking_focus(last_question))):
                    physical[0]["conversation_focus"] = True
            decisions = interpret(model_text, candidates, language) if model_text and candidates else []
            fixed_reply = any(candidate["targeted"] and candidate["kind"] in FIXED for candidate in candidates)
            spoken = compose(model_text, history, language) if compose and model_text and not fixed_reply else None
            result = (candidates, body, decisions, spoken)
        else:
            result = None
    except Exception as error:
        retry_job(database, job, now(), type(error).__name__, message)
        return True

    moment = now()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT state,claim FROM goal_jobs WHERE id=?", (job["id"],)).fetchone()
        if not current or current["state"] != "running" or current["claim"] != job["claim"]:
            return True
        if reason or utc(moment) >= job["expires_at"]:
            clear_inbound(db, job)
            record_outcome(db, job, moment, reason or "job_expired", state="stopped")
        elif job["kind"] == "plan":
            apply_plan(db, job, moment, result)
        elif job["kind"] == "family_review":
            apply_update(db, job, moment, result)
        else:
            apply_inbound(db, job, *result, moment, message)
    return True


def retry_job(database, job, moment, error_type, message):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT state,claim FROM goal_jobs WHERE id=?", (job["id"],)).fetchone()
        if not current or current["state"] != "running" or current["claim"] != job["claim"]:
            return
        delay = 15 * job["attempts"]
        if job["attempts"] < 3 and utc(moment) + delay < job["expires_at"]:
            db.execute("""
                UPDATE goal_jobs SET state='queued',due_at=?,claim=NULL,lease_until=NULL,outcome='provider_retry'
                WHERE id=?
            """, (utc(moment) + delay, job["id"]))
        else:
            if job["kind"] == "inbound":
                item, _, _ = inbound_inputs(db, job)
                if item and item["kind"] == "voice":
                    body = ("मैं इस आवाज़ के संदेश को समझ नहीं पाया। फिर बोलें या लिखकर भेजें।"
                            if item["language"] == "hi" else
                            "I couldn’t understand that voice note. Please try again or type your message.")
                    message(db, job["phone"], None, "raju", body)
            clear_inbound(db, job, failed=True)
            record_outcome(db, job, moment, "provider_failed", state="failed")
    print("Raju goal worker:", error_type, flush=True)


def next_action(db, row, moment):
    queued = db.execute("""
        SELECT min(due_at) FROM goal_jobs WHERE goal_id=? AND revision=?
          AND state='queued' AND kind IN ('fixed','prompt','follow_up','plan') AND expires_at>?
    """, (row["id"], row["revision"], utc(moment))).fetchone()[0]
    if queued is not None:
        return datetime.fromtimestamp(queued, timezone.utc).isoformat()
    if row["kind"] in FIXED:
        slots = json.loads(row["times"])
        for local_day in (day(moment), day(moment + timedelta(days=1))):
            for slot in slots:
                due = at(local_day, slot, moment)
                if utc(due) > utc(moment):
                    return due.isoformat()
    return None


def dashboard(db, owner, moment):
    rows = db.execute(f"""
        {GOALS} WHERE m.owner=? AND m.state='active' AND g.state='active'
        AND g.share_requested=1 AND g.sharing=1 ORDER BY m.name,g.label
    """, (owner,)).fetchall()
    result = []
    for row in rows:
        latest = db.execute("""
            SELECT * FROM goal_occurrences WHERE goal_id=? AND revision=?
            ORDER BY local_day DESC,due_at DESC,id DESC LIMIT 1
        """, (row["id"], row["revision"])).fetchone()
        contact = db.execute("SELECT 1 FROM goal_contacts WHERE goal_id=? AND revision=? AND local_day=?",
                             (row["id"], row["revision"], day(moment))).fetchone()
        status = ("pending" if latest["waiting_message"] is not None else latest["status"]) if latest else "not scheduled yet"
        self_report = bool(latest and latest["source_message"])
        suggestion = None
        if self_report:
            proposed = db.execute("""
                SELECT text FROM goal_suggestions WHERE goal_id=? AND revision=? AND source_message=?
            """, (row["id"], row["revision"], latest["source_message"])).fetchone()
            suggestion = proposed["text"] if proposed else SUGGESTIONS[row["kind"]]
        detail = {
            "reported": "Shared a report", "done": "Confirmed completion", "declined": "Reported skipping it",
            "not yet": "Reported it hasn’t happened yet", "unclear": "Reply needs clarification",
            "no reply": "Waiting for a response", "missed": "Reminder wasn’t delivered within its allowed time",
            "pending": "Processing a response",
        }.get(status, "")
        result.append({
            "name": row["name"], "label": row["label"], "kind": row["kind"], "status": status,
            "detail": "Asked for you to reach out" if contact else detail,
            "next_at": next_action(db, row, moment), "self_report": self_report,
            "as_of": latest["local_day"] if latest else None,
            "suggestion": "Can I give you a call?" if contact else suggestion,
        })
    return result


def digest_allowed(db, owner, moment):
    return bool(db.execute("""
        SELECT 1 FROM goals g JOIN members m ON m.phone=g.phone JOIN goal_occurrences o ON o.goal_id=g.id
        WHERE m.owner=? AND m.state='active' AND g.state='active' AND g.share_requested=1 AND g.sharing=1
        AND o.revision=g.revision AND o.local_day=? LIMIT 1
    """, (owner, day(moment))).fetchone())
