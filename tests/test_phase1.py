import unittest

from factorymind import db, seed, simulator


class Phase1Test(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        seed.seed(self.conn)

    def tearDown(self):
        self.conn.close()

    def count(self, table):
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_seed_twice_adds_nothing(self):
        before = [self.count(t) for t in ("products", "rooms", "batches")]
        seed.seed(self.conn)
        self.assertEqual(before, [self.count(t) for t in ("products", "rooms", "batches")])

    def test_setpoints_are_inside_the_product_range(self):
        outside = self.conn.execute(
            "SELECT * FROM rooms r JOIN products p ON p.name = r.product"
            " WHERE r.setpoint_c NOT BETWEEN p.temp_min_c AND p.temp_max_c"
        ).fetchall()
        self.assertEqual(outside, [])

    def test_batch_ids_are_unique_and_numbered(self):
        ts = "2030-01-01T08:00:00+00:00"
        ids = [db.add_batch(self.conn, "tomato", 10, "good", ts) for _ in range(2)]
        self.assertEqual(ids, ["FM-20300101-001", "FM-20300101-002"])

    def test_bad_produce_cannot_be_stored(self):
        batch = db.add_batch(self.conn, "tomato", 10, "bad")
        with self.assertRaises(ValueError):
            db.store_batch(self.conn, batch, "R1")

    def test_wrong_room_is_refused(self):
        batch = db.add_batch(self.conn, "banana", 10, "good")
        with self.assertRaises(ValueError):
            db.store_batch(self.conn, batch, "R1")

    def test_oldest_stock_comes_first(self):
        ages = [b["received_at"] for b in db.fifo_stock(self.conn, "tomato")]
        self.assertEqual(len(ages), 2)
        self.assertEqual(ages, sorted(ages))

    def test_backfill_writes_one_reading_per_room_per_step(self):
        written = simulator.backfill(self.conn, hours=2, every_min=5, seed=1)
        self.assertEqual(written, 24 * self.count("rooms"))
        self.assertEqual(self.count("readings"), written)

    def test_fault_warms_only_that_room(self):
        simulator.backfill(self.conn, hours=4, fault="R1", seed=1)
        rise = {
            r["room_id"]: r["temp_c"] - r["setpoint_c"]
            for r in self.conn.execute(
                "SELECT room_id, temp_c, setpoint_c FROM readings JOIN rooms USING (room_id)"
                " WHERE ts = (SELECT MAX(ts) FROM readings)"
            )
        }
        self.assertGreater(rise.pop("R1"), 5)
        self.assertTrue(all(abs(v) < 4 for v in rise.values()), rise)


if __name__ == "__main__":
    unittest.main()
