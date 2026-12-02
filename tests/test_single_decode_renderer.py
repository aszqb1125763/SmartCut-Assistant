# -*- coding: utf-8 -*-
from __future__ import annotations

import copy
import json
import subprocess
import os
import tempfile
import unittest

import autocut


class SingleDecodeRendererTest(unittest.TestCase):
    def render_conf(self):
        conf = copy.deepcopy(autocut.DEFAULT_CONF["render"])
        conf.update({
            "encoder": "x264", "scale": "320:-2", "mix_tracks": True,
            "export_stems": True, "seam_tone_tail_db": 0.0,
        })
        return conf

    def command(self, pieces, folder, tracks=(0, 1)):
        source = os.path.join(folder, "source.mp4")
        output = os.path.join(folder, "output.mp4")
        graph = os.path.join(folder, "timeline_filter.txt")
        stems = [os.path.join(folder, "track_%d.wav" % track)
                 for track in tracks]
        command, duration = autocut._single_timeline_cmd(
            "ffmpeg", source, pieces, output, self.render_conf(), 30,
            "320:-2", tracks=list(tracks), output_size=(320, 180),
            stem_outputs=stems, filter_script_path=graph)
        return source, output, graph, stems, command, duration

    def test_default_hard_cut_uses_one_source_input(self):
        with tempfile.TemporaryDirectory() as folder:
            source, _output, graph, stems, command, duration = self.command(
                [("trim", 0.0, 1.0), ("trim", 2.0, 3.5)], folder)
            self.assertEqual(1, command.count(source))
            self.assertEqual(1, sum(
                command[index + 1] == source
                for index, value in enumerate(command[:-1]) if value == "-i"))
            self.assertTrue(any(option in command for option in (
                "-/filter_complex", "-filter_complex_script")))
            self.assertNotIn("-filter_complex", command)
            self.assertEqual(2.5, duration)
            self.assertTrue(all(path in command for path in stems))
            with open(graph, encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("select=", text)
            self.assertIn("aselect=", text)

    def test_two_hundred_pieces_keep_graph_out_of_windows_argv(self):
        pieces = [("trim", index * 0.2, index * 0.2 + 0.1)
                  for index in range(200)]
        with tempfile.TemporaryDirectory() as folder:
            source, _output, graph, _stems, command, _duration = self.command(
                pieces, folder, tracks=(0,))
            self.assertEqual(1, command.count(source))
            self.assertLess(sum(len(value) + 1 for value in command), 4096)
            # The graph lives in a file; optimization may also make it smaller.
            self.assertGreater(os.path.getsize(graph), 4096)

    def test_unordered_overlapping_and_very_large_plans_use_segment_renderer(self):
        for spans in (((1, 2), (0, 1)), ((0, 2), (1, 3)), ((0, 2), (0, 2)),
                      ((1, float("inf")),), tuple((n, n + 1) for n in range(257))):
            with self.subTest(spans=spans[:3]):
                self.assertFalse(autocut._single_decode_eligibility(
                    [("trim", a, b) for a, b in spans])[0])

    def test_chapter_uses_local_silence_and_piece_concat(self):
        pieces = [
            ("trim", 0.0, 1.0, "out", 0.2, 0.1, 0.0, 0.0),
            ("chapter", 0.4),
            ("trim", 2.0, 3.0, "in", 0.2, 0.1, 0.0, 0.0),
        ]
        with tempfile.TemporaryDirectory() as folder:
            source, _output, graph, _stems, command, duration = self.command(
                pieces, folder)
            self.assertEqual(1, command.count(source))
            self.assertEqual(2.4, duration)
            with open(graph, encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("color=c=black", text)
            self.assertIn("anullsrc", text)
            self.assertIn("concat=n=3:v=1:a=0", text)
            self.assertIn("adelay=delays=48000S|48000S:all=1", text)
            self.assertIn("amix=inputs=3", text)
            self.assertNotIn("aselect=", text)

    def test_unmixed_chapter_emits_one_silent_stream_per_selected_track(self):
        conf = self.render_conf()
        conf["mix_tracks"] = False
        command, duration = autocut._piece_cmd(
            "ffmpeg", "source.mp4", ("chapter", 0.4), "chapter.mp4",
            conf, 30, "320:180", tracks=[1, 3])
        graph = command[command.index("-filter_complex") + 1]
        self.assertAlmostEqual(0.4, duration, places=6)
        self.assertIn("asplit=2[silent0][silent1]", graph)
        self.assertEqual(2, sum(
            1 for index, value in enumerate(command[:-1])
            if value == "-map" and command[index + 1] in ("[silent0]", "[silent1]")))

    def test_piece_concat_maps_video_and_every_selected_audio_stream(self):
        command = autocut._concat_piece_cmd(
            "ffmpeg", "concat.txt", "out.mp4")
        self.assertIn("0:v:0", command)
        self.assertIn("0:a?", command)

    def test_unverified_transitions_fail_closed_to_compatibility_renderer(self):
        for piece in (
            ("bridge", (1.0, 1.3), (2.0, 2.3), 0.2),
            ("audio_bridge", (1.0, 1.3), (2.0, 2.3), 0.2),
        ):
            pieces = [("trim", 0.0, 1.0), piece, ("trim", 3.2, 4.0)]
            eligible, reason = autocut._single_decode_eligibility(pieces)
            self.assertFalse(eligible)
            self.assertIn("未通过可听性验证", reason)
            with tempfile.TemporaryDirectory() as folder:
                source = os.path.join(folder, "source.mp4")
                with self.assertRaisesRegex(ValueError, "未通过可听性验证"):
                    autocut._single_timeline_cmd(
                        "ffmpeg", source, pieces,
                        os.path.join(folder, "output.mp4"),
                        self.render_conf(), 30, "320:-2", tracks=[0, 1],
                        output_size=(320, 180))

    def test_trim_and_chapter_remain_single_decode_eligible(self):
        pieces = [("trim", 0.0, 1.0), ("chapter", 0.4),
                  ("trim", 2.0, 3.0)]
        self.assertEqual((True, ""),
                         autocut._single_decode_eligibility(pieces))

    def test_audio_bridge_normalizes_each_crossfade_before_track_output(self):
        piece = ("audio_bridge", (1.0, 1.4), (2.0, 2.4), 0.2)
        expected = (
            "acrossfade=d=0.200:c1=qsin:c2=qsin,apad,atrim=0:0.400,"
            "aformat=sample_fmts=fltp:sample_rates=48000:"
            "channel_layouts=stereo")
        for mix_tracks in (False, True):
            with self.subTest(mix_tracks=mix_tracks):
                conf = self.render_conf()
                conf["mix_tracks"] = mix_tracks
                command, duration = autocut._piece_cmd(
                    "ffmpeg", "source.mp4", piece, "out.mp4", conf, 30,
                    "320:180", tracks=[0, 1])
                graph = command[command.index("-filter_complex") + 1]
                self.assertAlmostEqual(0.4, duration, places=6)
                self.assertEqual(2, graph.count(expected))
                if mix_tracks:
                    self.assertIn("amix=inputs=2", graph)
                else:
                    self.assertIn("-map", command)
                    self.assertIn("[a0]", graph)
                    self.assertIn("[a1]", graph)

    def test_free_clock_fails_closed_to_audited_compatibility_path(self):
        ok, reason = autocut._single_decode_eligibility(
            [("trim", 0.0, 1.0)], free_tracks=[1])
        self.assertFalse(ok)
        self.assertIn("自由音轨", reason)

    def test_global_fades_are_windowed_not_permanently_muting(self):
        rows, _duration = autocut._single_decode_rows([
            ("trim", 0.0, 1.0), ("trim", 2.0, 3.0)])
        audio = autocut._single_piece_effects(
            rows, {"seam_tone_tail_db": 0.0}, audio=True)
        self.assertTrue(any(value.startswith("volume=") for value in audio))
        self.assertFalse(any(value.startswith("afade=") for value in audio))


class RealTimelineRegressionTest(unittest.TestCase):
    """Exercise the actual filter parser, output clocks, selected frames and track order."""

    @classmethod
    def setUpClass(cls):
        from media_tools import resolve_tools, tool_version
        try:
            cls.tools = resolve_tools()
        except FileNotFoundError:
            if os.environ.get("SMARTCUT_REQUIRE_MEDIA_TEST") == "1":
                raise
            raise unittest.SkipTest("需要用户提供外部 FFmpeg 和 ffprobe")
        cls.version = tool_version(cls.tools)

    def command(self, args, *, stdin=None):
        proc = subprocess.run(args, input=stdin, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=90)
        self.assertEqual(0, proc.returncode,
                         f"FFmpeg {self.version}: {proc.stderr.decode('utf-8', 'replace')[-1800:]}")
        return proc.stdout

    def test_real_multi_cut_video_and_two_audio_tracks(self):
        import numpy as np
        width, height, fps = 64, 48, 32
        plane = width * height
        with tempfile.TemporaryDirectory(prefix="剪辑 回归 ") as folder:
            source = os.path.join(folder, "分轨原片.mkv")
            def frame(n):
                # Keep only the first half of each eight-frame block. A wrong
                # cut then exposes grey instead of the alternating dark/light.
                y = (48 if n // 8 % 2 == 0 else 188) if n % 8 < 4 else 118
                return bytes([y]) * plane + bytes([128]) * (plane // 2)
            self.command([
                self.tools.ffmpeg, "-v", "error", "-y", "-f", "rawvideo",
                "-pixel_format", "yuv420p", "-video_size", f"{width}x{height}",
                "-framerate", str(fps), "-i", "pipe:0",
                "-f", "lavfi", "-i", "sine=f=512:r=48000:d=50",
                "-f", "lavfi", "-i", "sine=f=1024:r=48000:d=50",
                "-map", "0:v", "-map", "1:a", "-map", "2:a",
                "-c:v", "ffv1", "-c:a", "pcm_s16le", "-shortest", source,
            ], stdin=b"".join(frame(n) for n in range(200 * 8)))
            for count in (2, 10, 50, 100, 200):
                with self.subTest(pieces=count, version=self.version):
                    target = os.path.join(folder, f"成片 {count}.mp4")
                    pieces = [("trim", n / 4, n / 4 + 1 / 8) for n in range(count)]
                    conf = {**autocut.DEFAULT_CONF["render"], "encoder": "x264",
                            "x264_preset": "ultrafast", "mix_tracks": False}
                    cmd, duration = autocut._single_timeline_cmd(
                        self.tools.ffmpeg, source, pieces, target, conf, fps, f"{width}:{height}",
                        tracks=[1, 0], output_size=(width, height),
                        filter_script_path=os.path.join(folder, "滤镜.txt"))
                    self.command(cmd)
                    probe = json.loads(self.command([
                        self.tools.ffprobe, "-v", "error", "-count_frames",
                        "-show_entries", "stream=codec_type,nb_read_frames,duration",
                        "-of", "json", target]))
                    video, high, low = probe["streams"]
                    self.assertEqual(["video", "audio", "audio"],
                                     [x["codec_type"] for x in (video, high, low)])
                    self.assertEqual(4 * count, int(video["nb_read_frames"]))
                    for stream in (video, high, low):
                        self.assertAlmostEqual(duration, float(stream["duration"]), delta=1 / fps)
                    raw = self.command([self.tools.ffmpeg, "-v", "error", "-i", target,
                                        "-map", "0:v:0", "-f", "rawvideo", "-pix_fmt",
                                        "yuv420p", "pipe:1"])
                    y = np.frombuffer(raw, np.uint8).reshape(-1, plane * 3 // 2)[:, :plane]
                    expected = np.repeat([48 if n % 2 == 0 else 188 for n in range(count)], 4)
                    np.testing.assert_allclose(y.mean(axis=1), expected, atol=5)
                    # The input has 512/1024 Hz tones. Reversing requested track
                    # order must swap the actual signal, not merely the stream tags.
                    for track, tone in enumerate((1024, 512)):
                        pcm = self.command([self.tools.ffmpeg, "-v", "error", "-i", target,
                                            "-map", f"0:a:{track}", "-ac", "1", "-ar", "8192",
                                            "-f", "f32le", "pipe:1"])
                        samples = np.frombuffer(pcm, "<f4")
                        self.assertGreater(float(np.mean(samples ** 2)), 1e-5)
                        freqs = np.fft.rfftfreq(samples.size, 1 / 8192)
                        peak = freqs[np.abs(np.fft.rfft(samples)).argmax()]
                        self.assertAlmostEqual(tone, peak, delta=8)


if __name__ == "__main__":
    unittest.main()
