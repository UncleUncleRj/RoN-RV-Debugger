import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import

import windows  # noqa: E402


def rec(cls, name='', text='', center=(10, 10), disabled=False):
    return {'class': cls, 'name': name, 'text': text, 'caption': '', 'center': center, 'disabled': disabled}


class FindTest(unittest.TestCase):
    def setUp(self):
        self.recs = [rec('StringBox'), rec('Button', text='Cancel'), rec('Button', text='OK'),
                     rec('IFaceButton', 'QUIT_CTW', 'Continue to Strategic Map')]

    def test_by_text_name_and_number(self):
        self.assertEqual(windows.find(self.recs, 'ok')['text'], 'OK')               # exact text, any case
        self.assertEqual(windows.find(self.recs, 'QUIT_CTW')['name'], 'QUIT_CTW')   # the XML name
        self.assertEqual(windows.find(self.recs, 'strategic')['name'], 'QUIT_CTW')  # part of the text
        self.assertEqual(windows.find(self.recs, '1')['text'], 'Cancel')            # number in the list

    def test_no_match_names_the_buttons(self):
        with self.assertRaises(ValueError) as e:
            windows.find(self.recs, 'begin')
        self.assertIn("'OK'", str(e.exception))

    def test_clickable(self):
        self.assertTrue(windows.clickable('IFaceButton'))
        self.assertFalse(windows.clickable('StringBox'))


class RectOfTest(unittest.TestCase):
    """The minimap's place on screen comes from its window: RON Revived moves it to the top right."""

    def test_rect_of_class(self):
        recs = [dict(rec('IFaceButton'), screen=(0, 0, 10, 10)),
                dict(rec('IFaceMiniMap'), screen=(1580, 0, 1920, 250))]
        self.assertEqual(windows.rect_of(recs, 'IFaceMiniMap'), (1580, 0, 340, 250))
        self.assertIsNone(windows.rect_of(recs, 'WorldMap'))

    def test_empty_rect_is_skipped(self):
        recs = [dict(rec('IFaceMiniMap'), screen=(5, 5, 5, 5)), dict(rec('IFaceMiniMap'), screen=(1, 2, 31, 42))]
        self.assertEqual(windows.rect_of(recs, 'IFaceMiniMap'), (1, 2, 30, 40))


if __name__ == '__main__':
    unittest.main()
