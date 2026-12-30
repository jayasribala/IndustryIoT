import json
import unittest
from types import SimpleNamespace

from factorymind import db, seed, vision

PHOTO = "data:image/jpeg;base64,/9j/AAAA"


class FakeClient:
    """Stands in for the API, so tests cost nothing."""

    def __init__(self, stop="end_turn", **answer):
        self.answer = {"product": "tomato", "good_percent": 70, "moderate_percent": 20,
                       "bad_percent": 10, "confidence": "high", "notes": "ok", **answer}
        self.stop = stop
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.request = request
        text = SimpleNamespace(type="text", text=json.dumps(self.answer))
        return SimpleNamespace(stop_reason=self.stop, content=[text])


class VisionTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        seed.seed(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_answer_is_returned_and_products_are_listed(self):
        client = FakeClient()
        self.assertEqual(vision.analyze(self.conn, [PHOTO], client)["product"], "tomato")
        schema = client.request["output_config"]["format"]["schema"]
        self.assertIn("coriander", schema["properties"]["product"]["enum"])
        self.assertEqual(client.request["model"], "claude-opus-5-6")

    def test_unusable_answers_are_refused(self):
        for client in (FakeClient(stop="refusal"), FakeClient(good_percent=200)):
            with self.assertRaises(ValueError):
                vision.analyze(self.conn, [PHOTO], client)

    def test_package_condition(self):
        client = FakeClient(condition="damaged")
        self.assertEqual(vision.analyze_package(PHOTO, client)["condition"], "damaged")

    def test_only_pictures_are_sent(self):
        for images in ([], ["data:text/plain;base64,aGk="], [PHOTO] * 5):
            with self.assertRaises(ValueError):
                vision.analyze(self.conn, images, FakeClient())


if __name__ == "__main__":
    unittest.main()
