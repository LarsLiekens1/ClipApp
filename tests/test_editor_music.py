import io
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import app as clipapp
from tests.test_local_video import HAS_FFMPEG, make_video


def max_volume(path, start, length):
    """Hardste piek (dB) van een stuk audio, via FFmpeg volumedetect."""
    p = subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(length), "-i", str(path),
                        "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.search(r"max_volume: (-?[\d.]+|-inf) dB", p.stderr)
    return float("-inf") if not m or m.group(1) == "-inf" else float(m.group(1))


class MusicMixTests(unittest.TestCase):
    def test_filter_mixes_music_at_its_position_and_cuts_at_video_end(self):
        src = {"path": "song.mp3"}
        graph, inputs = clipapp.music_mix([(src, 5.0, 60.0, 2.5, 0.8)], 1, 10.0, 0.3)
        self.assertEqual(inputs, ["-ss", "5.000", "-t", "7.500", "-i", "song.mp3"])
        self.assertIn("[0:a]volume=0.300[a0]", graph)
        self.assertIn("volume=0.800", graph)
        self.assertIn("adelay=2500:all=1[m0]", graph)
        self.assertIn("[a0][m0]amix=inputs=2:duration=first", graph)

    def test_music_starting_after_the_video_is_ignored(self):
        graph, inputs = clipapp.music_mix([({"path": "x"}, 0, 5, 20, 1)], 1, 10.0, 0.5)
        self.assertEqual(inputs, [])
        self.assertEqual(graph, "[0:a]volume=0.500[aout]")


@unittest.skipUnless(HAS_FFMPEG, "FFmpeg is nodig voor deze test")
class EditorMusicExportTests(unittest.TestCase):
    def setUp(self):
        self.client = clipapp.app.test_client()
        self.tmp = Path(tempfile.mkdtemp())
        self.job = None

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        if self.job:
            shutil.rmtree(clipapp.WORK / self.job, ignore_errors=True)

    def upload(self, path):
        data = {"file": (io.BytesIO(path.read_bytes()), path.name)}
        if self.job:
            data["job"] = self.job
        r = self.client.post("/api/editor/upload", data=data, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.json)
        self.job = r.json["job"]
        return r.json["source"]

    def test_music_is_mixed_under_the_video(self):
        make_video(self.tmp / "video.mp4", seconds=4)
        song = self.tmp / "liedje.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                        "-i", "sine=frequency=880:duration=10", str(song)], check=True)
        video = self.upload(self.tmp / "video.mp4")
        music = self.upload(song)
        r = self.client.post("/api/editor/export", json={
            "job": self.job,
            "clips": [{"src": video["id"], "start": 0, "end": 4}],
            "music": [{"src": music["id"], "start": 0, "end": 10, "at": 2, "volume": 1}],
            "original_volume": 0,
        })
        self.assertEqual(r.status_code, 200, r.json)
        out = clipapp.WORK / self.job / r.json["name"]
        self.assertAlmostEqual(clipapp.duration_of(out), 4, delta=0.3)
        self.assertLess(max_volume(out, 0.2, 1.5), -50)      # origineel geluid op 0%, nog geen muziek
        self.assertGreater(max_volume(out, 2.5, 1.0), -30)   # muziek speelt (testtoon is ca. -18 dB)

    def test_validation(self):
        make_video(self.tmp / "video.mp4", seconds=2)
        video = self.upload(self.tmp / "video.mp4")
        base = {"job": self.job, "clips": [{"src": video["id"], "start": 0, "end": 2}]}
        r = self.client.post("/api/editor/export", json={**base, "music": [
            {"src": video["id"], "start": 0, "end": 2, "at": 0, "volume": 5}]})
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/editor/export", json={**base, "original_volume": 3})
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
