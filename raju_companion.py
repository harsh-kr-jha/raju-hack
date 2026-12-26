"""Scoped companion context and transactional actions on the existing goal queue."""
from datetime import date, datetime, timedelta
import re
import json

import raju_family as family
import raju_agent as agent
import raju_goals as goals
from raju_timing import timing, open_question_reply, quiet_now
import raju_memory as memory
from raju_sarvam import _clock_times

SCHEMA = """
CREATE TABLE IF NOT EXISTS companion_reports(
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL, source INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    topic TEXT NOT NULL, status TEXT NOT NULL, event_day TEXT NOT NULL, evidence TEXT NOT NULL,
    superseded INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(goal_id,revision,source,topic)
);
CREATE TABLE IF NOT EXISTS companion_runs(
    job_id INTEGER PRIMARY KEY REFERENCES goal_jobs(id) ON DELETE CASCADE,
    version TEXT NOT NULL, outcome TEXT NOT NULL, actions TEXT NOT NULL
);
"""

TOPICS = {"physical": {"activity", "comfort"}, "meal": {"meal"}, "mood": {"mood"}, "change": {"change"}}


def head(db, phone):
    return db.execute("SELECT COALESCE(max(id),0) FROM messages WHERE phone=? AND sender='you'", (phone,)).fetchone()[0]


def current_goals(db, phone):
    return db.execute(f"""
        {goals.GOALS} WHERE g.phone=? AND g.state='active' AND m.state='active'
        AND g.kind NOT IN ('medicine','supplement') ORDER BY g.id
    """, (phone,)).fetchall()


def progress(db, row, moment):
    results = db.execute("""
        SELECT source,topic,status,event_day FROM companion_reports
        WHERE goal_id=? AND revision=? AND superseded=0 AND event_day>=?
        ORDER BY event_day DESC,source DESC LIMIT 16
    """, (row["id"], row["revision"], goals.day(moment - timedelta(days=30)))).fetchall()
    days = db.execute("""
        SELECT count(DISTINCT event_day) FROM companion_reports WHERE goal_id=? AND revision=?
        AND superseded=0 AND topic='activity' AND status='done' AND event_day BETWEEN ? AND ?
    """, (row["id"], row["revision"], goals.day(moment - timedelta(days=6)), goals.day(moment))).fetchone()[0]
    return {"reports": [dict(result) for result in results], "reported_activity_days_last_7": days}


def snapshot(db, job, moment, *, item=None, body="", target=None):
    phone = job["phone"]
    newest = head(db, phone)
    before = item["id"] if item else newest + 1
    rows = current_goals(db, phone)
    enabled, revision = memory.settings(db, phone)
    recent = db.execute("""
        SELECT m.id,m.sender,m.created,substr(m.body,1,360) AS body FROM messages m
        WHERE m.phone=? AND (? IS NULL OR m.id<?) AND m.body!='' AND m.created>=?
        AND NOT EXISTS (SELECT 1 FROM companion_forgotten f WHERE f.phone=m.phone AND f.source=m.id)
        ORDER BY m.id DESC LIMIT 10
    """, (phone, before if item else None, before, (moment - timedelta(hours=2)).isoformat())).fetchall()
    data = {
        "local_time": moment.isoformat(), "trigger": "chat" if item else "scheduled_review",
        "timing": timing(db, phone, moment, goals.profile(db, phone), item),
        "message": body[:2000], "memory_enabled": enabled,
        "recent": [dict(turn) for turn in reversed(recent)],
        "goals": [{"id": row["id"], "label": row["label"], "kind": row["kind"],
                   "purpose": row["instructions"][:240],
                   "window": [row["window_start"], row["window_end"]]} for row in rows],
        "preferences": memory.entries(db, phone, goals.utc(moment))[:6],
        "review_goal": None if item else job["goal_id"],
        "review_reason": None if item else json.loads(job["arguments"]).get("purpose", "regular check-in"),
        "reply_to": {"goal_id": target["goal_id"], "question": target["question"]} if target else None,
    }
    if not item:
        follow_id = json.loads(job["arguments"]).get("occurrence_id")
        if follow_id:
            follow = goals.scoped_occurrence(db, phone, follow_id)
            if follow:
                data["existing_question"] = {"text": follow["question"], "status": follow["status"]}
        elif moment.weekday() == 6 and data["review_reason"] == "regular check-in":
            data["review_reason"] = ("Weekly review. Use the reported progress to decide if one short "
                                     "question about what helped or which timing suits them would be useful.")
        row = next((row for row in rows if row["id"] == job["goal_id"]), None)
        if row:
            data["review_context"] = options(db, row, moment)
            data["review_context"]["expires_at"] = datetime.fromtimestamp(
                job["expires_at"], moment.tzinfo).isoformat()
    return data, (newest, revision, {row["id"]: row["revision"] for row in rows})


def options(db, row, moment):
    local_day = goals.day(moment)
    slots = goals.allowed_periods(db, row, local_day, moment)
    return {
        "progress": progress(db, row, moment),
        "contact_windows": [[datetime.fromtimestamp(value, moment.tzinfo).strftime("%H:%M")
                             for value in period] for period in slots],
        "open_question": bool(goals.check_state(db, row, local_day)["open"]),
        "pending": [dict(job) for job in db.execute("""
            SELECT kind,due_at FROM goal_jobs WHERE goal_id=? AND revision=? AND state='queued'
            AND kind IN ('plan','prompt','follow_up') ORDER BY due_at LIMIT 5
        """, (row["id"], row["revision"]))],
    }


def lookup(database, phone, before, moment, token, name, args):
    with database() as db:
        if memory.settings(db, phone)[1] != token[1] or not db.execute(
            "SELECT 1 FROM members WHERE phone=? AND state='active'", (phone,)
        ).fetchone():
            return []
        if name == "search_history":
            phrases = args.get("phrases")
            return memory.history(db, phone, before, phrases if isinstance(phrases, list) else [])
        if name == "read_thread":
            return memory.history(db, phone, before, [], source=args["source"])
        goal_id = args.get("goal_id")
        if type(goal_id) is int and goal_id in token[2]:
            row = goals.get_goal(db, goal_id)
            if goals.goal_active(row, token[2][goal_id]):
                return options(db, row, moment)
        return {}


def stop_today(db, row, moment, *, preserve_requested=True):
    local_day = goals.day(moment)
    goals.seed_adaptive(db, row, moment)
    for job in db.execute("""
        SELECT * FROM goal_jobs WHERE goal_id=? AND revision=? AND local_day=?
        AND kind IN ('plan','prompt','follow_up') AND state IN ('queued','running')
    """, (row["id"], row["revision"], local_day)).fetchall():
        if preserve_requested and json.loads(job["arguments"]).get("requested"):
            continue
        goals.record_outcome(db, job, moment, "companion_resolved", state="stopped")


def apply_changes(db, job, item, body, token, decision, moment):
    changes = decision.get("changes")
    if not isinstance(changes, list):
        return [], None
    accepted = []
    confirmed = None
    phone = job["phone"]
    fresh = head(db, phone) == token[0] == item["id"]
    for change in changes[:5]:
        if not isinstance(change, dict):
            continue
        action, evidence = change.get("action"), change.get("evidence")
        if not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 200 or evidence not in body:
            continue
        if action in ("remember", "correct_memory"):
            kind = change.get("kind")
            if not fresh or not memory.settings(db, phone)[0] or kind not in ("preference", "reason", "barrier"):
                continue
            if action == "correct_memory":
                memory_id = change.get("memory_id")
                if type(memory_id) is not int or not memory.forget(db, phone, memory_id):
                    continue
            days = change.get("temporary_days")
            expiry = goals.utc(moment + timedelta(days=days)) if type(days) is int and 1 <= days <= 30 else None
            db.execute("INSERT OR IGNORE INTO companion_memories(phone,source,kind,evidence,expires) VALUES(?,?,?,?,?)",
                       (phone, item["id"], kind, evidence, expiry))
            accepted.append(action)
            continue
        goal_id = change.get("goal_id")
        if type(goal_id) is not int or goal_id not in token[2]:
            continue
        row = goals.get_goal(db, goal_id)
        if not goals.goal_active(row, token[2][goal_id]):
            continue
        if action == "event":
            if record_report(db, row, item, change, evidence, moment, fresh):
                accepted.append(action)
        elif action == "cancel_review" and fresh:
            stop_today(db, row, moment, preserve_requested=False)
            db.execute("""
                UPDATE goal_occurrences SET status='declined' WHERE goal_id=? AND revision=?
                AND local_day=? AND status IN ('no reply','not yet','unclear')
            """, (goal_id, row["revision"], goals.day(moment)))
            accepted.append(action)
        elif action in ("plan_review", "set_reminder") and fresh and confirmed is None:
            time = schedule_action(db, row, item, change, evidence, moment)
            if time:
                accepted.append(action)
                if action == "set_reminder":
                    confirmed = time
    return accepted, confirmed


def record_report(db, row, item, change, evidence, moment, fresh):
    topic, status = change.get("topic"), change.get("status")
    if (not isinstance(topic, str) or topic not in TOPICS[row["kind"]]
            or status not in ("planned", "done", "declined", "reported")):
        return False
    today = goals.day(moment)
    try:
        event_day = date.fromisoformat(change.get("event_day", today)).isoformat()
    except (TypeError, ValueError):
        return False
    if event_day > today and status != "planned":
        return False
    replaces = change.get("replaces_source")
    if type(replaces) is int and replaces < item["id"]:
        changed = db.execute("""
            UPDATE companion_reports SET superseded=1 WHERE goal_id=? AND revision=?
            AND source=? AND topic=? AND superseded=0
        """, (row["id"], row["revision"], replaces, topic)).rowcount
        if not changed:
            return False
        db.execute("DELETE FROM goal_observations WHERE goal_id=? AND revision=? AND source_message=?",
                   (row["id"], row["revision"], replaces))
        db.execute("""
            UPDATE goal_occurrences SET status='no reply',source_message=NULL
            WHERE goal_id=? AND revision=? AND source_message=?
        """, (row["id"], row["revision"], replaces))
    inserted = db.execute("""
        INSERT OR IGNORE INTO companion_reports(goal_id,revision,source,topic,status,event_day,evidence)
        VALUES(?,?,?,?,?,?,?)
    """, (row["id"], row["revision"], item["id"], topic, status, event_day, evidence)).rowcount
    if not inserted:
        return False
    if event_day != today or not fresh:
        return True
    closes_goal = (topic in ("activity", "meal") and status in ("done", "declined")
                   or topic in ("meal", "mood", "change") and status == "reported")
    if closes_goal:
        occurrence = goals.observation_occurrence(db, row, today, moment, None)
        result = "done" if status == "done" else status
        goals.save_observation(db, row, item, occurrence, result, evidence, moment)
        stop_today(db, row, moment, preserve_requested=False)
    return True


def schedule_action(db, row, item, change, evidence, moment):
    clock = change.get("time")
    if not isinstance(clock, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock):
        return None
    requested = change["action"] == "set_reminder"
    if requested and clock not in _clock_times(evidence):
        return None
    today = goals.day(moment)
    due = goals.utc(goals.at(today, clock, moment))
    window = goals.next_period(db, row, today, moment, due)
    if due <= goals.utc(moment) or window is None or window[0] != due:
        return None
    if not db.execute("SELECT reminders FROM members WHERE phone=?", (row["phone"],)).fetchone()[0]:
        return None
    if goals.adaptive_block(db, row, today, moment):
        return None
    stop_today(db, row, moment, preserve_requested=not requested)
    goals.queue_goal(db, row, today, "prompt" if requested else "plan",
                     f"companion:{row['id']}:{row['revision']}:{item['id']}:{'reminder' if requested else 'review'}",
                     due, window[1], requested=requested, companion=True)
    return clock


def log_run(db, job, outcome, actions=()):
    db.execute("INSERT OR REPLACE INTO companion_runs VALUES(?,?,?,?)",
               (job["id"], agent.VERSION, outcome, json.dumps(actions)))


def process(database, job, moment, now, message, transcribe, *, decide=None, read_voice=None, normalize=None):
    """Return False for existing fixed reminders and separately scoped family jobs."""
    if job["kind"] not in ("plan", "inbound"):
        return False
    decide = decide or agent.decide
    item = target = None
    body = ""
    with database() as db:
        if job["kind"] == "inbound":
            item, candidates, target = goals.inbound_inputs(db, job)
            if not item or any(entry["targeted"] and entry["kind"] in goals.FIXED for entry in candidates):
                return False
            if item["kind"] not in ("text", "voice"):
                return False
    if item:
        body = goals.input_body(item, transcribe, read_voice=read_voice)[:2000]
        if not body:
            return False
    model_text = normalize(body, item["body_language"] or item["language"]) if item and normalize else body
    with database() as db:
        data, token = snapshot(db, job, moment, item=item, body=model_text, target=target)
        language = db.execute("SELECT language FROM members WHERE phone=?", (job["phone"],)).fetchone()
        if not language:
            return False
        data["reply_language"] = "Hindi" if language[0] == "hi" else "English"
        reason = review_block(db, job, moment) if not item else None
    decision = {}
    guarded = open_question_reply(model_text, data["timing"], language[0] == "hi") if item else None
    if (not guarded and item and not target and data["timing"]["fresh_check_in"]
            and re.fullmatch(r"(?:yes|ok(?:ay)?|sure|haan|हाँ|हां|ठीक है)[.!। ]*", model_text.strip(), re.I)):
        guarded = "आप किस बात के लिए कह रहे हैं?" if language[0] == "hi" else "What are you saying yes to?"
    if guarded:
        decision = {"reply": guarded, "changes": []}
    elif not reason:
        before = item["id"] if item else token[0] + 1
        decision = decide(data, lambda name, args: lookup(database, job["phone"], before, moment, token, name, args),
                          review=item is None)
    moment = now()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT state,claim FROM goal_jobs WHERE id=?", (job["id"],)).fetchone()
        if not current or current["state"] != "running" or current["claim"] != job["claim"]:
            return True
        same_memory = memory.settings(db, job["phone"])[1] == token[1]
        same_goals = {row["id"]: row["revision"] for row in current_goals(db, job["phone"])} == token[2]
        same_language = db.execute("SELECT language FROM members WHERE phone=?", (job["phone"],)).fetchone() == language
        if goals.utc(moment) >= job["expires_at"]:
            goals.clear_inbound(db, job, failed=True)
            goals.record_outcome(db, job, moment, "job_expired", state="expired")
            return True
        if not same_memory or not same_goals or not same_language:
            raise StaleCompanionContext
        if item is None:
            apply_review(db, job, moment, message, decision, reason, token)
            return True
        if item["kind"] == "voice":
            db.execute("UPDATE messages SET body=? WHERE id=? AND phone=?", (body, item["id"], job["phone"]))
            family.capture_help(db, job["phone"], item["id"], body, moment)
        actions, confirmed = apply_changes(db, job, item, model_text, token, decision, moment)
        fresh = token[0] == item["id"] == head(db, job["phone"])
        reply = agent.safe_text(decision.get("reply")) if fresh else None
        if confirmed:
            reply = (f"ठीक है, आज {confirmed} बजे याद दिलाऊँगा।" if item["language"] == "hi" else
                     f"I’ll remind you today at {confirmed}.")
        if reply:
            message(db, job["phone"], None, "raju", reply)
        elif fresh:
            message(db, job["phone"], None, "raju",
                    "आपका संदेश मिला।" if item["language"] == "hi" else "I got your message.")
        goals.clear_inbound(db, job)
        goals.record_outcome(db, job, moment, "companion_processed", source=item["id"])
        log_run(db, job, "replied" if reply else "no_generated_reply", actions)
    return True


class StaleCompanionContext(RuntimeError):
    """Retry after an approval or memory setting changed during a provider request."""


def review_block(db, job, moment):
    if quiet_now(moment, goals.profile(db, job["phone"])):
        return "quiet_hours"
    row = goals.get_goal(db, job["goal_id"])
    if not goals.goal_active(row, job["revision"]):
        return "goal_changed"
    if job["local_day"] != goals.day(moment):
        return "outside_allowed_window"
    if not db.execute("SELECT reminders FROM members WHERE phone=?", (row["phone"],)).fetchone()[0]:
        return "reminders_paused"
    if db.execute("""
        SELECT 1 FROM messages WHERE phone=? AND sender='you' AND processing IN ('pending','agent_pending')
        LIMIT 1
    """, (job["phone"],)).fetchone():
        return "new_message_pending"
    if db.execute("""
        SELECT 1 FROM messages WHERE phone=? AND sender='you' AND created>=? LIMIT 1
    """, (job["phone"], (moment - timedelta(minutes=10)).isoformat())).fetchone():
        return "recent_conversation"
    follow_id = json.loads(job["arguments"]).get("occurrence_id")
    if follow_id:
        follow = goals.scoped_occurrence(db, job["phone"], follow_id)
        if not follow or not goals.can_follow(db, row, follow, moment):
            return "no_follow_up_needed"
        return None
    if db.execute("""
        SELECT 1 FROM goal_events e JOIN goals g ON g.id=e.goal_id
        WHERE e.phone=? AND e.at>=? AND g.kind NOT IN ('medicine','supplement')
        AND (e.action='prompt' AND e.reason='sent' OR e.action='follow_up' AND e.reason='confirmation_asked')
        LIMIT 1
    """, (job["phone"], goals.utc(moment - timedelta(minutes=90)))).fetchone():
        return "contact_cooldown"
    if db.execute("""
        SELECT 1 FROM goal_occurrences o JOIN goals g ON g.id=o.goal_id
        WHERE g.phone=? AND g.state='active' AND o.revision=g.revision
        AND g.kind NOT IN ('medicine','supplement') AND o.local_day=? AND o.sent_at IS NOT NULL
        AND o.status IN ('no reply','not yet','unclear','pending') LIMIT 1
    """, (job["phone"], job["local_day"])).fetchone():
        return "question_outstanding"
    return goals.adaptive_block(db, row, job["local_day"], moment)


def apply_review(db, job, moment, message, decision, reason, token):
    row = goals.get_goal(db, job["goal_id"])
    reason = reason or review_block(db, job, moment)
    if head(db, job["phone"]) != token[0]:
        reason = "new_message_pending"
    now = goals.utc(moment)
    args = json.loads(job["arguments"])
    attempts = args.get("deferrals", 0)
    requested_delay = decision.get("delay_minutes") if decision.get("action") == "defer" else None
    delay = 15 if reason in ("new_message_pending", "recent_conversation") else requested_delay if not reason else None
    if type(delay) is int and 5 <= delay <= 90 and attempts < 2:
        due = now + delay * 60
        window = goals.next_period(db, row, job["local_day"], moment, due)
        if window and window[0] < job["expires_at"]:
            goals.queue_goal(db, row, job["local_day"], "plan", f"review:{job['id']}", window[0],
                             min(job["expires_at"], window[1]), deferrals=attempts + 1, companion=True,
                             purpose=args.get("purpose", "regular check-in"),
                             occurrence_id=args.get("occurrence_id"))
            goals.record_outcome(db, job, moment, "companion_deferred")
            log_run(db, job, "deferred")
            return
    question = agent.safe_text(decision.get("question"))
    topic = decision.get("topic")
    if (not reason and now < job["expires_at"] and decision.get("action") == "ask" and question
            and isinstance(topic, str) and topic in TOPICS[row["kind"]]):
        follow_id = args.get("occurrence_id")
        if follow_id:
            message(db, row["phone"], None, "raju", question,
                    goal_occurrence_id=follow_id, prompt_target=True)
            goals.alert(db, row["phone"], moment, f"goal:care:{follow_id}:follow-up")
            goals.goal_event(db, row, moment, "follow_up", "confirmation_asked", occurrence_id=follow_id)
        else:
            key = f"companion-prompt:{job['id']}"
            goals.queue_goal(db, row, job["local_day"], "prompt", key, now, job["expires_at"],
                             question=question, topic=topic, companion=True)
            prompt = db.execute("SELECT * FROM goal_jobs WHERE action_key=?", (key,)).fetchone()
            goals.deliver_job(db, prompt, moment, message)
        result = "companion_prompt_decided"
    else:
        result = reason or "companion_skipped"
    goals.record_outcome(db, job, moment, result)
    log_run(db, job, result)
