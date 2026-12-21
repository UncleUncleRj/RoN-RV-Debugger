"""TOON encoder and the result cap that Code Mode sends back to the agent."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  (fixes the state folders before any engine module)
import resultcap  # noqa: E402
import toon  # noqa: E402


class ToonTests(unittest.TestCase):
    def test_tabular_rows(self):
        value = {'units': [{'id': 1, 'type': 'Hoplite', 'hp': 0.5}, {'id': 2, 'type': 'Citizen', 'hp': 1}]}
        self.assertEqual(toon.encode(value), 'units[2]{id,type,hp}:\n  1,Hoplite,0.5\n  2,Citizen,1')

    def test_primitive_array_and_nesting(self):
        self.assertEqual(toon.encode({'me': {'age': 3, 'cities': [1, 2]}}), 'me:\n  age: 3\n  cities[2]: 1,2')

    def test_quoting(self):
        value = {'a': 'x, y', 'b': '12', 'c': '', 'd': 'plain', 'e': None, 'f': True}
        self.assertEqual(toon.encode(value), 'a: "x, y"\nb: "12"\nc: ""\nd: plain\ne: null\nf: true')

    def test_mixed_array(self):
        self.assertEqual(toon.encode([1, {'a': 1}]), '[2]:\n  - 1\n  - a: 1')

    def test_floats_are_plain_decimals(self):
        self.assertEqual(toon.encode({'a': 1.0, 'b': 1e21, 'c': float('nan'), 'd': -0.0}),
                         'a: 1\nb: 1000000000000000000000\nc: null\nd: 0')

    def test_nested_array_in_row_falls_back_to_list(self):
        value = {'rows': [{'id': 1, 'xs': [1, 2]}, {'id': 2, 'xs': [3]}]}
        self.assertEqual(toon.encode(value), 'rows[2]:\n  - id: 1\n    xs[2]: 1,2\n  - id: 2\n    xs[1]: 3')

    def test_differing_keys_fall_back_to_list(self):
        self.assertEqual(toon.encode({'r': [{'a': 1}, {'b': 2}]}), 'r[2]:\n  - a: 1\n  - b: 2')

    def test_keys_and_empties(self):
        self.assertEqual(toon.encode({1: 'x', 'a b': [], 'o': {}}), '"1": x\n"a b"[0]:\no:')

    def test_array_of_arrays(self):
        self.assertEqual(toon.encode({'m': [[1, 2], [3]]}), 'm[2]:\n  - [2]: 1,2\n  - [1]: 3')

    def test_top_level_primitive_and_tabular(self):
        self.assertEqual(toon.encode(5), '5')
        self.assertEqual(toon.encode([{'a': 1}, {'a': 2}]), '[2]{a}:\n  1\n  2')

    def test_string_escapes(self):
        self.assertEqual(toon.encode({'s': 'a\nb', 't': ' pad', 'u': '-x', 'v': 'true'}),
                         's: "a\\nb"\nt: " pad"\nu: "-x"\nv: "true"')


class CapTests(unittest.TestCase):
    def test_cap_short_is_unchanged(self):
        self.assertEqual(resultcap.cap('a: 1', ['hi']), 'a: 1\n\nlog:\nhi')

    def test_cap_without_logs_has_no_log_block(self):
        self.assertEqual(resultcap.cap('a: 1', []), 'a: 1')

    def test_cap_cuts_value_and_logs(self):
        value = 'v' * 50000
        logs = ['line %d' % i for i in range(2000)]
        out = resultcap.cap(value, logs)
        self.assertLessEqual(len(out), 12000)
        self.assertTrue(out.startswith('vvvv'))
        log_part = out.split('\n\nlog:\n', 1)[1].rsplit('\n', 1)[0]
        self.assertLessEqual(len(log_part), 3000)
        last = out.rsplit('\n', 1)[1]
        self.assertIn('cut: the result was 50000 characters', last)
        self.assertIn('return less', last)


if __name__ == '__main__':
    unittest.main()
