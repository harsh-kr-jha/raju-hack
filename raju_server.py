"""Raju API and SQLite worker. Run one Uvicorn worker for the pilot."""
import base64
import binascii
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator

import raju_care as care
import raju_family as family
import raju_conversation as conversation
import raju_companion as companion
import raju_memory as memory
import raju_goal_agent as goal_agent
import raju_goals as goals
import raju_sarvam as sarvam
from raju_languages import BULBUL_LANGUAGES, LANGUAGES, conversation_language

LOCAL = os.environ.get("RAJU_LOCAL") == "1"
LIVE_SARVAM = not LOCAL or os.environ.get("RAJU_LIVE_SARVAM") == "1"
TZ = ZoneInfo("Asia/Kolkata")
DB = os.environ.get("RAJU_DB", "raju-dev.sqlite3" if LOCAL else "raju.sqlite3")
SCHEMA = """
CREATE TABLE IF NOT EXISTS homes(
    owner TEXT PRIMARY KEY, name TEXT NOT NULL, digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS members(
    phone TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES homes(owner),
    name TEXT NOT NULL, relationship TEXT NOT NULL, language TEXT NOT NULL,
    lunch TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'invited',
    paused INTEGER NOT NULL DEFAULT 0, reminders INTEGER NOT NULL DEFAULT 0,
    sharing INTEGER NOT NULL DEFAULT 0, share_chat INTEGER
);
CREATE TABLE IF NOT EXISTS meals(
    phone TEXT NOT NULL, day TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'no reply',
    foods TEXT NOT NULL DEFAULT '[]', latest INTEGER, clarified INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(phone, day)
);
CREATE TABLE IF NOT EXISTS messages(
    id INTEGER PRIMARY KEY, phone TEXT NOT NULL, day TEXT, sender TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'text', body TEXT NOT NULL, media BLOB,
    client_id TEXT, processing TEXT NOT NULL DEFAULT 'done', attempts INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL, UNIQUE(phone, client_id)
);
CREATE INDEX IF NOT EXISTS chat ON messages(phone,id);
CREATE TABLE IF NOT EXISTS shared_attachments(
    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    content BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS message_translations(
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    language TEXT NOT NULL, body TEXT, attempts INTEGER NOT NULL DEFAULT 0,
    retry_at REAL NOT NULL DEFAULT 0, PRIMARY KEY(message_id,language)
);
CREATE TABLE IF NOT EXISTS devices(token TEXT PRIMARY KEY, phone TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS alerts(
    phone TEXT NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(phone,day,kind)
);
"""


@contextmanager
def database():
    connection = sqlite3.connect(DB, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def now():
    return datetime.now(TZ)


def normalized(phone):
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone):
        raise HTTPException(422, "Enter a valid number including country code.")
    return phone


def identity(authorization: str = Header(default="")):
    prefix, _, token = authorization.partition(" ")
    if prefix == "Bearer" and token:
        if LOCAL and token in {"+15550100101", "+15550100102", "+15550100103", "+15550100104"}:
            return token
        if not LOCAL:
            from firebase_admin import auth
            try:
                claims = auth.verify_id_token(token)
                phone = claims.get("phone_number")
                if phone and claims.get("firebase", {}).get("sign_in_provider") == "phone":
                    return normalized(phone)
            except (ValueError, auth.InvalidIdTokenError):
                pass
    raise HTTPException(401, "Please sign in again.")


def clock(value):
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise HTTPException(422, "Choose a valid time.")
    return value


def member(db, phone, active=True):
    row = db.execute("SELECT * FROM members WHERE phone=?", (phone,)).fetchone()
    if not row or (active and row["state"] != "active"):
        raise HTTPException(404, "No active invitation or Home.")
    return row


def home(db, owner):
    row = db.execute("SELECT * FROM homes WHERE owner=?", (owner,)).fetchone()
    if not row:
        raise HTTPException(404, "Create your Home first.")
    return row


def summary(db, owner, day):
    return [
        dict(name=row["name"], status=row["status"], foods=json.loads(row["foods"]))
        for row in db.execute("""
            SELECT m.name, COALESCE(l.status,'no reply') status, COALESCE(l.foods,'[]') foods
            FROM members m LEFT JOIN meals l ON l.phone=m.phone AND l.day=?
            WHERE m.owner=? AND m.state='active' AND m.sharing=1
              AND NOT EXISTS (SELECT 1 FROM goals g
                              WHERE g.phone=m.phone AND g.kind='meal' AND g.state='active')
            ORDER BY m.name
        """, (day, owner))
    ]


def message(db, phone, day, sender, body, kind="text", media=None, client_id=None, processing="done",
            *, occurrence_id=None, goal_occurrence_id=None, prompt_target=False):
    language = db.execute("SELECT language FROM members WHERE phone=?", (phone,)).fetchone()[0]
    if sender == "raju":
        language = conversation_language(language)
    return db.execute("""
        INSERT INTO messages(phone,day,sender,kind,body,media,client_id,processing,created,occurrence_id,
                             goal_occurrence_id,prompt_target,body_language)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (phone, day, sender, kind, body, media, client_id, processing, now().isoformat(), occurrence_id,
          goal_occurrence_id, prompt_target, language)).lastrowid


def prompt(language):
    if language == "hi":
        return "आज दोपहर में क्या खाया? लिखें, बोलें या फोटो भेजें।"
    return "What did you have for lunch? Type, record a voice note, or send a photo."


def schedule(moment):
    day = moment.date().isoformat()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        for row in db.execute("SELECT * FROM members WHERE state='active' AND reminders=1 AND paused=0"):
            if goals.has_active_meal(db, row["phone"]):
                continue
            due = datetime.fromisoformat(f"{day}T{row['lunch']}").replace(tzinfo=TZ)
            if not due <= moment < due + timedelta(hours=2):
                continue
            if db.execute("INSERT OR IGNORE INTO meals(phone,day) VALUES(?,?)", (row["phone"], day)).rowcount:
                message(db, row["phone"], day, "raju", prompt(row["language"]), prompt_target=True)
                db.execute("INSERT OR IGNORE INTO alerts(phone,day,kind) VALUES(?,?,'lunch')", (row["phone"], day))
        care.schedule(db, moment, message)
        goals.schedule(db, moment, message)
        family.schedule(db, moment)
        for row in db.execute("SELECT * FROM homes WHERE digest<=?", (moment.strftime("%H:%M"),)):
            if (summary(db, row["owner"], day) or care.summary(db, row["owner"], day)
                    or goals.digest_allowed(db, row["owner"], moment)):
                db.execute("INSERT OR IGNORE INTO alerts(phone,day,kind) VALUES(?,?,'digest')", (row["owner"], day))


def sarvam_enabled():
    return LIVE_SARVAM and bool(os.environ.get("SARVAM_API_KEY", "").strip())


def draft_routine(title, note, language, history):
    if sarvam_enabled():
        try:
            return sarvam.draft_routine(title, note, language, history)
        except sarvam.SarvamError as error:
            print("Sarvam routine draft unavailable:", error, flush=True)
    return care.add_default_draft(title)


def reply_body(reply):
    if reply["kind"] == "photo":
        return ""
    if reply["kind"] == "voice":
        return transcribe_reply(reply) if sarvam_enabled() else ""
    return reply["body"]


def transcribe_reply(item):
    language = item["body_language"] or item["language"]
    return sarvam.transcribe(item["media"], language=language if language not in ("hi", "en") else "unknown")


def model_body(body, language):
    if (not sarvam_enabled() or language in ("en", "hi") or not body
            or body.casefold() in {"done", "not yet", "skipped", "skipped lunch"}):
        return body
    return sarvam.translate(body[:2000], language, "en")


def determine(reply, occurrence=None, *, body=None):
    if body is None:
        body = reply_body(reply)
    body = model_body(body, reply["body_language"] or reply["language"])
    if not body:
        return "unclear", []
    if occurrence:
        status = care.local_status(body)
        if status or not sarvam_enabled():
            return status or "unclear", []
        outcome = sarvam.interpret_checkin(occurrence["prompt"], occurrence["question"], body)
        return {"completed": "done", "not_yet": "not yet", "declined": "declined",
                "unclear": "unclear"}[outcome], []
    if body.casefold() in {"not yet", "अभी नहीं"}:
        return "not yet", []
    if body.casefold() in {"skipped lunch", "खाना नहीं खाया"}:
        return "skipped", []
    if LOCAL and not LIVE_SARVAM and body.casefold() in {"i ate dal and rice", "मैंने दाल चावल खाया"}:
        return "ate", ["dal", "rice"]
    if not sarvam_enabled():
        return "unclear", []
    return sarvam.classify_lunch(body)


def reply_text(status, foods, language):
    if language == "hi":
        return {
            "ate": "ठीक है, आपका दोपहर का खाना दर्ज किया।",
            "not yet": "ठीक है। खाने के बाद बता दीजिए।",
            "skipped": "ठीक है, दर्ज किया कि आपने दोपहर का खाना नहीं खाया।",
            "unclear": "क्या आपने खाया? खाने का नाम लिखें या बोलें।",
            "failed": "अभी जवाब समझ नहीं पाया। कृपया फिर से भेजें।",
        }[status]
    return {
        "ate": "I recorded " + (", ".join(foods) or "your lunch") + ".",
        "not yet": "Okay. Let me know after you eat.",
        "skipped": "I recorded that you skipped lunch.",
        "unclear": "Did you eat lunch? Tell me what you ate by text or voice.",
        "failed": "I couldn't process that reply. Please try sending it again.",
    }[status]


def process_reply():
    with database() as db:
        reply = db.execute("""
            SELECT r.*, m.language FROM messages r JOIN members m ON m.phone=r.phone
            WHERE r.processing='pending' AND m.state='active' ORDER BY r.id LIMIT 1
        """).fetchone()
        target = (care.occurrence(db, reply["phone"], reply["occurrence_id"])
                  if reply and reply["occurrence_id"] is not None else None)
    if not reply:
        return
    body = None
    voice_unreadable = False
    try:
        if reply["occurrence_id"] is not None and (not care.active_occurrence(target) or target["latest"] != reply["id"]):
            status, foods = "unclear", []
        else:
            body = reply_body(reply)
            voice_unreadable = reply["kind"] == "voice" and not body
            status, foods = ("failed", []) if voice_unreadable else determine(reply, target, body=body)
    except sarvam.SarvamError as error:
        print("Sarvam reply unavailable:", error, flush=True)
        status, foods = "failed", []
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        if reply["occurrence_id"] is not None:
            target = care.occurrence(db, reply["phone"], reply["occurrence_id"])
            current = care.active_occurrence(target) and target["latest"] == reply["id"]
        else:
            active = db.execute("SELECT 1 FROM members WHERE phone=? AND state='active'", (reply["phone"],)).fetchone()
            meal = db.execute("SELECT * FROM meals WHERE phone=? AND day=?", (reply["phone"], reply["day"])).fetchone()
            current = active and meal and meal["latest"] == reply["id"]
        if current and status == "failed" and not voice_unreadable and reply["attempts"] < 2:
            db.execute("UPDATE messages SET attempts=attempts+1 WHERE id=?", (reply["id"],))
            return
        db.execute("UPDATE messages SET processing=?,media=NULL WHERE id=?",
                   ("failed" if current and status == "failed" else "done", reply["id"]))
        if not current:
            return
        if reply["kind"] == "voice" and body:
            db.execute("UPDATE messages SET body=? WHERE id=?", (body[:2000], reply["id"]))
            family.capture_help(db, reply["phone"], reply["id"], body, now())
        if target is not None:
            care.record(db, target, status, now(), message)
            return
        db.execute("UPDATE meals SET status=?,foods=?,clarified=? WHERE phone=? AND day=?",
                   (status, json.dumps(foods, ensure_ascii=False), meal["clarified"] or status == "unclear",
                    reply["phone"], reply["day"]))
        if status != "unclear" or not meal["clarified"]:
            message(db, reply["phone"], reply["day"], "raju", reply_text(status, foods, reply["language"]))


def process_alert():
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        day = now().date().isoformat()
        db.execute("UPDATE alerts SET state='expired' WHERE state='pending' AND day<?", (day,))
        alert = db.execute("SELECT * FROM alerts WHERE state='pending' ORDER BY attempts LIMIT 1").fetchone()
        if not alert:
            return
        phone, kind = alert["phone"], alert["kind"]
        if kind == "lunch":
            allowed = db.execute("""
                SELECT 1 FROM members WHERE phone=? AND state='active' AND reminders=1 AND paused=0
            """, (phone,)).fetchone()
        elif kind.startswith("care:"):
            occurrence_id = int(kind.split(":")[1])
            allowed = care.active_occurrence(care.occurrence(db, phone, occurrence_id))
        elif kind == "family_digest":
            allowed = db.execute("""
                SELECT 1 FROM members m JOIN family_sharing s ON s.phone=m.phone
                JOIN family_reports r ON r.phone=m.phone AND r.version=s.version
                WHERE m.owner=? AND m.state='active' AND s.detailed=1 LIMIT 1
            """, (phone,)).fetchone()
        elif kind.startswith("goal:"):
            allowed = goals.alert_allowed(db, phone, kind, now())
        else:
            allowed = (summary(db, phone, day) or care.summary(db, phone, day)
                       or goals.digest_allowed(db, phone, now()))
        tokens = db.execute("SELECT token FROM devices WHERE phone=?", (phone,)).fetchall()
    state = "done"
    expired_tokens = []
    if allowed and tokens and not LOCAL:
        from firebase_admin import messaging
        # The stable tag replaces a displayed notification on retry.
        for device in tokens:
            try:
                messaging.send(messaging.Message(
                    token=device["token"],
                    notification=messaging.Notification(title="Raju", body="Open Raju to see your update."),
                    android=messaging.AndroidConfig(notification=messaging.AndroidNotification(
                        tag=f"{kind}-{day}")),
                ))
            except messaging.UnregisteredError:
                expired_tokens.append((device["token"], phone))
            except Exception:
                state = "pending" if alert["attempts"] < 2 else "failed"
    with database() as db:
        db.executemany("DELETE FROM devices WHERE token=? AND phone=?", expired_tokens)
        db.execute("UPDATE alerts SET state=?,attempts=attempts+1 WHERE phone=? AND day=? AND kind=?",
                   (state, phone, day, kind))


def worker(stop):
    next_schedule = None
    while not stop.is_set():
        try:
            moment = now()
            minute = moment.replace(second=0, microsecond=0)
            if minute != next_schedule:
                schedule(moment)
                next_schedule = minute
            process_alert()
        except Exception as error:
            print("Raju worker:", type(error).__name__, flush=True)
        stop.wait(3)


def send_urgent(tokens, incident):
    if LOCAL:
        return False
    from firebase_admin import messaging
    accepted = False
    for token in tokens:
        try:
            messaging.send(messaging.Message(
                token=token, data={"incident_id": incident},
                notification=messaging.Notification(title="Raju • Urgent update", body="Open Raju to respond."),
                android=messaging.AndroidConfig(priority="high", ttl=timedelta(minutes=2),
                    notification=messaging.AndroidNotification(tag=f"incident-{incident}")),
            ))
            accepted = True
        except Exception as error:
            print("Urgent notification:", type(error).__name__, flush=True)
    return accepted


def urgent_worker(stop):
    while not stop.is_set():
        try:
            family.dispatch(database, now(), send_urgent)
        except Exception as error:
            print("Urgent delivery:", type(error).__name__, flush=True)
        stop.wait(1)


def family_worker(stop):
    while not stop.is_set():
        try:
            family.process_report(database, now(), sarvam_enabled())
        except Exception as error:
            print("Family report:", type(error).__name__, flush=True)
        stop.wait(2)


def safety_worker(stop):
    while not stop.is_set():
        try:
            family.process_safety(database, now(), sarvam_enabled(),
                                  automatic=os.environ.get("RAJU_AUTO_URGENT") == "1" and not LOCAL)
        except Exception as error:
            print("Safety screening:", type(error).__name__, flush=True)
        stop.wait(1)


def model_worker(stop):
    def plan(context):
        return goal_agent.plan(context, live=sarvam_enabled())

    def interpret(body, contexts, language):
        return goal_agent.understand(body, contexts, language, live=sarvam_enabled())

    def update(context):
        return goal_agent.propose_family_update(context, live=sarvam_enabled())

    def compose(body, context, language):
        return conversation.reply(body, context, conversation_language(language), live=sarvam_enabled())

    def run_companion(job, moment):
        return companion.process(database, job, moment, now, message, None,
                                 read_voice=transcribe_reply, normalize=model_body)

    while not stop.is_set():
        try:
            process_reply()
            goals.process_job(database, now, message, plan, interpret,
                              read_voice=transcribe_reply if sarvam_enabled() else None, normalize=model_body,
                              update=update, compose=compose,
                              companion=run_companion if sarvam_enabled() else None)
        except Exception as error:
            print("Raju model worker:", type(error).__name__, flush=True)
        stop.wait(3)


def translate_next_message():
    if not sarvam_enabled():
        return False
    with database() as db:
        item = db.execute("""
            SELECT r.id,r.phone,r.body,r.body_language,m.language,coalesce(t.attempts,0) AS attempts
            FROM messages r JOIN members m ON m.phone=r.phone
            LEFT JOIN message_translations t ON t.message_id=r.id AND t.language=m.language
            WHERE m.state='active' AND r.sender='raju' AND r.kind='text' AND r.body!=''
              AND r.body_language!=m.language AND t.body IS NULL
              AND coalesce(t.retry_at,0)<=? ORDER BY r.id DESC LIMIT 1
        """, (now().timestamp(),)).fetchone()
    if not item:
        return False
    try:
        body = sarvam.translate(item["body"], item["body_language"], item["language"])
    except sarvam.SarvamError as error:
        print("Sarvam message translation unavailable:", error, flush=True)
        body = None
    attempts = min(item["attempts"] + 1, 3)
    retry_delay = (30, 60, 900)[attempts - 1]
    with database() as db:
        db.execute("""
            INSERT INTO message_translations(message_id,language,body,attempts,retry_at)
            SELECT id,?,?,?,? FROM messages WHERE id=? AND phone=? AND body=? AND body_language=?
            ON CONFLICT(message_id,language) DO UPDATE SET body=excluded.body,
                attempts=excluded.attempts,retry_at=excluded.retry_at
        """, (item["language"], body, attempts, now().timestamp() + retry_delay,
              item["id"], item["phone"], item["body"], item["body_language"]))
    return True


def translation_worker(stop):
    while not stop.is_set():
        try:
            translate_next_message()
        except sqlite3.Error as error:
            print("Raju translation worker:", type(error).__name__, flush=True)
        stop.wait(2)


@asynccontextmanager
async def lifespan(_app):
    if not LOCAL:
        import firebase_admin
        firebase_admin.initialize_app(options={"httpTimeout": 10})
    if LIVE_SARVAM:
        env_file = Path(__file__).with_name(".env")
        if env_file.is_file() and "SARVAM_API_KEY" not in os.environ:
            for line in env_file.read_text().splitlines():
                name, separator, value = line.partition("=")
                if separator and name.strip() == "SARVAM_API_KEY":
                    os.environ["SARVAM_API_KEY"] = value.strip().strip("\"'")
                    break
        if LOCAL and not os.environ.get("SARVAM_API_KEY", "").strip():
            raise RuntimeError("Add SARVAM_API_KEY to .env to run the live Sarvam demo.")
    os.umask(0o077)
    with database() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        care.initialize(db)
        goals.initialize(db)
        db.executescript(memory.SCHEMA + companion.SCHEMA + family.SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        if "share_chat" not in {row["name"] for row in db.execute("PRAGMA table_info(members)")}:
            db.execute("ALTER TABLE members ADD COLUMN share_chat INTEGER")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(messages)")}
        if "goal_occurrence_id" not in columns:
            db.execute("ALTER TABLE messages ADD COLUMN goal_occurrence_id INTEGER")
        if "body_language" not in columns:
            db.execute("ALTER TABLE messages ADD COLUMN body_language TEXT")
            db.execute("""UPDATE messages SET body_language=COALESCE(
                (SELECT language FROM members WHERE members.phone=messages.phone), 'en')""")
        if "language" not in {row["name"] for row in db.execute("PRAGMA table_info(message_audio)")}:
            db.execute("ALTER TABLE message_audio ADD COLUMN language TEXT")
    stop = threading.Event()
    threads = [threading.Thread(target=target, args=(stop,), daemon=True) for target in
               (worker, model_worker, translation_worker, family_worker, safety_worker, urgent_worker)]
    for thread in threads:
        thread.start()
    try:
        yield
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=2)


app = FastAPI(title="Raju", lifespan=lifespan)
family.attach(app, database, identity, now, sarvam_enabled)
care.attach_routes(app, database, identity, clock, now, draft_routine)
goals.attach_routes(
    app, database, identity, now,
    lambda note, context: goal_agent.suggest_goals(note, context, live=sarvam_enabled()),
)
AUDIO_LOCKS = tuple(threading.Lock() for _ in range(4))


class HomeInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    digest: str = "20:00"


class ScheduleInput(BaseModel):
    lunch: str = "13:00"
    paused: bool = False


class LanguageInput(BaseModel):
    language: str = "hi"

    @field_validator("language")
    @classmethod
    def supported_language(cls, value):
        if value not in LANGUAGES:
            raise ValueError("Choose a supported chat language.")
        return value


class InviteInput(ScheduleInput, LanguageInput):
    phone: str
    name: str = Field(min_length=1, max_length=80)
    relationship: str = Field(default="", max_length=40)


class ConsentInput(BaseModel):
    accept: bool = True
    reminders: bool
    sharing: bool
    share_chat: bool | None = None
    owner: str | None = None


class ChatInput(BaseModel):
    client_id: str = Field(min_length=8, max_length=100)
    day: str | None = None
    occurrence_id: int | None = Field(default=None, ge=1)
    goal_occurrence_id: int | None = Field(default=None, ge=1)
    general: bool = False
    body: str = Field(default="", max_length=2000)
    kind: Literal["text", "voice", "photo"] = "text"
    media: str | None = Field(default=None, max_length=4_000_000)


class DeviceInput(BaseModel):
    token: str = Field(min_length=10, max_length=512)


@app.put("/me/language")
def change_language(data: LanguageInput, phone=Depends(identity)):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("""SELECT 1 FROM messages WHERE phone=? AND sender='you'
                         AND processing IN ('pending','agent_pending') LIMIT 1""", (phone,)).fetchone():
            raise HTTPException(409, "Wait for Raju to finish processing your reply.")
        if not db.execute("UPDATE members SET language=? WHERE phone=? AND state='active'",
                          (data.language, phone)).rowcount:
            raise HTTPException(404, "No active invitation or Home.")
    return {"language": data.language}


@app.get("/me")
def me(entry: Literal["build_home", "enter_home"] | None = None, phone=Depends(identity)):
    with database() as db:
        if entry == "build_home":
            owned = db.execute("SELECT * FROM homes WHERE owner=?", (phone,)).fetchone()
            return {"phone": phone, "entry": entry, "state": "ready" if owned else "create_home",
                    "home": dict(owned) if owned else None}
        if entry == "enter_home":
            invited = parent_membership(db, phone)
            if not invited:
                state = "waiting_for_invite"
            elif invited["state"] != "active" or invited["share_chat"] is None:
                state = "confirm_membership"
            else:
                state = "ready"
            return {"phone": phone, "entry": entry, "state": state,
                    "member": dict(invited) if invited else None}
        found_home = db.execute("SELECT * FROM homes WHERE owner=?", (phone,)).fetchone()
        found_member = parent_membership(db, phone)
        return {"phone": phone, "home": dict(found_home) if found_home else None,
                "member": dict(found_member) if found_member else None}


def parent_membership(db, phone):
    return db.execute("""
        SELECT m.*, h.name home_name FROM members m JOIN homes h ON h.owner=m.owner WHERE m.phone=?
    """, (phone,)).fetchone()


@app.put("/home")
def save_home(data: HomeInput, phone=Depends(identity)):
    with database() as db:
        db.execute("""
            INSERT INTO homes VALUES(?,?,?) ON CONFLICT(owner)
            DO UPDATE SET name=excluded.name,digest=excluded.digest
        """, (phone, data.name.strip(), clock(data.digest)))
    return {"ok": True}


@app.get("/home")
def view_home(phone=Depends(identity)):
    moment = now()
    day = moment.date().isoformat()
    with database() as db:
        record = home(db, phone)
        digest_is_due = moment.strftime("%H:%M") >= record["digest"]
        care_today = care.summary(db, phone, day)
        return {"home": dict(record), "day": day,
                "members": [dict(row) for row in db.execute("""
                    SELECT phone,name,relationship,language,lunch,state,paused,share_chat FROM members
                    WHERE owner=? ORDER BY name
                """, (phone,))],
                "today": summary(db, phone, day),
                "digest": summary(db, phone, day) if digest_is_due else [],
                "care_today": care_today, "care_digest": care_today if digest_is_due else [],
                "goals_today": goals.dashboard(db, phone, moment), "incidents": family.incidents(db, phone)}


@app.post("/home/invites")
def invite(data: InviteInput, phone=Depends(identity)):
    target = normalized(data.phone)
    if target == phone:
        raise HTTPException(422, "Use your parent's number.")
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        home(db, phone)
        if db.execute("SELECT 1 FROM members WHERE phone=?", (target,)).fetchone():
            raise HTTPException(409, "This number already has a Home or invitation.")
        db.execute("INSERT INTO members(phone,owner,name,relationship,language,lunch) VALUES(?,?,?,?,?,?)",
                   (target, phone, data.name.strip(), data.relationship.strip(), data.language, clock(data.lunch)))
    return {"ok": True}


@app.put("/home/members/{target}")
def edit_member(target: str, data: ScheduleInput, phone=Depends(identity)):
    with database() as db:
        if not db.execute("UPDATE members SET lunch=?,paused=? WHERE phone=? AND owner=?",
                          (clock(data.lunch), data.paused, target, phone)).rowcount:
            raise HTTPException(404, "Member unavailable.")
    return {"ok": True}


@app.delete("/home/invites/{target}")
def cancel_invite(target: str, phone=Depends(identity)):
    with database() as db:
        if not db.execute("DELETE FROM members WHERE phone=? AND owner=? AND state='invited'",
                          (target, phone)).rowcount:
            raise HTTPException(404, "Invitation unavailable.")
    return {"ok": True}


@app.put("/membership")
def consent(data: ConsentInput, phone=Depends(identity)):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = member(db, phone, active=False)
        if data.owner is not None and data.owner != row["owner"]:
            raise HTTPException(409, "Your invitation changed. Check it again before joining.")
        if data.share_chat is not None and row["share_chat"] is not None:
            # An initial answer may be retried after the request already committed.
            return {"ok": True}
        if not data.accept:
            db.execute("DELETE FROM members WHERE phone=?", (phone,))
            db.execute("DELETE FROM meals WHERE phone=?", (phone,))
            db.execute("DELETE FROM messages WHERE phone=?", (phone,))
            db.execute("DELETE FROM alerts WHERE phone=? AND (kind='lunch' OR kind LIKE 'care:%' OR kind LIKE 'goal:%')",
                       (phone,))
        else:
            db.execute("UPDATE members SET state='active',reminders=?,sharing=? WHERE phone=?",
                       (data.reminders, data.sharing, phone))
            if data.share_chat is not None:
                db.execute("UPDATE members SET share_chat=? WHERE phone=?", (data.share_chat, phone))
                if data.share_chat:
                    moment = now()
                    family.enable_detailed_sharing(db, phone, moment)
            if row["state"] == "invited":
                greeting = ("नमस्ते, मैं राजू हूँ। अपने दिन के बारे में मुझसे कभी भी बात करें।"
                            if row["language"] == "hi" else
                            "Hi, I’m Raju. I’m here whenever you want to talk about your day.")
                message(db, phone, None, "raju", greeting)
    return {"ok": True}


class MemoryInput(BaseModel):
    enabled: bool


@app.get("/me/memory")
def view_memory(phone=Depends(identity)):
    with database() as db:
        member(db, phone)
        return {"enabled": memory.settings(db, phone)[0], "items": memory.entries(db, phone, goals.utc(now()))}


@app.put("/me/memory")
def set_memory(data: MemoryInput, phone=Depends(identity)):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        member(db, phone)
        db.execute("""
            INSERT INTO companion_memory_settings(phone,enabled) VALUES(?,?)
            ON CONFLICT(phone) DO UPDATE SET enabled=excluded.enabled,revision=revision+1
        """, (phone, data.enabled))
    return {"enabled": data.enabled}


@app.delete("/me/memory/{memory_id}")
def forget_memory(memory_id: int, phone=Depends(identity)):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        member(db, phone)
        if not memory.forget(db, phone, memory_id):
            raise HTTPException(404, "This memory is unavailable.")
    return {"ok": True}


@app.put("/device")
def register_device(data: DeviceInput, phone=Depends(identity)):
    with database() as db:
        db.execute("INSERT OR REPLACE INTO devices VALUES(?,?)", (data.token, phone))
    return {"ok": True}


@app.delete("/device")
def unregister_device(data: DeviceInput, phone=Depends(identity)):
    with database() as db:
        db.execute("DELETE FROM devices WHERE token=? AND phone=?", (data.token, phone))
    return {"ok": True}


def reply_targets(db, phone, moment, limit=100):
    day = moment.date().isoformat()
    targets = goals.pending_targets(db, phone, moment) + care.pending_occurrences(db, phone, day, limit=limit)
    lunch = db.execute("SELECT status FROM meals WHERE phone=? AND day=?", (phone, day)).fetchone()
    if lunch and not goals.has_active_meal(db, phone) and lunch["status"] not in ("ate", "skipped", "pending"):
        targets.append({"day": day, "label": "Lunch", "due": None})
    return targets


@app.get("/chat")
def chat(after: int = 0, phone=Depends(identity)):
    with database() as db:
        language = member(db, phone)["language"]
        columns = ("r.id,r.day,r.sender,r.kind,r.body,r.created,r.processing,r.occurrence_id,"
                   "r.goal_occurrence_id,r.prompt_target,r.body_language,t.body AS translation,t.attempts")
        messages_query = f"""SELECT {columns} FROM messages r LEFT JOIN message_translations t
                             ON t.message_id=r.id AND t.language=? WHERE r.phone=?"""
        if after:
            rows = db.execute(f"{messages_query} AND r.id>? ORDER BY r.id LIMIT 100", (language, phone, after))
        else:
            rows = db.execute(f"SELECT * FROM ({messages_query} ORDER BY r.id DESC LIMIT 100) ORDER BY id",
                              (language, phone))
        messages = []
        for row in rows:
            item = dict(row, prompt_target=bool(row["prompt_target"]))
            translation = item.pop("translation")
            attempts = item.pop("attempts") or 0
            if item["sender"] == "raju" and item["body_language"] != language:
                if translation:
                    item.update(original_body=item["body"], body=translation, body_language=language)
                else:
                    item["translation_pending"] = sarvam_enabled() and attempts < 3
            messages.append(item)
        return {"messages": messages, "reply_targets": reply_targets(db, phone, now())}


@app.post("/chat")
def send(data: ChatInput, phone=Depends(identity)):
    body = data.body.strip()
    if data.kind == "text" and not body:
        raise HTTPException(422, "Write a message first.")
    day, occurrence_id, goal_occurrence_id = data.day, data.occurrence_id, data.goal_occurrence_id
    if sum(value is not None for value in (day, occurrence_id, goal_occurrence_id)) + data.general > 1:
        raise HTTPException(422, "Reply to one check-in at a time.")
    media = None
    if data.kind != "text":
        try:
            media = base64.b64decode(data.media or "", validate=True)
        except (ValueError, binascii.Error):
            raise HTTPException(422, "Invalid attachment.") from None
        if not media:
            raise HTTPException(422, "Choose an attachment.")
    moment = now()
    today = moment.date().isoformat()
    stopping = data.kind == "text" and body.casefold() in {"stop", "बंद", "बंद करो"}
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = member(db, phone)
        existing = db.execute("SELECT id FROM messages WHERE phone=? AND client_id=?", (phone, data.client_id)).fetchone()
        if existing:
            return {"id": existing["id"]}
        if stopping:
            db.execute("UPDATE members SET reminders=0 WHERE phone=?", (phone,))
            care.stop_routines(db, phone, moment)
            goals.stop(db, phone, moment)
            mid = message(db, phone, None, "you", body, client_id=data.client_id)
            message(db, phone, None, "raju", "रिमाइंडर बंद हैं।" if row["language"] == "hi" else "Reminders are off.")
            return {"id": mid}

        ambiguous = False
        if not data.general and day is None and occurrence_id is None and goal_occurrence_id is None:
            available = reply_targets(db, phone, moment, limit=2)
            ambiguous = len(available) > 1
            if len(available) == 1:
                day = available[0].get("day")
                occurrence_id = available[0].get("occurrence_id")
                goal_occurrence_id = available[0].get("goal_occurrence_id")
        if occurrence_id is not None:
            target = care.occurrence(db, phone, occurrence_id)
            if not care.active_occurrence(target) or not target["question"]:
                raise HTTPException(422, "This care check-in is unavailable.")
        if goal_occurrence_id is not None and not goals.valid_target(db, phone, goal_occurrence_id):
            raise HTTPException(422, "This goal check-in is unavailable.")
        meal_day = day or today
        meal = db.execute("SELECT 1 FROM meals WHERE phone=? AND day=?", (phone, meal_day)).fetchone()
        if day and not meal:
            raise HTTPException(422, "This check-in is unavailable.")

        needs_routing = not ambiguous and day is None and occurrence_id is None
        legacy_target = occurrence_id is not None or day is not None
        mid = message(db, phone, meal_day if day else None, "you", body, data.kind,
                      media if legacy_target or needs_routing else None, data.client_id,
                      "pending" if legacy_target else "done",
                      occurrence_id=occurrence_id, goal_occurrence_id=goal_occurrence_id)
        if media and row["share_chat"]:
            db.execute("INSERT INTO shared_attachments VALUES(?,?)", (mid, media))
        if data.kind == "text":
            family.capture_help(db, phone, mid, body, moment)
        if needs_routing and goals.enqueue_inbound(db, phone, mid, goal_occurrence_id, moment, converse=data.general):
            return {"id": mid}
        if goal_occurrence_id is not None:
            raise HTTPException(422, "This goal check-in is unavailable.")
        if occurrence_id is not None:
            db.execute("UPDATE care_occurrences SET latest=?,status='pending' WHERE id=?", (mid, occurrence_id))
        elif not data.general and not ambiguous and meal and (day or not goals.has_active_meal(db, phone)):
            db.execute("UPDATE messages SET day=?,processing='pending' WHERE id=?", (meal_day, mid))
            db.execute("UPDATE meals SET latest=?,status='pending',foods='[]' WHERE phone=? AND day=?",
                       (mid, phone, meal_day))
        else:
            db.execute("UPDATE messages SET media=NULL WHERE id=?", (mid,))
            if ambiguous:
                reply = "किस सवाल का जवाब है?" if row["language"] == "hi" else "Which check-in is this for?"
            else:
                reply = "आपका संदेश मिल गया।" if row["language"] == "hi" else "I received your message."
            message(db, phone, None, "raju", reply)
        return {"id": mid}


def shared_chat_member(db, target, owner):
    if not db.execute("""
        SELECT 1 FROM members WHERE phone=? AND owner=? AND state='active' AND share_chat=1
    """, (target, owner)).fetchone():
        raise HTTPException(404, "Shared chat is unavailable.")


@app.get("/home/members/{target}/chat")
def shared_chat(target: str, response: Response, before: int | None = Query(default=None, ge=1),
                owner=Depends(identity)):
    response.headers["Cache-Control"] = "no-store"
    with database() as db:
        db.execute("BEGIN")
        shared_chat_member(db, target, owner)
        rows = db.execute("""
            SELECT m.id,m.sender,m.body,m.kind,m.created,a.message_id IS NOT NULL AS has_attachment
            FROM messages m LEFT JOIN shared_attachments a ON a.message_id=m.id
            WHERE m.phone=? AND m.id<COALESCE(?,9223372036854775807)
              AND NOT EXISTS (SELECT 1 FROM family_private p WHERE p.source=m.id)
              AND NOT EXISTS (SELECT 1 FROM companion_forgotten f WHERE f.phone=m.phone AND f.source=m.id)
            ORDER BY m.id DESC LIMIT 51
        """, (target, before)).fetchall()
        return {"messages": [dict(row) for row in rows[:50]], "has_older": len(rows) > 50}


@app.get("/home/members/{target}/chat/{message_id}/attachment")
def shared_attachment(target: str, message_id: int, owner=Depends(identity)):
    with database() as db:
        db.execute("BEGIN")
        shared_chat_member(db, target, owner)
        row = db.execute("""
            SELECT a.content,m.kind FROM shared_attachments a JOIN messages m ON m.id=a.message_id
            WHERE m.id=? AND m.phone=?
              AND NOT EXISTS (SELECT 1 FROM family_private p WHERE p.source=m.id)
              AND NOT EXISTS (SELECT 1 FROM companion_forgotten f WHERE f.phone=m.phone AND f.source=m.id)
        """, (message_id, target)).fetchone()
        if not row:
            raise HTTPException(404, "Attachment unavailable.")
        # The app decodes the bytes as a photo or recording.
        return Response(row["content"], media_type="application/octet-stream",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@app.get("/chat/{message_id}/audio")
def read_aloud(message_id: int, phone=Depends(identity)):
    with AUDIO_LOCKS[message_id % len(AUDIO_LOCKS)]:
        with database() as db:
            language = member(db, phone)["language"]
            item = db.execute("""
                SELECT r.body,r.body_language,r.created,t.body AS translation
                FROM messages r LEFT JOIN message_translations t ON t.message_id=r.id AND t.language=?
                WHERE r.id=? AND r.phone=? AND r.sender='raju' AND r.kind='text'
            """, (language, message_id, phone)).fetchone()
            if not item:
                raise HTTPException(404, "Message unavailable.")
            if language not in BULBUL_LANGUAGES:
                raise HTTPException(503, "Server read-aloud is unavailable in this language.")
            body = item["body"] if item["body_language"] == language else item["translation"]
            if not body:
                raise HTTPException(503, "Message translation unavailable.")
            cached = db.execute("SELECT bytes,content_type FROM message_audio WHERE message_id=? AND language=?",
                                (message_id, language)).fetchone()
        if cached:
            return Response(cached["bytes"], media_type=cached["content_type"], headers={"Cache-Control": "no-store"})
        if not sarvam_enabled():
            raise HTTPException(503, "Raju's server voice is unavailable.")
        try:
            audio, content_type = sarvam.synthesize(body, language)
        except sarvam.SarvamError as error:
            print("Sarvam read-aloud unavailable:", error, flush=True)
            raise HTTPException(503, "Raju's server voice is unavailable.") from None
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            if member(db, phone)["language"] != language:
                raise HTTPException(409, "Chat language changed. Try playback again.")
            exists = db.execute("SELECT 1 FROM messages WHERE id=? AND phone=? AND sender='raju' AND created=?",
                                (message_id, phone, item["created"])).fetchone()
            if not exists:
                raise HTTPException(404, "Message unavailable.")
            db.execute("""INSERT INTO message_audio(message_id,bytes,content_type,created,language) VALUES(?,?,?,?,?)
                       ON CONFLICT(message_id) DO UPDATE SET bytes=excluded.bytes,content_type=excluded.content_type,
                           created=excluded.created,language=excluded.language""",
                       (message_id, audio, content_type, now().isoformat(), language))
            db.execute("DELETE FROM message_audio WHERE created<?", ((now() - timedelta(days=7)).isoformat(),))
        return Response(audio, media_type=content_type, headers={"Cache-Control": "no-store"})
