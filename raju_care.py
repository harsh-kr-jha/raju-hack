"""Condition notes, routine permissions and scheduled care occurrences."""
from datetime import datetime, timedelta
import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints


SCHEMA = """
CREATE TABLE IF NOT EXISTS conditions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phone TEXT NOT NULL REFERENCES members(phone) ON DELETE CASCADE,
    title TEXT NOT NULL, note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS conditions_by_member ON conditions(phone);
CREATE TABLE IF NOT EXISTS routines(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    condition_id INTEGER NOT NULL REFERENCES conditions(id) ON DELETE CASCADE,
    label TEXT NOT NULL, prompt TEXT NOT NULL, question TEXT NOT NULL,
    times TEXT NOT NULL, follow_up_minutes INTEGER,
    share_summary INTEGER NOT NULL DEFAULT 0, sharing INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'draft', revision INTEGER NOT NULL DEFAULT 1,
    active_since TEXT
);
CREATE INDEX IF NOT EXISTS routines_by_condition ON routines(condition_id);
CREATE TABLE IF NOT EXISTS care_occurrences(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    routine_id INTEGER NOT NULL REFERENCES routines(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL, due TEXT NOT NULL, sent TEXT NOT NULL,
    label TEXT NOT NULL, prompt TEXT NOT NULL, question TEXT NOT NULL,
    follow_up_at TEXT, followed_up INTEGER NOT NULL DEFAULT 0,
    clarified INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'no reply', latest INTEGER,
    UNIQUE(routine_id, due)
);
CREATE INDEX IF NOT EXISTS care_occurrences_by_due ON care_occurrences(due);
CREATE TABLE IF NOT EXISTS care_events(
    id INTEGER PRIMARY KEY,
    routine_id INTEGER NOT NULL REFERENCES routines(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL, at TEXT NOT NULL, event TEXT NOT NULL,
    occurrence_id INTEGER REFERENCES care_occurrences(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS message_audio(
    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    bytes BLOB NOT NULL, content_type TEXT NOT NULL, created TEXT NOT NULL
);
"""


ConditionTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
ConditionNote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
RoutineLine = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]


class ConditionInput(BaseModel):
    title: ConditionTitle
    note: ConditionNote


class RoutineInput(BaseModel):
    label: ConditionTitle
    prompt: RoutineLine
    question: Annotated[str, StringConstraints(strip_whitespace=True, max_length=240)] = ""
    times: list[str] = Field(min_length=1, max_length=3)
    follow_up_minutes: int | None = Field(default=None, ge=5, le=120)
    share_summary: bool = False
    revision: int | None = Field(default=None, ge=1)


class RoutineConsent(BaseModel):
    accept: bool
    sharing: bool = False
    revision: int | None = Field(default=None, ge=1)


ROUTINES = """
    SELECT r.*, c.phone, c.title condition_title, m.owner, m.state membership_state,
           EXISTS(SELECT 1 FROM care_events e WHERE e.routine_id=r.id
                  AND e.revision=r.revision AND e.event='timing_review_suggested') review_needed
    FROM routines r JOIN conditions c ON c.id=r.condition_id JOIN members m ON m.phone=c.phone
"""


def initialize(db):
    db.executescript(SCHEMA)
    db.execute("BEGIN IMMEDIATE")
    columns = {row["name"] for row in db.execute("PRAGMA table_info(messages)")}
    if "occurrence_id" not in columns:
        db.execute("ALTER TABLE messages ADD COLUMN occurrence_id INTEGER")
    if "prompt_target" not in columns:
        db.execute("ALTER TABLE messages ADD COLUMN prompt_target INTEGER NOT NULL DEFAULT 0")


def visible(row):
    result = dict(row)
    result["times"] = json.loads(result["times"])
    for flag in ("share_summary", "sharing"):
        result[flag] = bool(result[flag])
    if result["prompt"]:
        result["tools"] = ["reminder"]
        if result["question"]:
            result["tools"].append("check_in")
        if result["follow_up_minutes"] is not None:
            result["tools"].append("follow_up")
    review_needed = result.pop("review_needed", False)
    if review_needed and result["sharing"] and result["state"] == "active":
        result["review_reason"] = "Several recent check-ins needed a later reply or clarification. Review the timing or question."
    if result["state"] == "draft" and not result["prompt"]:
        result["setup_question"] = "What would you like Raju to remind them about?"
    return {key: value for key, value in result.items()
            if key not in {"phone", "owner", "membership_state", "active_since"}}


def accessible_routine(db, routine_id, phone, caretaker):
    scope = "m.owner=?" if caretaker else "c.phone=? AND m.state='active' AND r.state!='draft'"
    row = db.execute(f"{ROUTINES} WHERE r.id=? AND {scope}", (routine_id, phone)).fetchone()
    if not row:
        raise HTTPException(404, "This routine is unavailable.")
    return row


def condition_routines(db, condition_id):
    return [visible(row) for row in db.execute(
        f"{ROUTINES} WHERE c.id=? ORDER BY r.id DESC", (condition_id,))]


def event(db, routine_id, revision, value, at, occurrence_id=None):
    db.execute("INSERT INTO care_events(routine_id,revision,at,event,occurrence_id) VALUES(?,?,?,?,?)",
               (routine_id, revision, at.isoformat(), value, occurrence_id))


def revise_guard(row, revision):
    if revision is not None and row["revision"] != revision:
        raise HTTPException(409, "This routine changed. Refresh before updating it.")


def insert_draft(db, condition_id, draft, moment):
    row = db.execute(
        """INSERT INTO routines(condition_id,label,prompt,question,times,follow_up_minutes,share_summary)
           VALUES(?,?,?,?,?,?,0) RETURNING id,revision""",
        (condition_id, draft["label"], draft["prompt"], draft["question"],
         json.dumps(draft["times"]), draft["follow_up_minutes"]),
    ).fetchone()
    event(db, row["id"], row["revision"], "drafted", moment)
    return row["id"]


def current_draft(db, condition_id):
    return db.execute(
        f"{ROUTINES} WHERE c.id=? AND r.state='draft' ORDER BY r.id DESC LIMIT 1",
        (condition_id,),
    ).fetchone()


def add_default_draft(title):
    # A condition by itself supplies no concrete care instructions.
    return {"label": title, "prompt": "", "question": "", "times": [], "follow_up_minutes": None}


def draft_context(db, condition_id):
    # Only include routine outcomes that the parent chose to share.
    return [
        f"Previous approved check-in on {row['due'][:10]}: {row['status']}"
        for row in db.execute("""
            SELECT o.due,o.status FROM care_occurrences o JOIN routines r ON o.routine_id=r.id
            WHERE r.condition_id=? AND r.state='active' AND r.share_summary=1 AND r.sharing=1
              AND o.revision=r.revision
            ORDER BY o.due DESC LIMIT 6
        """, (condition_id,))
    ]


def attach_routes(app, database, identity, clock, now, draft):
    router = APIRouter()

    def owned_member(db, phone, owner):
        row = db.execute("SELECT * FROM members WHERE phone=? AND owner=?", (phone, owner)).fetchone()
        if not row:
            raise HTTPException(404, "This parent is unavailable.")
        return row

    def owned_condition(db, condition_id, owner):
        row = db.execute("""
            SELECT c.*, m.language FROM conditions c JOIN members m ON c.phone=m.phone
            WHERE c.id=? AND m.owner=?
        """, (condition_id, owner)).fetchone()
        if not row:
            raise HTTPException(404, "This condition is unavailable.")
        return row

    @router.get("/home/members/{target}/conditions")
    def conditions(target: str, phone=Depends(identity)):
        with database() as db:
            owned_member(db, target, phone)
            rows = db.execute("SELECT id,title,note FROM conditions WHERE phone=? ORDER BY id DESC", (target,))
            return {"conditions": [dict(row, routines=condition_routines(db, row["id"])) for row in rows]}

    @router.post("/home/members/{target}/conditions")
    def create_condition(target: str, body: ConditionInput, phone=Depends(identity)):
        with database() as db:
            parent = owned_member(db, target, phone)
        proposed = draft(body.title, body.note, parent["language"], ())
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            owned_member(db, target, phone)
            condition = db.execute("""
                INSERT INTO conditions(phone,title,note) VALUES(?,?,?) RETURNING id,title,note
            """, (target, body.title, body.note)).fetchone()
            insert_draft(db, condition["id"], proposed, now())
            return {"condition": dict(condition, routines=condition_routines(db, condition["id"]))}

    @router.post("/home/conditions/{condition_id}/suggest")
    def suggest(condition_id: int, phone=Depends(identity)):
        with database() as db:
            record = owned_condition(db, condition_id, phone)
            existing = current_draft(db, condition_id)
            if existing:
                return {"routine": visible(existing)}
            recent = draft_context(db, condition_id)
        proposed = draft(record["title"], record["note"], record["language"], recent)
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            owned_condition(db, condition_id, phone)
            existing = current_draft(db, condition_id)
            if existing:
                return {"routine": visible(existing)}
            routine_id = insert_draft(db, condition_id, proposed, now())
            return {"routine": visible(accessible_routine(db, routine_id, phone, caretaker=True))}

    @router.put("/home/routines/{routine_id}")
    def approve(routine_id: int, body: RoutineInput, phone=Depends(identity)):
        times = sorted(set(map(clock, body.times)))
        if not body.question and (body.follow_up_minutes is not None or body.share_summary):
            raise HTTPException(422, "Add a confirmation question before enabling follow-up or sharing.")
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = accessible_routine(db, routine_id, phone, caretaker=True)
            revise_guard(row, body.revision)
            revision = row["revision"] + 1
            db.execute("""
                UPDATE routines SET label=?,prompt=?,question=?,times=?,follow_up_minutes=?,
                    share_summary=?,sharing=0,state='proposed',revision=?,active_since=NULL WHERE id=?
            """, (body.label, body.prompt, body.question, json.dumps(times),
                  body.follow_up_minutes, body.share_summary, revision, routine_id))
            event(db, routine_id, revision, "caretaker_approved", now())
            return {"routine": visible(accessible_routine(db, routine_id, phone, caretaker=True))}

    @router.post("/home/routines/{routine_id}/pause")
    def pause(routine_id: int, phone=Depends(identity)):
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = accessible_routine(db, routine_id, phone, caretaker=True)
            if row["state"] in ("active", "proposed"):
                db.execute("UPDATE routines SET state='paused',active_since=NULL WHERE id=?", (routine_id,))
                event(db, routine_id, row["revision"], "caretaker_paused", now())
            return {"routine": visible(accessible_routine(db, routine_id, phone, caretaker=True))}

    @router.get("/me/routines")
    def parent_routines(phone=Depends(identity)):
        with database() as db:
            rows = db.execute(f"""
                {ROUTINES} WHERE c.phone=? AND m.state='active' AND r.state!='draft' ORDER BY r.id DESC
            """, (phone,))
            return {"routines": [visible(row) for row in rows]}

    @router.put("/me/routines/{routine_id}")
    def parent_consent(routine_id: int, body: RoutineConsent, phone=Depends(identity)):
        moment = now()
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = accessible_routine(db, routine_id, phone, caretaker=False)
            revise_guard(row, body.revision)
            if body.accept and row["state"] not in ("active", "proposed"):
                raise HTTPException(409, "Ask your caretaker to propose this routine again.")
            state = "active" if body.accept else "declined"
            sharing = bool(body.accept and body.sharing and row["share_summary"])
            if state != row["state"] or sharing != row["sharing"]:
                active_since = (row["active_since"] or moment.isoformat()) if body.accept else None
                db.execute("UPDATE routines SET state=?,sharing=?,active_since=? WHERE id=?",
                           (state, sharing, active_since, routine_id))
                action = "parent_sharing_updated" if state == row["state"] else f"parent_{state}"
                event(db, routine_id, row["revision"], action, moment)
            return {"routine": visible(accessible_routine(db, routine_id, phone, caretaker=False))}

    app.include_router(router)


def queue_alert(db, phone, moment, occurrence_id, stage):
    db.execute("INSERT OR IGNORE INTO alerts(phone,day,kind) VALUES(?,?,?)",
               (phone, moment.date().isoformat(), f"care:{occurrence_id}:{stage}"))


def stop_routines(db, phone, moment):
    for row in db.execute(f"{ROUTINES} WHERE c.phone=? AND r.state IN ('active','proposed')", (phone,)).fetchall():
        db.execute("UPDATE routines SET state='declined',sharing=0,active_since=NULL WHERE id=?", (row["id"],))
        event(db, row["id"], row["revision"], "parent_stopped", moment)


def schedule(db, moment, message):
    day = moment.date().isoformat()
    routines = db.execute(f"{ROUTINES} WHERE r.state='active' AND m.state='active'")
    for row in routines:
        for slot in json.loads(row["times"]):
            due = datetime.fromisoformat(f"{day}T{slot}").replace(tzinfo=moment.tzinfo)
            approved = datetime.fromisoformat(row["active_since"])
            # Allow approval during the scheduled minute and a short catch-up on restart.
            if due < approved.replace(second=0, microsecond=0) or not due <= moment < due + timedelta(hours=2):
                continue
            followup = row["follow_up_minutes"]
            follow_at = (moment + timedelta(minutes=followup)).isoformat() if followup else None
            occurrence = db.execute("""
                INSERT OR IGNORE INTO care_occurrences(routine_id,revision,due,sent,label,prompt,question,follow_up_at,status)
                VALUES(?,?,?,?,?,?,?,?,?) RETURNING id
            """, (row["id"], row["revision"], due.isoformat(), moment.isoformat(), row["label"],
                  row["prompt"], row["question"], follow_at, "no reply" if row["question"] else "reminder sent")).fetchone()
            if occurrence:
                occurrence_id = occurrence["id"]
                body = "\n\n".join(filter(None, (row["prompt"], row["question"])))
                message(db, row["phone"], None, "raju", body, occurrence_id=occurrence_id,
                        prompt_target=bool(row["question"]))
                queue_alert(db, row["phone"], moment, occurrence_id, "reminder")
                event(db, row["id"], row["revision"], "reminder_sent", moment, occurrence_id)

    followups = db.execute("""
        SELECT o.*, c.phone FROM care_occurrences o JOIN routines r ON o.routine_id=r.id
        JOIN conditions c ON r.condition_id=c.id JOIN members m ON c.phone=m.phone
        WHERE o.followed_up=0 AND o.follow_up_at BETWEEN ? AND ? AND o.status IN ('no reply','not yet')
          AND o.revision=r.revision AND r.state='active' AND m.state='active'
    """, ((moment - timedelta(hours=2)).isoformat(), moment.isoformat()))
    for row in followups:
        db.execute("UPDATE care_occurrences SET followed_up=1 WHERE id=?", (row["id"],))
        message(db, row["phone"], None, "raju", row["question"], occurrence_id=row["id"], prompt_target=True)
        queue_alert(db, row["phone"], moment, row["id"], "follow-up")
        event(db, row["routine_id"], row["revision"], "follow_up_sent", moment, row["id"])


def occurrence(db, phone, occurrence_id):
    return db.execute("""
        SELECT o.*, c.phone, r.state, r.revision current_revision,
               m.state membership_state, m.language
        FROM care_occurrences o JOIN routines r ON o.routine_id=r.id
        JOIN conditions c ON r.condition_id=c.id JOIN members m ON c.phone=m.phone
        WHERE o.id=? AND c.phone=?
    """, (occurrence_id, phone)).fetchone()


def active_occurrence(row):
    return bool(row and row["state"] == "active" and row["membership_state"] == "active"
                and row["revision"] == row["current_revision"])


def pending_occurrences(db, phone, day, limit=2):
    return [
        dict(row) for row in db.execute("""
            SELECT o.id AS occurrence_id,o.label,o.due FROM care_occurrences o JOIN routines r ON r.id=o.routine_id
            JOIN conditions c ON c.id=r.condition_id
            WHERE c.phone=? AND o.due>=? AND o.due<? AND o.status IN ('no reply','not yet','unclear','failed')
              AND r.state='active' AND o.revision=r.revision
            ORDER BY o.due DESC, o.id DESC LIMIT ?
        """, (phone, f"{day}T", f"{day}U", limit))
    ]


def summary(db, owner, day):
    return [dict(row) for row in db.execute("""
        SELECT m.name,o.label,o.status,o.due FROM care_occurrences o JOIN routines r ON r.id=o.routine_id
        JOIN conditions c ON c.id=r.condition_id JOIN members m ON c.phone=m.phone
        WHERE m.owner=? AND m.state='active' AND r.state='active' AND r.share_summary=1 AND r.sharing=1
          AND o.due>=? AND o.due<? AND o.revision=r.revision
        ORDER BY o.due,m.name
    """, (owner, f"{day}T", f"{day}U"))]


def local_status(body):
    answer = body.strip().casefold().rstrip(".!।")
    if answer in {"done", "completed", "कर लिया", "ले लिया", "हाँ", "हां", "yes"}:
        return "done"
    if answer in {"not yet", "अभी नहीं", "बाद में"}:
        return "not yet"
    if answer in {"skip", "skipped", "declined", "नहीं किया", "नहीं लिया"}:
        return "declined"
    return None


def recorded_text(status, question, language):
    if language == "hi":
        return {
            "done": "ठीक है, दर्ज कर लिया।",
            "not yet": "ठीक है, अभी नहीं दर्ज किया।",
            "declined": "ठीक है, दर्ज किया कि आपने यह नहीं किया।",
            "unclear": f"पक्का करने के लिए फिर पूछ रहा हूँ: {question}",
            "failed": "जवाब समझने में दिक्कत हुई। कृपया फिर से भेजें।",
        }[status]
    return {
        "done": "Thanks. I recorded that you did it.",
        "not yet": "Okay. I recorded that you haven’t done it yet.",
        "declined": "Okay. I recorded that you skipped it.",
        "unclear": f"Just to confirm: {question}",
        "failed": "I couldn’t process your reply. Please try again.",
    }[status]


def record(db, row, status, moment, message):
    db.execute("UPDATE care_occurrences SET status=?,clarified=? WHERE id=?",
               (status, row["clarified"] or status == "unclear", row["id"]))
    event(db, row["routine_id"], row["revision"], f"reply_{status.replace(' ', '_')}", moment, row["id"])
    if status != "unclear" or not row["clarified"]:
        message(db, row["phone"], None, "raju", recorded_text(status, row["question"], row["language"]),
                occurrence_id=row["id"], prompt_target=status == "unclear")
    if status in ("not yet", "unclear"):
        suggest_review(db, row, moment)


def suggest_review(db, row, moment):
    routine_id, revision = row["routine_id"], row["revision"]
    eligible = db.execute("""
        SELECT 1 FROM routines WHERE id=? AND share_summary=1 AND sharing=1
        AND NOT EXISTS(SELECT 1 FROM care_events WHERE routine_id=? AND revision=?
                       AND event='timing_review_suggested')
    """, (routine_id, routine_id, revision)).fetchone()
    if not eligible:
        return
    recent = db.execute("""
        SELECT status FROM care_occurrences WHERE routine_id=? AND revision=? AND due>=?
        AND status IN ('done','declined','unclear','not yet') ORDER BY due DESC LIMIT 2
    """, (routine_id, revision, (moment - timedelta(days=7)).isoformat())).fetchall()
    if len(recent) == 2 and all(item["status"] in ("not yet", "unclear") for item in recent):
        event(db, routine_id, revision, "timing_review_suggested", moment)
