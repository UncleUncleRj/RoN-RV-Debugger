import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import codeapi  # noqa: E402
import codedeps  # noqa: E402
import routines  # noqa: E402
import sandbox  # noqa: E402
from daemon import Daemon  # noqa: E402
from test_daemon import P, S  # noqa: E402

HAVE_V8 = codedeps.status()[0]


class StoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        self.store = routines.Store(self.folder)

    def test_save_get_list_remove(self):
        self.store.save('dbl', 'return args.n * 2\r\n// é', 'doubles\nn')
        got = self.store.get('dbl')
        self.assertEqual((got['name'], got['description'], got['code']), ('dbl', 'doubles n', 'return args.n * 2\r\n// é'))
        self.assertRegex(got['saved'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.store.save('abc', 'return 1')
        self.assertEqual([r['name'] for r in self.store.list()], ['abc', 'dbl'])
        self.assertNotIn('code', self.store.list()[0])
        index = (self.folder / 'routines' / 'index.toon').read_text(encoding='utf-8')
        self.assertIn('dbl', index)
        self.assertTrue(self.store.remove('dbl'))
        self.assertFalse(self.store.remove('dbl'))
        self.assertEqual([r['name'] for r in self.store.list()], ['abc'])
        with self.assertRaises(KeyError):
            self.store.get('dbl')

    def test_bad_name_refused(self):
        for bad in ('', 'A', '-x', '_x', 'a b', '../x', 'a' * 49, None, 3):
            with self.assertRaises(ValueError, msg=repr(bad)):
                self.store.save(bad, 'return 1')
        self.store.save('a' * 48, 'return 1')
        self.assertEqual(list((self.folder / 'routines').glob('*..*')), [])

    def test_write_is_atomic(self):
        self.store.save('keep', 'return 1')
        with mock.patch('routines.os.replace', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                self.store.save('keep', 'return 2')
        self.assertEqual(self.store.get('keep')['code'], 'return 1')
        self.assertEqual(sorted(p.name for p in (self.folder / 'routines').glob('*.tmp')), [])

    def test_notes_round_trip(self):
        self.assertIsNone(self.store.note_get('plan'))
        value = {'a': [1, 2.5, None, True], 'b': 'é'}
        self.store.note_set('plan', value)
        self.store.note_set('other', 'x')
        self.assertEqual(self.store.note_get('plan'), value)
        self.assertEqual(routines.Store(self.folder).note_get('other'), 'x')

    def test_notes_refuse_non_json(self):
        for bad in (object(), {1, 2}, float('nan')):
            with self.assertRaises(ValueError):
                self.store.note_set('k', bad)
        with self.assertRaises(ValueError):
            self.store.note_set('', 1)
        self.assertFalse((self.folder / 'notes.json').exists())


class ApiDeclarationsTest(unittest.TestCase):
    def test_reference_shows_memory(self):
        ref = codeapi.reference()
        for want in ('declare namespace memory', 'function run(', 'function set('):
            self.assertIn(want, ref)
        self.assertIn('const memory', codeapi.prelude_js())


class MemoryCallsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.d = Daemon(sym=S, types=P)
        self.d.memory = routines.Store(self._tmp.name)

    def call(self, path, args):
        return self.d.api_call(path, args)

    def test_calls_round_trip(self):
        self.assertEqual(self.call('memory.routines.save', {'name': 'x', 'code': 'return 1', 'description': 'd'})['v']['name'], 'x')
        self.assertEqual(self.call('memory.routines.get', {'name': 'x'})['v']['code'], 'return 1')
        self.assertEqual(self.call('memory.routines.list', {})['v'][0]['description'], 'd')
        self.assertEqual(self.call('memory.notes.set', {'key': 'k', 'value': [1]}), {'v': None})
        self.assertEqual(self.call('memory.notes.get', {'key': 'k'}), {'v': [1]})
        self.assertEqual(self.call('memory.routines.remove', {'name': 'x'}), {'v': True})

    def test_bad_arguments_are_errors(self):
        cases = [('memory.routines.save', {'name': 'x'}), ('memory.routines.save', {'name': 'x', 'code': 3}),
                 ('memory.routines.save', {'name': 'X', 'code': 'a'}), ('memory.routines.save', 'x'),
                 ('memory.routines.save', {'name': 'x', 'code': 'a', 'bogus': 1}),
                 ('memory.routines.get', {'name': 'nope'}), ('memory.routines.get', {}),
                 ('memory.routines.remove', {'name': 5}), ('memory.notes.set', {'key': 'k'}),
                 ('memory.notes.set', {'key': 'k', 'value': {1, 2}}), ('memory.notes.get', {'key': 7})]
        for path, args in cases:
            r = self.call(path, args)
            self.assertEqual(list(r), ['e'], (path, args, r))
            self.assertTrue(r['e'])


@unittest.skipUnless(HAVE_V8, 'mini-racer or the TypeScript compiler is missing')
class RoutineRunTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.d = Daemon(sym=S, types=P)
        self.d.memory = routines.Store(self._tmp.name)

    def tearDown(self):
        end = time.time() + 10
        while sandbox.pending() and time.time() < end:
            time.sleep(0.05)

    def test_run_routine_in_program(self):
        self.d.memory.save('dbl', 'return args.n * 2')
        data = self.d.op_run_code('return await memory.routines.run({name:"dbl", args:{n:4}})')
        self.assertEqual((data['value'], data['error']), (8, None))

    def test_program_saves_then_runs(self):
        data = self.d.op_run_code(
            'await memory.routines.save({name:"hi", code:"await sleep(1); return `hi ${args.who}`"});'
            'return await memory.routines.run({name:"hi", args:{who:"you"}})')
        self.assertEqual((data['value'], data['error']), ('hi you', None))

    def test_routine_loops_are_guarded(self):
        self.d.memory.save('spin', 'while (true) {}')
        data = self.d.op_run_code('return await memory.routines.run({name:"spin"})', timeout_ms=500)
        self.assertTrue(any('limit' in line for line in data['lines']), data['lines'])

    def test_routine_with_reserved_name_refused(self):
        self.d.memory.save('bad', 'return __guard')
        data = self.d.op_run_code('return await memory.routines.run({name:"bad"})')
        self.assertIn('reserved', data['error'])

    def test_missing_routine_is_api_error(self):
        data = self.d.op_run_code('try { await memory.routines.run({name:"nope"}) } catch (e) { return e.name }')
        self.assertEqual(data['value'], 'ApiError')

    def test_routine_cannot_use_dynamic_code(self):
        self.d.memory.save('ev', 'return (async () => {}).constructor("return 1")()')
        data = self.d.op_run_code('return await memory.routines.run({name:"ev"})')
        self.assertIn('dynamic code', data['error'])


if __name__ == '__main__':
    unittest.main()
