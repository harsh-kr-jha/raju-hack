"""Exercise caretaker privacy, longitudinal updates and incident delivery."""
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch

import test_raju_goals as pilot
import raju_family as family
import raju_server as server


class FamilyTest(TestCase):
    request = pilot.GoalPolicyTest.request
    advance = pilot.GoalPolicyTest.advance
    def setUp(self):
        with patch.multiple(server, family_worker=lambda _: None, safety_worker=lambda _: None,
                            urgent_worker=lambda _: None):
            pilot.GoalPolicyTest.setUp(self)

    def send(self, key, body):
        return self.request("POST", "/chat", pilot.PARENT, {
            "client_id": key, "body": body, "general": True,
        })["id"]

    def test_full_sharing_survives_retries_and_controls_chat_and_media_access(self):
        path = f"/home/members/{pilot.PARENT}/chat"
        self.request("GET", path, pilot.CARETAKER, status=404)
        choice = {"reminders": True, "sharing": True, "share_chat": True, "owner": pilot.CARETAKER}
        self.request("PUT", "/membership", pilot.PARENT, choice)
        self.assertEqual(self.request("GET", "/me", pilot.PARENT)["member"]["share_chat"], 1)
        self.assertTrue(self.request("GET", "/me/family-sharing", pilot.PARENT)["detailed"])
        photo = self.request("POST", "/chat", pilot.PARENT, {
            "client_id": "shared-photo", "kind": "photo", "media": "cGhvdG8=", "general": True,
        })["id"]
        voice = self.request("POST", "/chat", pilot.PARENT, {
            "client_id": "shared-voice", "kind": "voice", "media": "dm9pY2U=", "general": True,
        })["id"]
        self.request("GET", path, pilot.OTHER, status=404)
        self.request("GET", f"{path}/{photo}/attachment", pilot.OTHER, status=404)
        response = self.client.get(f"{path}/{photo}/attachment",
                                   headers={"Authorization": f"Bearer {pilot.CARETAKER}"})
        self.assertEqual(response.content, b"photo")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.request("PUT", f"/me/family-sharing/private/{photo}", pilot.PARENT)
        self.request("GET", f"{path}/{photo}/attachment", pilot.CARETAKER, status=404)
        visible = self.request("GET", path, pilot.CARETAKER)["messages"]
        self.assertIn(voice, [item["id"] for item in visible if item["has_attachment"]])
        self.assertNotIn(photo, [item["id"] for item in visible])

        self.request("PUT", "/me/family-sharing", pilot.PARENT, {"share_chat": False})
        self.request("PUT", "/membership", pilot.PARENT, choice)
        self.assertEqual(self.request("GET", "/me", pilot.PARENT)["member"]["share_chat"], 0)
        self.request("GET", path, pilot.CARETAKER, status=404)
        self.request("GET", f"{path}/{voice}/attachment", pilot.CARETAKER, status=404)
        with server.database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM shared_attachments").fetchone()[0], 0)

    def test_parent_can_join_with_chat_private_and_answer_is_saved(self):
        parent = "+15550100104"
        self.request("POST", "/home/invites", pilot.CARETAKER, {
            "phone": parent, "name": "Dad", "language": "en", "lunch": "12:15",
        })
        choice = {"reminders": False, "sharing": False, "share_chat": False, "owner": pilot.CARETAKER}
        self.request("PUT", "/membership", parent, {**choice, "owner": pilot.OTHER}, status=409)
        self.request("PUT", "/membership", parent, choice)
        self.request("PUT", "/membership", parent, {**choice, "share_chat": True, "sharing": True})
        member = self.request("GET", "/me", parent)["member"]
        self.assertEqual((member["state"], member["share_chat"], member["sharing"]), ("active", 0, 0))
        self.request("GET", f"/home/members/{parent}/chat", pilot.CARETAKER, status=404)

    def test_build_and_enter_home_have_distinct_states_and_permissions(self):
        parent = "+15550100104"
        build = "/me?entry=build_home"
        enter = "/me?entry=enter_home"
        self.assertEqual(self.request("GET", build, pilot.CARETAKER)["state"], "ready")
        self.assertEqual(self.request("GET", enter, pilot.CARETAKER)["state"], "waiting_for_invite")
        self.assertEqual(self.request("GET", build, parent)["state"], "create_home")
        self.assertEqual(self.request("GET", enter, parent)["state"], "waiting_for_invite")

        invite = {"phone": parent, "name": "Dad", "language": "en"}
        self.request("POST", "/home/invites", parent, {**invite, "phone": pilot.OTHER}, status=404)
        self.request("POST", "/home/invites", pilot.CARETAKER, invite)
        parent_entry = self.request("GET", enter, parent)
        self.assertEqual(parent_entry["state"], "confirm_membership")
        self.assertEqual(parent_entry["member"]["owner"], pilot.CARETAKER)
        self.assertNotIn("home", parent_entry)
        self.assertNotIn("member", self.request("GET", build, parent))
        self.request("GET", "/chat", parent, status=404)
        self.request("GET", "/home", parent, status=404)

        self.request("PUT", "/membership", parent, {
            "reminders": False, "sharing": False, "share_chat": False, "owner": pilot.CARETAKER,
        })
        self.assertEqual(self.request("GET", enter, parent)["state"], "ready")
        self.request("GET", "/chat", parent)
        self.request("GET", "/home", parent, status=404)
        self.assertEqual(len(self.request("GET", "/home", pilot.CARETAKER)["members"]), 2)

    def test_history_and_revocation(self):
        path = f"/home/members/{pilot.PARENT}/summaries"
        old = self.send("old-update", "I went to the park with friends.")
        self.advance(60)
        new = self.send("new-update", "Today was quieter. I read at home.")
        self.request("PUT", "/me/family-sharing", pilot.PARENT, {"detailed": True, "include_history": True})

        def extract(batch, _earlier):
            self.assertEqual([row["id"] for row in batch], [old, new])
            return {
                old: [{"detail": "Visited the park with friends.", "topic": "social", "status": "reported", "importance": 1}],
                new: [{"detail": "Read at home.", "topic": "other", "status": "reported", "importance": 2}],
            }

        with patch.object(family, "extract", side_effect=extract):
            family.process_report(server.database, server.now(), True)
        report = self.request("GET", f"{path}/latest", pilot.CARETAKER)["report"]
        self.assertEqual([event["source"] for event in report["timeline"]], [new, old])
        self.request("GET", f"{path}/latest", pilot.OTHER, status=404)
        self.request("PUT", f"/me/family-sharing/private/{new}", pilot.PARENT)
        self.assertEqual([x["source"] for x in
            self.request("GET", f"{path}/latest", pilot.CARETAKER)["report"]["timeline"]], [old])
        self.request("PUT", "/me/family-sharing", pilot.PARENT, {"detailed": False})
        self.assertFalse(self.request("GET", f"{path}/latest", pilot.CARETAKER)["enabled"])

    def test_evening_digest_is_independent_of_an_on_demand_report(self):
        self.request("PUT", "/me/family-sharing", pilot.PARENT, {"detailed": True})
        source = self.send("evening-story", "Spent the afternoon reading.")
        with patch.object(family, "extract", return_value={
            source: [{"detail": "Spent the afternoon reading.", "topic": "other",
                      "status": "reported", "importance": 1}],
        }):
            family.process_report(server.database, server.now(), True)
        self.advance(8 * 60 + 1)
        family.process_report(server.database, server.now(), True)
        server.schedule(server.now())
        with server.database() as db:
            self.assertEqual(db.execute(
                "SELECT count(*) FROM alerts WHERE phone=? AND kind='family_digest'",
                (pilot.CARETAKER,)).fetchone()[0], 1)

    def test_dashboard_counts_confirmed_days_and_keeps_gaps(self):
        self.request("PUT", "/me/family-sharing", pilot.PARENT, {"detailed": True, "include_history": True})
        today = server.now().isoformat()
        day = server.now().date()
        entries = [
            (8, "sleep", "I slept seven hours.", {"sleep_minutes": 420}),
            (2, "physical", "My knee hurt.", {"concern": "pain"}),
            (1, "physical", "My knee hurt again.", {"concern": "pain"}),
            (1, "activity", "I skipped the walk.", {"outcome": "no_activity"}),
            (0, "activity", "I walked today.", {"outcome": "active"}),
            (0, "sleep", "I slept six hours.", {"sleep_minutes": 360}),
            (0, "mood", "I felt good.", {"status": "planned"}),
        ]
        with server.database() as db:
            for days, topic, detail, fields in entries:
                at = (server.now() - timedelta(days=days)).isoformat()
                source = db.execute("""
                    INSERT INTO messages(phone,sender,body,created) VALUES(?,'you',?,?) RETURNING id
                """, (pilot.PARENT, detail, at)).fetchone()[0]
                fact = dict(topic=topic, detail=detail, importance=1, status="reported")
                fact.update(fields)
                db.execute("INSERT INTO family_facts VALUES(?,?,1,?)",
                           (source, pilot.PARENT, family.json.dumps([fact])))
        path = f"/home/members/{pilot.PARENT}/summaries/latest?period=week"
        stats = self.request("GET", path, pilot.CARETAKER)["report"]["dashboard"]
        cards = {card["key"]: card for card in stats["cards"]}
        self.assertEqual((cards["sleep"]["value"], cards["sleep"]["previous"]), (360, 420))
        self.assertEqual(cards["activity"]["points"][-3:], [None, 0, 1])
        self.assertIsNone(cards["mood"]["value"])
        self.assertEqual(stats["attention"][0]["days"], 2)
        self.assertEqual(stats["end"], day.isoformat())

    def test_urgent_request_deduplicates_and_survives_midnight(self):
        pilot.PilotClock.current = pilot.PilotClock.current.replace(hour=23, minute=59)
        self.request("PUT", "/device", pilot.CARETAKER, {"token": "t" * 64})
        one = self.request("POST", "/me/help", pilot.PARENT, {"request_id": "tap-one-1"})["id"]
        again = self.request("POST", "/me/help", pilot.PARENT, {"request_id": "tap-one-1"})["id"]
        two = self.request("POST", "/me/help", pilot.PARENT, {"request_id": "tap-two-2"})["id"]
        self.assertEqual(one, again)
        self.assertNotEqual(one, two)
        pilot.PilotClock.current += timedelta(minutes=2)
        seen = []
        for _ in (one, two):
            family.dispatch(server.database, server.now(), lambda _, incident: seen.append(incident) or True)
        self.assertCountEqual(seen, [one, two])
        self.request("POST", f"/home/incidents/{one}/acknowledge", pilot.OTHER, status=404)
        self.request("POST", f"/home/incidents/{one}/acknowledge", pilot.CARETAKER)
        self.assertEqual(len(self.request("GET", "/home/incidents", pilot.CARETAKER)["incidents"]), 2)
        with server.database() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM family_incident_outbox WHERE incident=?", (one,)).fetchone())

    def test_automatic_screen_runs_in_shadow_and_explicit_chat_help_alerts_immediately(self):
        self.request("PUT", "/me/family-sharing", pilot.PARENT, {"urgent": True})
        fictional = self.send("serious-story", "I fell and can't get up.")
        with patch.object(family.sarvam, "_json_chat", return_value={
            "urgency": "urgent", "evidence": "I fell and can't get up.",
        }):
            family.process_safety(server.database, server.now(), True)
        with server.database() as db:
            self.assertEqual(db.execute(
                "SELECT state FROM family_safety_queue WHERE source=?", (fictional,)).fetchone()[0],
                "urgent_candidate")
        self.assertEqual(self.request("GET", "/home/incidents", pilot.CARETAKER)["incidents"], [])
        self.send("explicit-help", "Please call me now.")
        visible = self.request("GET", "/home/incidents", pilot.CARETAKER)["incidents"]
        self.assertEqual([incident["origin"] for incident in visible], ["requested"])
