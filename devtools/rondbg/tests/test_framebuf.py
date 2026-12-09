import sys
import threading
import time
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from framebuf import (AUDIO_FIELDS, AUDIO_RING_FRAMES, AudioReader, AudioWriter, FrameReader, FrameWriter,  # noqa: E402
                      audio_error_text, error_text, HEADER_FIELDS)


def name():
    return 'Local\\rondbg-test-' + uuid.uuid4().hex


class FramebufTest(unittest.TestCase):
    def setUp(self):
        self.name = name()
        self.w = FrameWriter(self.name)
        self.r = FrameReader(name=self.name)

    def tearDown(self):
        self.r.close()
        self.w.close()

    def test_header_is_128_bytes(self):
        self.assertEqual(len(HEADER_FIELDS) * 4, 128)

    def test_roundtrip(self):
        self.w.write_jpeg(b'\xff\xd8abcd', 1280, 720, 77)
        f = self.r.latest(0.5)
        self.assertIsNotNone(f)
        self.assertEqual((f.width, f.height, f.game_frame, f.kind), (1280, 720, 77, 'jpeg'))
        self.assertEqual(f.data, b'\xff\xd8abcd')

    def test_latest_waits_for_a_newer_one(self):
        self.w.write_jpeg(b'one', 10, 10, 1)
        first = self.r.latest(0.5)
        self.assertIsNone(self.r.latest(0.05, after=first.seq))
        self.w.write_jpeg(b'two', 10, 10, 2)
        self.assertEqual(self.r.latest(0.5, after=first.seq).data, b'two')

    def test_torn_write_skipped(self):
        self.w.write_jpeg(b'good', 10, 10, 1)
        good = self.r.latest(0.5)
        self.w.begin()                            # writer stopped half way: seq odd
        self.assertIsNone(self.r.latest(0.05, after=good.seq))
        self.w.end()

    def test_frame_size_change(self):
        self.w.write_jpeg(b'a', 1280, 720, 1)
        self.w.write_jpeg(b'b', 800, 600, 2)
        f = self.r.latest(0.5)
        self.assertEqual((f.width, f.height, f.data), (800, 600, b'b'))

    def test_want_fields(self):
        self.r.want(True, 15, 80)
        h = self.r.header()
        self.assertEqual((h['wanted'], h['rate'], h['quality']), (1, 15, 80))
        self.r.want(False)
        self.assertEqual(self.r.header()['wanted'], 0)

    def test_png_request(self):
        def answer():
            for _ in range(100):
                req = self.w.header()['shot_req']
                if req:
                    self.w.write_png(b'\x89PNGxx', 640, 480, 9, req)
                    return
                time.sleep(0.01)
        t = threading.Thread(target=answer)
        t.start()
        f = self.r.request_png(2.0)
        t.join()
        self.assertEqual((f.kind, f.width, f.height, f.game_frame, f.data), ('png', 640, 480, 9, b'\x89PNGxx'))

    def test_a_shot_too_big_fails_alone(self):
        def answer():
            for _ in range(100):
                req = self.w.header()['shot_req']
                if req:
                    self.w.fail_png(req, 0x88982F71)
                    return
                time.sleep(0.01)
        t = threading.Thread(target=answer)
        t.start()
        with self.assertRaises(RuntimeError) as cm:
            self.r.request_png(2.0)
        t.join()
        self.assertIn('did not fit', str(cm.exception))
        self.assertIn('0x88982f71', str(cm.exception))
        self.assertIsNone(self.r.error())                  # the capture itself goes on

    def test_png_timeout_names_the_cause(self):
        with self.assertRaises(TimeoutError) as cm:
            self.r.request_png(0.1)
        self.assertIn('screenshot', str(cm.exception))

    def test_error_text(self):
        self.assertEqual(error_text(0, 0), None)
        self.assertIn('format', error_text(2, 24))
        self.assertIn('0x887a0005', error_text(3, 0x887A0005))


class AudiobufTest(unittest.TestCase):
    def setUp(self):
        self.name = name()
        self.w = AudioWriter(self.name, sample_rate=48000)
        self.r = AudioReader(name=self.name)

    def tearDown(self):
        self.r.close()
        self.w.close()

    def test_header_is_64_bytes(self):
        self.assertEqual(len(AUDIO_FIELDS) * 4, 64)
        self.assertTrue(self.r.ready())

    def test_pcm_roundtrip(self):
        pcm = b'\x10\x00\xf0\xff' * 600
        self.w.write_pcm(pcm)
        c = self.r.read_since(0)
        self.assertIsNotNone(c)
        self.assertEqual((c.end_pos, c.sample_rate, c.channels, c.data), (600, 48000, 2, pcm))
        self.assertIsNone(self.r.read_since(c.end_pos))

    def test_ring_wraparound(self):
        # Place the write cursor 10 frames before the end of the circular ring and cross the seam
        self.w.wpos = AUDIO_RING_FRAMES - 10
        self.w.put('write_lo', self.w.wpos)
        pcm = bytes((i & 0xFF) for i in range(24 * 4))
        self.w.write_pcm(pcm)
        c = self.r.read_since(AUDIO_RING_FRAMES - 10)
        self.assertIsNotNone(c)
        self.assertEqual(c.end_pos, AUDIO_RING_FRAMES + 14)
        self.assertEqual(c.data, pcm)

    def test_lagging_reader_snaps_near_live(self):
        # If a reader stalled by >250 ms (12,000 frames at 48 kHz), it jumps forward instead of playing stale audio
        self.w.write_pcm(b'\x01\x02\x03\x04' * 20000)
        c = self.r.read_since(0)
        self.assertIsNotNone(c)
        self.assertEqual(c.end_pos, 20000)
        self.assertLess(len(c.data) // 4, 4000)

    def test_torn_write_skipped(self):
        self.w.write_pcm(b'\x00\x00\x00\x00' * 500)
        self.w.begin()
        self.assertIsNone(self.r.read_since(0))
        self.w.end()
        self.assertEqual(self.r.read_since(0).end_pos, 500)

    def test_want_and_errors(self):
        self.r.want(True)
        self.assertEqual(self.w.header()['wanted'], 1)
        self.r.want(False)
        self.assertEqual(self.w.header()['wanted'], 0)
        self.assertIsNone(audio_error_text(1, 0))
        self.assertIn('no default', audio_error_text(2, 0))
        self.assertIn('0x80070005', audio_error_text(3, 0x80070005))


if __name__ == '__main__':
    unittest.main()
