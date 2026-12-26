"""Regression checks for goal permissions and reminder delivery."""
from contextlib import ExitStack
import base64
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import raju_server as server


CARETAKER = "+15550100101"
PARENT = "+15550100102"
OTHER = "+15550100103"


class PilotClock(datetime):
    current = datetime(2026, 12, 26, 12, 0, tzinfo=server.TZ)

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)


class GoalPolicyTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        PilotClock.current = datetime(2026, 12, 26, 12, 0, tzinfo=server.TZ)
        temp = stack.enter_context(TemporaryDirectory())
        stack.enter_context(patch.multiple(
            server, DB=str(Path(temp) / "goals.sqlite3"), datetime=PilotClock,
            LOCAL=True, LIVE_SARVAM=False, worker=lambda _stop: None, model_worker=lambda _stop: None,
        ))
        self.client = stack.enter_context(TestClient(server.app))
        self.request("PUT", "/home", CARETAKER, {"name": "Test family"})
        self.request("PUT", "/home", OTHER, {"name": "Other family"})
        self.request("POST", "/home/invites", CARETAKER, {
            "phone": PARENT, "name": "Mum", "language": "hi", "lunch": "12:15",
        })
        self.request("PUT", "/membership", PARENT, {"reminders": True, "sharing": True})

    def request(self, method, path, phone, data=None, status=200):
        response = self.client.request(method, path, headers={"Authorization": f"Bearer {phone}"}, json=data)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def create(self, kind, label, **fields):
        return self.request("POST", f"/home/members/{PARENT}/goals", CARETAKER,
                            {"kind": kind, "label": label, **fields})["goal"]

    def consent(self, goal, *, sharing=True):
        return self.request("PUT", f"/me/goals/{goal['id']}", PARENT, {
            "accept": True, "sharing": sharing, "revision": goal["revision"],
        })

    def advance(self, minutes):
        PilotClock.current += timedelta(minutes=minutes)
        server.schedule(server.now())

    def drain(self, *, update=None, converse=False, transcribe=None):
        def plan(context):
            return server.goal_agent.plan(context, live=False)

        def interpret(body, contexts, language):
            return server.goal_agent.understand(body, contexts, language, live=False)

        def compose(body, history, language):
            return server.conversation.reply(body, history, language, live=False)

        for _ in range(12):
            if not server.goals.process_job(server.database, server.now, server.message, plan, interpret,
                                            update=update, compose=compose if converse else None, transcribe=transcribe):
                return
        self.fail("Goal jobs did not drain.")

    def test_fixed_reminder_approval_deduplication_and_hindi_reply(self):
        goal = self.create("medicine", "Fictional medicine plan", times=["12:10", "12:12"],
                           instructions="Follow the written plan.", source="Approved example",
                           share_requested=True)
        self.request("PUT", f"/me/goals/{goal['id']}", OTHER,
                     {"accept": True, "sharing": True, "revision": goal["revision"]}, 404)
        self.advance(10)
        self.assertFalse(self.request("GET", "/chat", PARENT)["reply_targets"])
        self.consent(goal)
        self.advance(0)
        self.advance(0)
        chat = self.request("GET", "/chat", PARENT)
        target, = chat["reply_targets"]
        self.assertEqual(target["kind"], "medicine")
        self.assertEqual(sum("Follow the written plan." in item["body"] for item in chat["messages"]), 1)
        self.request("POST", "/chat", PARENT, {
            "client_id": "hindi-confirmation", "body": "कर लिया", "goal_occurrence_id": target["goal_occurrence_id"],
        })
        self.drain()
        summary, = self.request("GET", "/home", CARETAKER)["goals_today"]
        self.assertEqual(summary["status"], "done")
        self.advance(5)
        chat = self.request("GET", "/chat", PARENT)
        self.assertEqual(sum("Follow the written plan." in item["body"] for item in chat["messages"]), 1)
        self.assertEqual(self.request("GET", "/home", CARETAKER)["goals_today"][0]["status"], "missed")

    def test_caretaker_note_suggests_tracking_and_reminding_without_activating(self):
        path = f"/home/members/{PARENT}/goals"
        note = {"note": "Mum has constipation and already has an evening isabgol routine."}
        self.request("POST", path + "/suggest", OTHER, note, 404)
        drafts = self.request("POST", path + "/suggest", CARETAKER, note)["drafts"]
        self.assertEqual({(draft["kind"], draft["action"]) for draft in drafts},
                         {("physical", "track"), ("supplement", "remind")})
        fixed = next(draft for draft in drafts if draft["action"] == "remind")
        self.assertEqual(fixed["times"], [])
        self.assertEqual(fixed["instructions"], "")
        self.assertEqual(self.request("GET", path, CARETAKER)["goals"], [])
        self.assertEqual(self.request("GET", "/me/goals", PARENT)["goals"], [])

    def test_early_meal_report_cancels_question_and_consent_hides_result(self):
        goal = self.create("meal", "Lunch", window_start="12:15", window_end="14:00", share_requested=True)
        self.consent(goal)
        self.request("POST", "/chat", PARENT, {
            "client_id": "early-lunch-report", "general": True, "body": "दोपहर में मैंने दाल और चावल खाया।",
        })
        self.drain()
        self.advance(15)
        self.drain()
        self.advance(0)
        self.assertFalse(self.request("GET", "/chat", PARENT)["reply_targets"])
        summary, = self.request("GET", "/home", CARETAKER)["goals_today"]
        self.assertEqual(summary["status"], "reported")
        self.assertNotIn("दाल", str(summary))
        self.consent(goal, sharing=False)
        self.assertFalse(self.request("GET", "/home", CARETAKER)["goals_today"])

    def test_reply_can_report_another_approved_goal_without_mixing_results(self):
        medicine = self.create("medicine", "Fictional written plan", times=["12:10"],
                               instructions="Follow the written plan.", source="Approved example",
                               share_requested=True)
        lunch = self.create("meal", "Lunch", window_start="12:15", window_end="14:00", share_requested=True)
        self.consent(medicine)
        self.consent(lunch)
        self.advance(10)
        target, = self.request("GET", "/chat", PARENT)["reply_targets"]
        self.request("POST", "/chat", PARENT, {
            "client_id": "two-topic-reply", "goal_occurrence_id": target["goal_occurrence_id"],
            "body": "कर लिया। दोपहर में मैंने दाल और चावल खाया।",
        })
        self.drain()
        rows = self.request("GET", "/home", CARETAKER)["goals_today"]
        self.assertEqual({row["label"]: row["status"] for row in rows},
                         {"Fictional written plan": "done", "Lunch": "reported"})
        self.advance(5)
        self.drain()
        server.schedule(server.now())
        self.assertFalse(self.request("GET", "/chat", PARENT)["reply_targets"])

    def test_expired_worker_lease_retries_without_two_questions(self):
        goal = self.create("meal", "Lunch", window_start="12:15", window_end="14:00")
        self.consent(goal, sharing=False)
        self.advance(15)
        with server.database() as db:
            claimed = server.goals.claim_job(db, server.now())
        self.assertEqual(claimed["kind"], "plan")
        self.advance(2)
        self.drain()
        self.advance(0)
        self.advance(0)
        chat = self.request("GET", "/chat", PARENT)
        self.assertEqual(sum(row["goal_occurrence_id"] is not None for row in chat["messages"]), 1)

    def test_sarvam_update_proposal_requires_sharing_at_delivery(self):
        goal = self.create("change", "Unexpected changes", window_start="13:00", window_end="16:00",
                           share_requested=True, updates="important")
        self.consent(goal)
        self.request("POST", "/chat", PARENT, {
            "client_id": "change-report", "general": True, "body": "My routine changed today.",
        })
        self.drain(update=lambda _context: {"action": "notify", "reason": "useful_change"})
        alert = f"goal:update:{goal['id']}:{goal['revision']}"
        with server.database() as db:
            self.assertTrue(server.goals.alert_allowed(db, CARETAKER, alert, server.now()))
            self.assertFalse(server.goals.alert_allowed(db, OTHER, alert, server.now()))
        self.consent(goal, sharing=False)
        with server.database() as db:
            self.assertFalse(server.goals.alert_allowed(db, CARETAKER, alert, server.now()))

    def test_conversation_follows_walking_context_across_text_and_voice(self):
        goal = self.create("physical", "Physical wellbeing", instructions="Ask about walking and his knees.",
                           window_start="13:00", window_end="16:00", share_requested=True)
        self.consent(goal)
        self.request("POST", "/chat", PARENT, {
            "client_id": "walk-plan", "body": "aaj mai chalne jaa raha hu", "general": True,
        })
        self.drain(converse=True)
        first = self.request("GET", "/chat", PARENT)["messages"][-1]
        self.assertIn("घुटने", first["body"])
        rows = self.request("GET", "/home", CARETAKER)["goals_today"]
        self.assertEqual(rows[0]["status"], "not yet")
        self.request("POST", "/chat", PARENT, {
            "client_id": "walk-return", "general": True, "kind": "voice",
            "media": base64.b64encode(b"demo clip").decode(),
        })
        self.drain(converse=True, transcribe=lambda _clip: "wapas aa gaya hu")
        chat = self.request("GET", "/chat", PARENT)["messages"]
        self.assertEqual(chat[-2]["body"], "wapas aa gaya hu")
        self.assertIn("टहलने के बाद घुटने", chat[-1]["body"])
        self.request("POST", "/chat", PARENT, {
            "client_id": "knees-feeling", "general": True, "body": "अब ठीक है",
        })
        self.drain(converse=True)
        rows = self.request("GET", "/home", CARETAKER)["goals_today"]
        self.assertEqual(rows[0]["status"], "reported")
        self.assertNotIn("अब ठीक है", str(rows))

    def test_chat_without_goals_and_silent_voice_note(self):
        self.request("POST", "/chat", PARENT, {
            "client_id": "hello-raju", "body": "नमस्ते", "general": True,
        })
        self.drain(converse=True)
        self.assertIn("आपका दिन", self.request("GET", "/chat", PARENT)["messages"][-1]["body"])
        self.request("POST", "/chat", PARENT, {
            "client_id": "quiet-voice", "general": True, "kind": "voice",
            "media": base64.b64encode(b"demo silence").decode(),
        })
        self.drain(converse=True, transcribe=lambda _clip: "")
        chat = self.request("GET", "/chat", PARENT)["messages"]
        self.assertEqual(chat[-2]["processing"], "failed")
        self.assertIn("आवाज़", chat[-1]["body"])

    def test_raju_accepts_rest_decision_without_reopening_it(self):
        conversation = server.conversation
        history = {"recent": [
            {"speaker": "parent", "text": "chale jaenge.. lekin dukh rha hai"},
            {"speaker": "raju", "text": "आप टहलना चाहेंगे या थोड़ा आराम करना चाहेंगे?"},
        ], "goals": []}
        with patch.object(conversation, "_json_chat") as model:
            result = conversation.reply("accha rest kar leta hun", history, "hi", live=True)
        model.assert_not_called()
        self.assertEqual(result, "ठीक है। फिर जब मन हो, बात करेंगे।")

        with patch.object(conversation, "_json_chat", return_value={"reply": "क्या आप आराम करना चाहेंगे"}) as model:
            result = conversation.reply("ghutne abhi dukh rahe hain", history, "hi", live=True)
        self.assertFalse(model.call_args.args[1]["may_ask"])
        self.assertEqual(result, "समझ गया।")

    def test_companion_retrieves_and_forgets_parent_memory(self):
        from raju_memory import history
        from raju_companion import process

        self.request("PUT", "/me/memory", PARENT, {"enabled": True})
        body = "I like walking with company."
        self.request("POST", "/chat", PARENT, {"client_id": "preference", "body": body, "general": True})

        def decide(context, lookup, *, review):
            self.assertFalse(review)
            self.assertEqual(context["message"], body)
            return {"reply": "Company makes it more fun.", "changes": [
                {"action": "remember", "kind": "preference", "evidence": body},
            ]}

        self.run_companion_job(process, decide)
        saved, = self.request("GET", "/me/memory", PARENT)["items"]
        self.request("DELETE", f"/me/memory/{saved['id']}", OTHER, status=404)
        PilotClock.current += timedelta(days=8)
        with server.database() as db:
            self.assertEqual(history(db, PARENT, 1000, ["sair"])[0]["text"], body)
            self.assertEqual(history(db, OTHER, 1000, ["sair"]), [])
        self.request("DELETE", f"/me/memory/{saved['id']}", PARENT)
        with server.database() as db:
            self.assertEqual(history(db, PARENT, 1000, ["sair"]), [])

    def run_companion_job(self, process, decide):
        def companion(job, moment):
            return process(server.database, job, moment, server.now, server.message, None, decide=decide)

        self.assertTrue(server.goals.process_job(
            server.database, server.now, server.message, lambda _: {}, lambda *_: [], companion=companion))

    def test_companion_changes_course_before_a_scheduled_question(self):
        from raju_companion import process

        goal = self.create("physical", "Evening walks", instructions="Ask about walks and comfort.",
                           window_start="13:00", window_end="18:00", follow_up_minutes=30, share_requested=True)
        self.consent(goal)
        self.advance(59)
        self.advance(1)
        self.run_companion_job(process, lambda *_args, **_kwargs: {
            "action": "defer", "delay_minutes": 30, "question": "", "topic": "activity"})
        self.advance(10)
        body = "Went for a walk. My knee still aches."
        self.request("POST", "/chat", PARENT, {"client_id": "early-walk", "body": body, "general": True})
        self.run_companion_job(process, lambda *_args, **_kwargs: {
            "reply": "Good to hear you got out. That ache sounds frustrating.",
            "changes": [
                {"action": "event", "goal_id": goal["id"], "topic": "activity", "status": "done",
                 "evidence": "Went for a walk"},
                {"action": "event", "goal_id": goal["id"], "topic": "comfort", "status": "reported",
                 "evidence": "My knee still aches"},
            ]})
        self.advance(25)
        with server.database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM companion_reports").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM goal_jobs WHERE state='queued' AND goal_id=? "
                                        "AND kind IN ('plan','prompt','follow_up')", (goal["id"],)).fetchone()[0], 0)
        shared, = self.request("GET", "/home", CARETAKER)["goals_today"]
        self.assertEqual(shared["status"], "done")
        self.assertNotIn("knee", str(shared))

    def test_companion_rechecks_a_follow_up_with_fresh_context(self):
        from raju_companion import process

        self.create_and_accept_walk()
        self.advance(60)
        self.run_companion_job(process, lambda *_args, **_kwargs: {
            "action": "ask", "question": "Did you get a chance to go out?", "topic": "activity", "delay_minutes": 0})
        self.advance(15)

        def reconsider(context, lookup, *, review):
            self.assertTrue(review)
            self.assertEqual(context["existing_question"]["status"], "no reply")
            return {"action": "skip", "question": "", "topic": "", "delay_minutes": 0}

        self.run_companion_job(process, reconsider)
        questions = [item for item in self.request("GET", "/chat", PARENT)["messages"]
                     if item["goal_occurrence_id"] is not None]
        self.assertEqual(len(questions), 1)

    def create_and_accept_walk(self):
        goal = self.create("physical", "Evening walks", window_start="13:00", window_end="18:00",
                           follow_up_minutes=15)
        self.consent(goal)

    def test_companion_tool_result_becomes_model_context(self):
        from raju_agent import decide

        first = {"id": "lookup1", "function": {"name": "search_history", "arguments": '{"phrases":["sair"]}'}}
        second = {"id": "lookup2", "function": {"name": "read_thread", "arguments": '{"source":1}'}}
        final = {"id": "finish", "function": {"name": "finish_chat",
                                             "arguments": '{"reply":"After tea, like last time.","changes":[]}'}}
        with patch("raju_agent.chat_messages", side_effect=[
            {"tool_calls": [first]}, {"tool_calls": [second]}, {"tool_calls": [final]},
        ]) as model:
            result = decide({"memory_enabled": True}, lambda *_: [{"source": 1, "text": "After tea"}])
        self.assertEqual(result["reply"], "After tea, like last time.")
        sent = model.call_args.args[0]
        self.assertEqual([row["tool_call_id"] for row in sent if row["role"] == "tool"], ["lookup1", "lookup2"])


if __name__ == "__main__":
    unittest.main()
