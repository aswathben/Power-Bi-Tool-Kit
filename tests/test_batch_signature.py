import io
import unittest

from src.utils import batch_signature


def upload(data, name="Sales.pbix"):
    file = io.BytesIO(data)
    file.name = name
    return file


class BatchSignatureTests(unittest.TestCase):
    def test_same_name_same_size_new_contents(self):
        original = batch_signature([upload(b"old")])
        self.assertNotEqual(original, batch_signature([upload(b"new")]))
        self.assertEqual(original, batch_signature([upload(b"old")]))

    def test_position_and_batch_membership(self):
        a, b = upload(b"data"), upload(b"data", "Other.pbix")
        original = batch_signature([a, b])
        a.seek(2)
        self.assertEqual(original, batch_signature([a, b]))
        self.assertEqual(a.tell(), 2)
        for files in ([], [a], [b, a], [a, b, b]):
            self.assertNotEqual(original, batch_signature(files))
