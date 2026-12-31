import unittest
from datetime import date, timedelta

from factorymind import chat, db, operations as ops, qr, seed, simulator


class ModulesTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        seed.seed(self.conn, samples=False)

    def tearDown(self):
        self.conn.close()

    def receive(self, product="tomato", grade="good", kg=50):
        batch = ops.receive(self.conn, product, kg, grade)
        ops.allot(self.conn, batch, db.room_for(self.conn, product, grade))
        return batch

    def lot(self, product="tomato", days_ago=0, **kg):
        day = (date.today() - timedelta(days=days_ago)).isoformat()
        return ops.receive_lot(self.conn, product, day, kg)

    def stored(self, product="tomato", **kg):
        for pack in self.lot(product, **kg):
            if pack["room_id"] is None:
                ops.allot(self.conn, pack["batch_id"], db.room_for(self.conn, product, pack["grade"]))

    def row(self, batch):
        return self.conn.execute("SELECT * FROM batches WHERE batch_id = ?", (batch,)).fetchone()

    def test_packs_of_50_wait_for_a_room(self):
        made = self.lot("tomato", good=120, moderate=50, bad=7)
        self.assertEqual([m["kg"] for m in made], [50, 50, 20, 50, 7])
        self.assertEqual([m["room_id"] for m in made], [None] * 4 + ["GARBAGE"])
        self.assertEqual([m["days_left"] for m in made], [8, 8, 8, 3, None])
        with self.assertRaises(ValueError):
            self.receive(kg=51)

    def test_manual_room_and_move(self):
        batch = self.lot("tomato", good=40)[0]["batch_id"]
        self.assertEqual(db.stock(self.conn, "tomato"), [])  # not for dispatch until allotted
        for room in ("M2", "GARBAGE", "G9", None):
            with self.assertRaises(ValueError):
                ops.allot(self.conn, batch, room)
        ops.allot(self.conn, batch, "G5")  # any good room can be chosen by hand
        ops.allot(self.conn, batch, "G4")  # and changed later
        self.assertEqual(self.row(batch)["room_id"], "G4")

    def test_room_temperature_can_be_changed(self):
        self.stored("tomato", good=10)
        ops.set_temperature(self.conn, "G4", 5)
        room = self.conn.execute("SELECT * FROM rooms WHERE room_id = 'G4'").fetchone()
        self.assertEqual((room["setpoint_c"], room["temp_min_c"], room["temp_max_c"]), (5, 3.5, 6.5))
        self.assertIn("tomato is in G4 at 5 C, which does not suit it.", ops.notices(self.conn))
        for room_id, temp in (("G4", 40), ("G4", float("nan")), ("GARBAGE", 5)):
            with self.assertRaises(ValueError):
                ops.set_temperature(self.conn, room_id, temp)

    def test_waiting_pack_ages_without_a_room(self):
        batch = self.lot("tomato", good=10)[0]["batch_id"]
        ops.age_stock(self.conn, date.today() + timedelta(days=5))
        self.assertEqual((self.row(batch)["grade"], self.row(batch)["room_id"]), ("moderate", None))
        ops.age_stock(self.conn, date.today() + timedelta(days=8))
        self.assertEqual(self.row(batch)["discard_reason"], "expired")

    def test_order_is_within_tamil_nadu_and_all_or_nothing(self):
        self.stored("tomato", good=40)
        self.stored("onion", good=30)
        lines = [{"product": "tomato", "kg": 10}, {"product": "onion", "kg": 31}]
        with self.assertRaises(ValueError):
            ops.dispatch_order(self.conn, lines, "Madurai", "", "TN-01", 8)
        self.assertEqual(sum(b["quantity_kg"] for b in db.stock(self.conn, "tomato")), 40)
        lines[1]["kg"] = 30
        with self.assertRaises(ValueError):
            ops.dispatch_order(self.conn, lines, "Kerala", "", "TN-01", 8)
        sent = ops.dispatch_order(self.conn, lines, "Madurai", "Melur", "TN-01", 8)
        self.assertEqual([(s["product"], s["kg"]) for s in sent], [("tomato", 10), ("onion", 30)])
        self.assertEqual(self.row(sent[0]["batch_id"])["destination"], "Melur, Madurai, Tamil Nadu")

    def test_rooms_suit_their_products(self):
        counts = dict(self.conn.execute("SELECT kind, COUNT(*) FROM rooms GROUP BY kind"))
        self.assertEqual(counts, {"good": 5, "moderate": 3, "garbage": 1})
        self.assertEqual(self.conn.execute(
            "SELECT * FROM allocation a JOIN rooms r USING (room_id) JOIN products p ON p.name = a.product"
            " WHERE r.setpoint_c NOT BETWEEN p.temp_min_c AND p.temp_max_c").fetchall(), [])

    def test_good_moves_to_moderate_after_5_days_then_expires(self):
        batch = self.receive()
        start = date.today()
        ops.age_stock(self.conn, start + timedelta(days=4))
        self.assertEqual(self.row(batch)["grade"], "good")
        ops.age_stock(self.conn, start + timedelta(days=5))
        self.assertEqual((self.row(batch)["grade"], self.row(batch)["room_id"]), ("moderate", "M2"))
        self.assertIn("now moderate", ops.notices(self.conn)[0])
        ops.age_stock(self.conn, start + timedelta(days=8))
        self.assertEqual(self.row(batch)["room_id"], "GARBAGE")
        self.assertIn("expired", ops.notices(self.conn)[0])
        self.assertEqual(ops.empty_garbage(self.conn), 1)
        self.assertEqual(ops.notices(self.conn), [])

    def test_moderate_expires_after_3_days(self):
        batch = self.receive(grade="moderate")
        ops.age_stock(self.conn, date.today() + timedelta(days=2))
        self.assertEqual(self.row(batch)["room_id"], "M2")
        ops.age_stock(self.conn, date.today() + timedelta(days=3))
        self.assertEqual(self.row(batch)["discard_reason"], "expired")

    def test_moderate_is_dispatched_first_and_packs_split(self):
        good, moderate = self.receive(), self.receive(grade="moderate")
        sent = ops.dispatch(self.conn, "tomato", "Dubai", "TN-01", 48, 70)
        self.assertEqual([s["kg"] for s in sent], [50, 20])
        self.assertEqual(sent[0]["batch_id"], moderate)
        self.assertEqual(self.row(good)["quantity_kg"], 30)
        self.assertIn("Dubai", chat.answer(self.conn, f"delivery of {moderate}"))
        with self.assertRaises(ValueError):
            ops.dispatch(self.conn, "tomato", "Dubai", "TN-01", 48, 31)

    def test_warm_room_raises_one_alert(self):
        simulator.backfill(self.conn, hours=4, fault="G4", seed=1)
        ops.check_alerts(self.conn)
        ops.check_alerts(self.conn)
        found = [a for a in ops.snapshot(self.conn)["alerts"]
                 if a["subject"] == "G4" and a["kind"] == "temperature"]
        self.assertEqual(len(found), 1)

    def test_older_database_is_not_touched(self):
        import tempfile, pathlib
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "old.db"
            old = db.sqlite3.connect(path)
            old.execute("CREATE TABLE rooms (room_id TEXT, product TEXT)")
            old.close()
            with self.assertRaises(SystemExit):
                db.connect(path)

    def test_chat(self):
        self.stored("tomato", good=120, bad=5)
        self.assertIn("120 kg good in room G4", chat.answer(self.conn, "Where are the tomatoes?"))
        self.assertIn("banana", chat.answer(self.conn, "tell me about room G5"))
        self.assertIn("tomato: 5 kg", chat.answer(self.conn, "what is in the garbage"))
        self.assertEqual(chat.answer(self.conn, "room G9"), "Not found.")
        self.assertIn("No mango found", chat.answer(self.conn, "do we have mango"))
        self.assertTrue(chat.answer(self.conn, "hello").startswith("Not found."))

    def test_qr_codewords(self):
        words = qr.codewords("FM-20261230-001")
        self.assertEqual(len(words), 26)
        # A valid Reed-Solomon block evaluates to zero at each generator root.
        root = 1
        for _ in range(qr.EC_CODEWORDS):
            value = 0
            for word in words:
                value = qr._mul(value, root) ^ word
            self.assertEqual(value, 0)
            root = qr._mul(root, 2)
        self.assertEqual({len(row) for row in qr.matrix("FM-20261230-001")}, {21})


if __name__ == "__main__":
    unittest.main()
