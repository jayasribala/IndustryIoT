import unittest

from factorymind import db, seed, sorter


class SorterTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        seed.seed(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_result_is_recorded_once_with_machine_weights(self):
        result = sorter.submit(self.conn, {"product": "onion", "good": 410, "moderate": 60, "bad": 30})
        order = {"product": "onion", "received_on": "2026-01-15", "sorter_id": result["id"]}
        made = sorter.record(self.conn, order)
        self.assertEqual(sum(m["kg"] for m in made), 500)
        self.assertLessEqual(max(m["kg"] for m in made if m["grade"] != "bad"), 50)
        with self.assertRaises(ValueError):
            sorter.record(self.conn, order)

    def test_bad_input_is_refused(self):
        for data in ({"product": "rock", "good": 1}, {"product": "onion"},
                     {"product": "onion", "good": -5}, {"product": "onion", "good": "nan"}):
            with self.assertRaises(ValueError):
                sorter.submit(self.conn, data)


if __name__ == "__main__":
    unittest.main()
