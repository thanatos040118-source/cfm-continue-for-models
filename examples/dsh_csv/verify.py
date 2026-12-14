"""Public checks. Run with python -B -X utf8 verify.py."""
from importer import read_contacts
import unittest


class Contacts(unittest.TestCase):
    def test_legacy(self):
        self.assertEqual(read_contacts("id,name\n001,Lin\n"), [("001","Lin")])

    def test_modern(self):
        self.assertEqual(read_contacts("display_name,contact_id\nLuo,7\n"), [("7","Luo")])

    def test_quoted(self):
        self.assertEqual(read_contacts('\ufeffid,name\r\nA01,"Lee, Mei"\r\n'), [("A01","Lee, Mei")])

    def test_no_data(self):
        self.assertEqual(read_contacts("id,name\n"), [])

    def test_bad_headers(self):
        for text in ("id,other\n1,X\n", "id,name,name\n1,X,Y\n", "id,display_name\n1,A\n", ""):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    read_contacts(text)


if __name__=="__main__":
    unittest.main(verbosity=2)
