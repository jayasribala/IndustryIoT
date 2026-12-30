import random
import unittest

from factorymind import chat, db, operations as ops, qr, seed, simulator


class Fixed(random.Random):
    """A tracker log with no knock."""

    def random(self):
        return 0.9


class ModulesTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        seed.seed(self.conn)

    def tearDown(self):
        self.conn.close()

    def receive(self, product="tomato", grade="good"):
        return ops.receive(self.conn, product, 100, grade, rng=Fixed())

    def test_full_journey(self):
        batch = self.receive("potato")
        self.assertEqual(ops.check_package(self.conn, batch, "good")["verdict"], "good")
        self.assertEqual(ops.store(self.conn, batch), "R5")
        sent = ops.dispatch(self.conn, "potato", "Dubai", "TN-01", 48, 100)
        self.assertEqual(sent, [{"batch_id": batch, "kg": 100}])
        self.assertIn("Dubai", chat.answer(self.conn, f"delivery of {batch}"))

    def test_unchecked_and_bad_batches_are_not_stored(self):
        for batch in (self.receive(), self.receive(grade="bad")):
            with self.assertRaises(ValueError):
                ops.store(self.conn, batch)

    def test_damaged_then_repacked(self):
        batch = self.receive()
        self.assertEqual(ops.check_package(self.conn, batch, "damaged")["verdict"], "damaged")
        with self.assertRaises(ValueError):
            ops.store(self.conn, batch)
        ops.resolve_damaged(self.conn, batch, "repack")
        self.assertEqual(ops.check_package(self.conn, batch, "good")["verdict"], "good")
        self.assertEqual(ops.snapshot(self.conn)["alerts"], [])

    def test_hard_shock_is_damaged(self):
        batch = self.receive()
        self.conn.execute("UPDATE tracker SET max_shock_g = 3.5 WHERE batch_id = ?", (batch,))
        self.assertEqual(ops.check_package(self.conn, batch, "good")["verdict"], "damaged")

    def test_sensors_alone_can_fail_but_never_pass(self):
        batch = self.receive("spinach")
        with self.assertRaises(ValueError):
            ops.check_package(self.conn, batch, "not checked")
        self.conn.execute("UPDATE tracker SET max_temp_c = 15 WHERE batch_id = ?", (batch,))
        result = ops.check_package(self.conn, batch, "not checked")
        self.assertEqual(result["verdict"], "damaged")
        self.assertIn("temperature", result["reason"])
        ops.resolve_damaged(self.conn, batch, "repack")
        self.assertEqual(ops.check_package(self.conn, batch, "good")["verdict"], "good")

    def test_dispatch_takes_soonest_use_by_and_splits(self):
        sent = ops.dispatch(self.conn, "tomato", "Dubai", "TN-01", 48, 600)
        self.assertEqual([s["kg"] for s in sent], [500, 100])
        self.assertEqual(sum(b["quantity_kg"] for b in db.fifo_stock(self.conn, "tomato")), 220)
        with self.assertRaises(ValueError):
            ops.dispatch(self.conn, "tomato", "Dubai", "TN-01", 48, 221)

    def test_expired_stock_is_not_sent(self):
        self.conn.execute("UPDATE batches SET received_at = '2020-01-01T00:00:00+00:00'")
        with self.assertRaises(ValueError):
            ops.dispatch(self.conn, "banana", "Dubai", "TN-01", 48, 1)

    def test_waits_for_approval_before_storing(self):
        ops.assign_room(self.conn, "R5", "carrot")
        batch = self.receive("carrot")
        ops.check_package(self.conn, batch, "good")
        ops.auto_store(self.conn)
        room = lambda: self.conn.execute(
            "SELECT room_id FROM batches WHERE batch_id = ?", (batch,)).fetchone()[0]
        self.assertIsNone(room())
        ops.decide_proposal(self.conn, ops.snapshot(self.conn)["proposals"][0]["id"], True)
        ops.auto_store(self.conn)
        self.assertEqual(room(), "R5")

    def test_setpoint_waits_for_approval(self):
        setpoint = lambda: self.conn.execute(
            "SELECT setpoint_c FROM rooms WHERE room_id = 'R5'").fetchone()[0]
        before = setpoint()
        ops.assign_room(self.conn, "R5", "carrot")
        self.assertEqual(setpoint(), before)
        ops.decide_proposal(self.conn, ops.snapshot(self.conn)["proposals"][0]["id"], True)
        self.assertEqual(setpoint(), 1)

    def test_room_with_stock_cannot_change(self):
        with self.assertRaises(ValueError):
            ops.assign_room(self.conn, "R1", "onion")

    def test_warm_room_raises_one_alert(self):
        simulator.backfill(self.conn, hours=4, fault="R1", seed=1)
        ops.check_alerts(self.conn)
        ops.check_alerts(self.conn)
        found = [a for a in ops.snapshot(self.conn)["alerts"]
                 if a["subject"] == "R1" and a["kind"] == "temperature"]
        self.assertEqual(len(found), 1)

    def test_lot_is_split_by_grade(self):
        made = ops.receive_lot(self.conn, "tomato", "2026-01-15",
                               {"good": 70, "moderate": 20, "bad": 10}, rng=Fixed())
        self.assertEqual([m["grade"] for m in made], ["good", "moderate", "bad"])
        self.assertTrue(made[0]["batch_id"].startswith("FM-20260115-"))
        ops.check_package(self.conn, made[1]["batch_id"], "good")
        self.assertEqual(ops.store(self.conn, made[1]["batch_id"]), "R1")
        with self.assertRaises(ValueError):
            ops.check_package(self.conn, made[2]["batch_id"], "good")

    def test_old_database_gains_the_moderate_grade(self):
        import tempfile, pathlib
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "old.db"
            old = db.sqlite3.connect(path)
            old.executescript(db.SCHEMA.replace("'good', 'moderate', 'bad'", "'good', 'bad'"))
            old.close()
            conn = db.connect(path)
            seed.seed(conn)
            ops.receive(conn, "tomato", 5, "moderate", rng=Fixed())
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            conn.close()

    def test_chat(self):
        self.assertIn("820 kg in room R1", chat.answer(self.conn, "Where are the tomatoes?"))
        self.assertIn("banana", chat.answer(self.conn, "tell me about room 2"))
        self.assertEqual(chat.answer(self.conn, "room R99"), "Not found.")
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
