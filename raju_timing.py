"""Time context shared by Raju's conversational and scheduling decisions."""
from datetime import datetime
import re


TIME_RULES = """
Use timing.local_time as the current local clock. Interpret 'today', 'later' and 'now'
relative to when each message was sent. A recent exchange may be continued naturally.
After a long gap or a date change, an earlier intention is historical: never assume
it happened or is still underway. Reconfirm before acting on an ambiguous reference.
During night or personal quiet hours, do not initiate exercise, outings or routine
nudges. Answer the parent's immediate question; never infer they are resting or awake
for a particular reason. Respond to explicit requests for help at any hour.
"""


def quiet_now(moment, profile):
    clock = moment.strftime("%H:%M")
    start, end = profile.get("quiet_start"), profile.get("quiet_end")
    personal = False
    if start and end:
        personal = start <= clock < end if start < end else clock >= start or clock < end
    return personal or moment.hour >= 22 or moment.hour < 6


def timing(db, phone, moment, profile, item=None):
    before = item["id"] if item is not None else 9223372036854775807
    sent = datetime.fromisoformat(item["created"]) if item is not None else moment
    previous = db.execute("SELECT created FROM messages WHERE phone=? AND id<? ORDER BY id DESC LIMIT 1",
                          (phone, before)).fetchone()
    parent = db.execute("SELECT created FROM messages WHERE phone=? AND id<? AND sender='you' ORDER BY id DESC LIMIT 1",
                        (phone, before)).fetchone()

    def minutes_since(row):
        return max(0, int((sent - datetime.fromisoformat(row[0])).total_seconds() // 60)) if row else None

    gap = minutes_since(parent)
    return {"local_time": moment.isoformat(), "message_time": sent.isoformat() if item is not None else None,
            "minutes_since_previous_turn": minutes_since(previous), "minutes_since_previous_parent": gap,
            "fresh_check_in": bool(parent and (gap >= 120 or datetime.fromisoformat(parent[0]).date() != sent.date())),
            "quiet_now": quiet_now(moment, profile)}


def open_question_reply(text, context, hindi):
    if not re.fullmatch(r"(?:abhi (?:kya|kyaa) karu[nm]?|अभी क्या कर[ूु][ँं]?|what (?:should|can) i do(?: now)?|what now)[ ?!.।]*",
                        text.strip(), re.I):
        return None
    if context.get("quiet_now"):
        return ("इस वक्त आपको किस चीज़ में मदद चाहिए? हम यहीं बात कर सकते हैं।" if hindi else
                "What would help right now? We can talk here for a bit.")
    if context.get("fresh_check_in"):
        return "अभी आपके मन में क्या है?" if hindi else "What’s on your mind right now?"
    return None
