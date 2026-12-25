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

from fastapi import FastAPI, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field

import raju_care as care
import raju_sarvam as sarvam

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
    sharing INTEGER NOT NULL DEFAULT 0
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
            ORDER BY m.name
        """, (day, owner))
    ]


def message(db, phone, day, sender, body, kind="text", media=None, client_id=None, processing="done",
            *, occurrence_id=None, prompt_target=False):
    return db.execute("""
        INSERT INTO messages(phone,day,sender,kind,body,media,client_id,processing,created,occurrence_id,prompt_target)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)
    """, (phone, day, sender, kind, body, media, client_id, processing, now().isoformat(), occurrence_id,
          prompt_target)).lastrowid


def prompt(language):
    if language == "hi":
        return "आज दोपहर में क्या खाया? लिखें, बोलें या फोटो भेजें।"
    return "What did you have for lunch? Type, record a voice note, or send a photo."


def schedule(moment):
    day = moment.date().isoformat()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        for row in db.execute("SELECT * FROM members WHERE state='active' AND reminders=1 AND paused=0"):
            due = datetime.fromisoformat(f"{day}T{row['lunch']}").replace(tzinfo=TZ)
            if not due <= moment < due + timedelta(hours=2):
                continue
            if db.execute("INSERT OR IGNORE INTO meals(phone,day) VALUES(?,?)", (row["phone"], day)).rowcount:
                message(db, row["phone"], day, "raju", prompt(row["language"]), prompt_target=True)
                db.execute("INSERT OR IGNORE INTO alerts(phone,day,kind) VALUES(?,?,'lunch')", (row["phone"], day))
        care.schedule(db, moment, message)
        for row in db.execute("SELECT * FROM homes WHERE digest<=?", (moment.strftime("%H:%M"),)):
            if summary(db, row["owner"], day) or care.summary(db, row["owner"], day):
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
        return sarvam.transcribe(reply["media"]) if sarvam_enabled() else ""
    return reply["body"]


def determine(reply, occurrence=None):
    body = reply_body(reply)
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
    try:
        if reply["occurrence_id"] is not None and (not care.active_occurrence(target) or target["latest"] != reply["id"]):
            status, foods = "unclear", []
        else:
            status, foods = determine(reply, target)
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
        if current and status == "failed" and reply["attempts"] < 2:
            db.execute("UPDATE messages SET attempts=attempts+1 WHERE id=?", (reply["id"],))
            return
        db.execute("UPDATE messages SET processing=?,media=NULL WHERE id=?",
                   ("failed" if current and status == "failed" else "done", reply["id"]))
        if not current:
            return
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
        else:
            allowed = summary(db, phone, day) or care.summary(db, phone, day)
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
            process_reply()
        except Exception as error:
            print("Raju worker:", type(error).__name__, flush=True)
        stop.wait(3)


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
    stop = threading.Event()
    thread = threading.Thread(target=worker, args=(stop,), daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=2)


app = FastAPI(title="Raju", lifespan=lifespan)
care.attach_routes(app, database, identity, clock, now, draft_routine)
AUDIO_LOCKS = tuple(threading.Lock() for _ in range(4))


class HomeInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    digest: str = "20:00"


class ScheduleInput(BaseModel):
    lunch: str = "13:00"
    paused: bool = False


class InviteInput(ScheduleInput):
    phone: str
    name: str = Field(min_length=1, max_length=80)
    relationship: str = Field(default="", max_length=40)
    language: Literal["hi", "en"] = "hi"


class ConsentInput(BaseModel):
    accept: bool = True
    reminders: bool
    sharing: bool


class ChatInput(BaseModel):
    client_id: str = Field(min_length=8, max_length=100)
    day: str | None = None
    occurrence_id: int | None = Field(default=None, ge=1)
    body: str = Field(default="", max_length=2000)
    kind: Literal["text", "voice", "photo"] = "text"
    media: str | None = Field(default=None, max_length=4_000_000)


class DeviceInput(BaseModel):
    token: str = Field(min_length=10, max_length=512)


@app.get("/me")
def me(phone=Depends(identity)):
    with database() as db:
        found_home = db.execute("SELECT * FROM homes WHERE owner=?", (phone,)).fetchone()
        found_member = db.execute("""
            SELECT m.*, h.name home_name FROM members m JOIN homes h ON h.owner=m.owner WHERE m.phone=?
        """, (phone,)).fetchone()
        return {"phone": phone, "home": dict(found_home) if found_home else None,
                "member": dict(found_member) if found_member else None}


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
                    SELECT phone,name,relationship,language,lunch,state,paused FROM members
                    WHERE owner=? ORDER BY name
                """, (phone,))],
                "today": summary(db, phone, day),
                "digest": summary(db, phone, day) if digest_is_due else [],
                "care_today": care_today, "care_digest": care_today if digest_is_due else []}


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
        if not data.accept:
            db.execute("DELETE FROM members WHERE phone=?", (phone,))
            db.execute("DELETE FROM meals WHERE phone=?", (phone,))
            db.execute("DELETE FROM messages WHERE phone=?", (phone,))
            db.execute("DELETE FROM alerts WHERE phone=? AND (kind='lunch' OR kind LIKE 'care:%')", (phone,))
        else:
            db.execute("UPDATE members SET state='active',reminders=?,sharing=? WHERE phone=?",
                       (data.reminders, data.sharing, phone))
            if row["state"] == "invited":
                message(db, phone, None, "raju", "नमस्ते! मैं राजू हूँ।" if row["language"] == "hi" else "Hi, I'm Raju.")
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


@app.get("/chat")
def chat(after: int = 0, phone=Depends(identity)):
    with database() as db:
        member(db, phone)
        if after:
            rows = db.execute("""
                SELECT id,day,sender,kind,body,created,processing,occurrence_id,prompt_target FROM messages
                WHERE phone=? AND id>? ORDER BY id LIMIT 100
            """, (phone, after))
        else:
            rows = db.execute("""
                SELECT * FROM (
                    SELECT id,day,sender,kind,body,created,processing,occurrence_id,prompt_target FROM messages
                    WHERE phone=? ORDER BY id DESC LIMIT 100
                ) ORDER BY id
            """, (phone,))
        return {"messages": [dict(row, prompt_target=bool(row["prompt_target"])) for row in rows]}


@app.post("/chat")
def send(data: ChatInput, phone=Depends(identity)):
    body = data.body.strip()
    if data.kind == "text" and not body:
        raise HTTPException(422, "Write a message first.")
    if data.day is not None and data.occurrence_id is not None:
        raise HTTPException(422, "Reply to one check-in at a time.")
    media = None
    if data.kind != "text":
        try:
            media = base64.b64decode(data.media or "", validate=True)
        except (ValueError, binascii.Error):
            raise HTTPException(422, "Invalid attachment.") from None
        if not media:
            raise HTTPException(422, "Choose an attachment.")
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = member(db, phone)
        existing = db.execute("SELECT id FROM messages WHERE phone=? AND client_id=?", (phone, data.client_id)).fetchone()
        if existing:
            return {"id": existing["id"]}
        day = data.day or now().date().isoformat()
        meal = db.execute("SELECT status FROM meals WHERE phone=? AND day=?", (phone, day)).fetchone()
        stopping = data.kind == "text" and body.casefold() in {"stop", "बंद", "बंद करो"}
        occurrence_id = data.occurrence_id
        ambiguous = False
        if not stopping and data.day is None and occurrence_id is None:
            open_care = care.pending_occurrences(db, phone, day)
            open_lunch = meal and meal["status"] not in ("ate", "skipped")
            ambiguous = bool(open_care and (open_lunch or len(open_care) > 1))
            if len(open_care) == 1 and not ambiguous:
                occurrence_id = open_care[0]
        if not stopping and occurrence_id is not None:
            if not care.active_occurrence(care.occurrence(db, phone, occurrence_id)):
                raise HTTPException(422, "This care check-in is unavailable.")
        if not stopping and data.day and not meal:
            raise HTTPException(422, "This check-in is unavailable.")
        if stopping:
            occurrence_id = None
        process_lunch = bool(meal and occurrence_id is None and not stopping and not ambiguous)
        process = process_lunch or occurrence_id is not None
        mid = message(db, phone, day if process_lunch else None, "you", body, data.kind,
                      media if process else None, data.client_id, "pending" if process else "done",
                      occurrence_id=occurrence_id)
        if stopping:
            db.execute("UPDATE members SET reminders=0 WHERE phone=?", (phone,))
            care.stop_routines(db, phone, now())
            message(db, phone, None, "raju", "रिमाइंडर बंद हैं।" if row["language"] == "hi" else "Reminders are off.")
        elif occurrence_id is not None:
            db.execute("UPDATE care_occurrences SET latest=?,status='pending' WHERE id=?", (mid, occurrence_id))
        elif process_lunch:
            db.execute("UPDATE meals SET latest=?,status='pending',foods='[]' WHERE phone=? AND day=?",
                       (mid, phone, day))
        elif ambiguous:
            message(db, phone, None, "raju", "किस सवाल का जवाब है? उस संदेश पर जवाब दें।" if row["language"] == "hi"
                    else "Which check-in is this for? Please reply to that message.")
        else:
            message(db, phone, None, "raju", "आज का सवाल आने पर जवाब दें।" if row["language"] == "hi"
                    else "You can reply when your next check-in arrives.")
        return {"id": mid}


@app.get("/chat/{message_id}/audio")
def read_aloud(message_id: int, phone=Depends(identity)):
    with AUDIO_LOCKS[message_id % len(AUDIO_LOCKS)]:
        with database() as db:
            parent = member(db, phone)
            item = db.execute("""
                SELECT body,created FROM messages WHERE id=? AND phone=? AND sender='raju' AND kind='text'
            """, (message_id, phone)).fetchone()
            if not item:
                raise HTTPException(404, "Message unavailable.")
            cached = db.execute("SELECT bytes,content_type FROM message_audio WHERE message_id=?",
                                (message_id,)).fetchone()
        if cached:
            return Response(cached["bytes"], media_type=cached["content_type"], headers={"Cache-Control": "no-store"})
        if not sarvam_enabled():
            raise HTTPException(503, "Raju's server voice is unavailable.")
        try:
            audio, content_type = sarvam.synthesize(item["body"], parent["language"])
        except sarvam.SarvamError as error:
            print("Sarvam read-aloud unavailable:", error, flush=True)
            raise HTTPException(503, "Raju's server voice is unavailable.") from None
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            member(db, phone)
            exists = db.execute("SELECT 1 FROM messages WHERE id=? AND phone=? AND sender='raju' AND created=?",
                                (message_id, phone, item["created"])).fetchone()
            if not exists:
                raise HTTPException(404, "Message unavailable.")
            db.execute("INSERT INTO message_audio VALUES(?,?,?,?)",
                       (message_id, audio, content_type, now().isoformat()))
            db.execute("DELETE FROM message_audio WHERE created<?", ((now() - timedelta(days=7)).isoformat(),))
        return Response(audio, media_type=content_type, headers={"Cache-Control": "no-store"})
