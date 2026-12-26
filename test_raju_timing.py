import sqlite3
import unittest
from datetime import datetime

from raju_timing import open_question_reply, quiet_now, timing


class TimingTest(unittest.TestCase):
    def test_midnight_after_a_short_exchange(self):
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE messages(id INTEGER, phone TEXT, sender TEXT, created TEXT)")
            db.executemany("INSERT INTO messages VALUES(?,?,?,?)", [
                (1, "p", "you", "2026-12-27T00:27:00+05:30"),
                (2, "p", "raju", "2026-12-27T00:28:00+05:30")])
            moment = datetime.fromisoformat("2026-12-27T00:37:00+05:30")
            context = timing(db, "p", moment, {}, {"id": 3, "created": moment.isoformat()})
            self.assertEqual(context["minutes_since_previous_turn"], 9)
            self.assertEqual(context["minutes_since_previous_parent"], 10)
            self.assertFalse(context["fresh_check_in"])
            self.assertIsNotNone(open_question_reply("abhi kya karun?", context, True))
            later = moment.replace(hour=12)
            context = timing(db, "p", later, {}, {"id": 3, "created": later.isoformat()})
            self.assertTrue(context["fresh_check_in"])
            self.assertFalse(context["quiet_now"])
            self.assertTrue(quiet_now(later, {"quiet_start": "12:00", "quiet_end": "13:00"}))
