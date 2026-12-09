import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import atlas  # noqa: E402

PAGE = ('<html><body><main><article>'
        '<h2 id="summary">Key findings</h2><ul><li>The flag gates drawing. '
        '<span id="ev-1a2b3c4d" class="ev ev-verified">Verified</span></li></ul>'
        '<h2 id="active">Drawing only while active</h2><p>is_active decides. '
        '<span class="ev ev-observed">Observed</span></p></article></main></body></html>')
FUNCS = ('<main><h2 id="reference">The functions</h2><table>'
         '<tr><td><code>population</code></td><td><code>int</code></td><td>int <a href="x">who</a></td>'
         '<td><code>0x009F0000</code></td></tr>'
         '<tr><td><code>num_players</code></td><td><code>int</code></td><td>&ndash;</td><td><code>0x009F1000</code></td></tr>'
         '</table></main>')
SITEMAP = ('<urlset><url><loc>https://riseofnations-dev.neocities.org/re/rendering.html</loc></url>'
           '<url><loc>https://riseofnations-dev.neocities.org/re/script-functions.html</loc></url>'
           '<url><loc>https://riseofnations-dev.neocities.org/index.html</loc></url></urlset>')


def fake_get(url, timeout=30):
    if url.endswith('sitemap.xml'):
        return SITEMAP
    if url.endswith('rendering.html'):
        return PAGE
    if url.endswith('script-functions.html'):
        return FUNCS
    raise AssertionError('unexpected ' + url)


def offline(url, timeout=30):
    raise OSError('offline')


class AtlasTest(unittest.TestCase):
    def test_built_page_badges(self):
        secs = atlas.parse_page('rendering.html', PAGE)
        self.assertEqual([s['anchor'] for s in secs], ['summary', 'active'])
        self.assertEqual(secs[0]['evidence'], ['verified'])      # id before class, as the site builds it
        self.assertEqual(secs[1]['evidence'], ['observed'])

    def test_functions_with_links_and_no_params(self):
        f = atlas.parse_functions(FUNCS)
        self.assertEqual(f['population']['params'], ['int who'])
        self.assertEqual(f['num_players']['params'], [])

    def test_fetch_online(self):
        d = atlas.fetch_online(get=fake_get)
        self.assertEqual(sorted({s['page'] for s in d['sections']}), ['rendering.html', 'script-functions.html'])
        self.assertIn('population', d['functions'])

    def test_cache_fresh_stale_and_offline(self):
        with tempfile.TemporaryDirectory() as t:
            cache = Path(t) / 'a.json'
            d = atlas.load_online(cache=cache, get=fake_get)
            self.assertTrue(cache.exists())
            # fresh: no fetch at all
            self.assertEqual(atlas.load_online(cache=cache, get=offline)['fetched'], d['fetched'])
            # stale and offline: the old copy rather than nothing
            old = json.loads(cache.read_text(encoding='utf-8'))
            old['fetched'] = time.time() - 3 * 86400
            cache.write_text(json.dumps(old), encoding='utf-8')
            self.assertIsNotNone(atlas.load_online(cache=cache, get=offline))
            # nothing cached and offline
            self.assertIsNone(atlas.load_online(cache=Path(t) / 'none.json', get=offline))

    def test_load_prefers_online_without_a_checkout(self):
        # app mode: RVDBG_ATLAS
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {'RVDBG_ATLAS': 'online'}), \
                mock.patch.object(atlas, 'ONLINE_CACHE', Path(t) / 'a.json'), \
                mock.patch.object(atlas, 'load_online',
                                  lambda get=None: atlas.fetch_online(get=fake_get)):
            a = atlas.AtlasIndex.load()
            self.assertTrue(a.source.startswith('online Atlas'))
            self.assertEqual(a.search('is_active', 1)[0].anchor, 'active')

    def test_offline_falls_back_to_bundled(self):
        with tempfile.TemporaryDirectory() as t:
            b = Path(t) / 'bundled.json'
            b.write_text(json.dumps(atlas.fetch_online(get=fake_get)), encoding='utf-8')
            # app mode: RVDBG_ATLAS
            with mock.patch.dict(os.environ, {'RVDBG_ATLAS': 'online'}), mock.patch.object(atlas, 'BUNDLED', b), \
                    mock.patch.object(atlas, 'load_online', lambda get=None: None):
                self.assertTrue(atlas.AtlasIndex.load().source.startswith('bundled index'))

    def test_eval_calls(self):
        self.assertEqual(atlas.eval_calls('num_players() + population(1)'), [('num_players', 0), ('population', 1)])
        self.assertEqual(atlas.eval_calls('f(1, g(2, 3), "a,b")'), [('f', 3), ('g', 2)])


if __name__ == '__main__':
    unittest.main()
