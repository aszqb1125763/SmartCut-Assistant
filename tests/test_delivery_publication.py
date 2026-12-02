"""Crash-window and collision cases for video publication; no encoder needed."""
import os
from pathlib import Path
import tempfile
import unittest

from media_identity import source_identity
from workflow_delivery import _atomic_write_json, _recover_delivery, delivered_files_present, publish_video


class PublicationTests(unittest.TestCase):
    def test_existing_video_and_stems_survive_and_receipt_resumes_only_same_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kept = root / "edit.mp4"
            kept.write_bytes(b"original edit")
            scratch = root / "scratch"
            scratch.mkdir()
            candidate = scratch / "edit.mp4"
            candidate.write_bytes(b"reviewed render")
            stem = scratch / "voice.wav"
            stem.write_bytes(b"voice")
            receipt = str(root / "intent.json")
            info = {"stems": {"voice": str(stem)}}
            identity = source_identity(str(candidate), include_path=False)
            def record(target, stems):
                self.assertFalse(os.path.exists(target))
                _atomic_write_json(receipt, {"task_id": "t", "signature": "s",
                    "identity": identity, "payload": {"out": target, "info": {"stems": stems}}})
            out = publish_video(candidate, root, info, record)
            self.assertEqual(b"original edit", kept.read_bytes())
            self.assertEqual(out, _recover_delivery(receipt, "t", "s")["out"])
            self.assertIsNone(_recover_delivery(receipt, "t", "other-plan"))
            self.assertEqual(b"voice", Path(info["stems"]["voice"]).read_bytes())
            Path(info["stems"]["voice"]).write_bytes(b"")
            messages = []
            self.assertIsNone(_recover_delivery(receipt, "t", "s", messages.append))
            self.assertTrue(messages)
            Path(out).write_bytes(b"replaced by user")
            self.assertIsNone(_recover_delivery(receipt, "t", "s"))

    def test_deleted_sidecars_invalidate_only_their_stage_and_replaced_stem_invalidates_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video, stem, subs, report, qc = [root / name for name in (
                "edit.mp4", "voice.wav", "edit.srt", "edit.md", "review.json")]
            for path in (video, stem, subs, report, qc):
                path.write_bytes(b"original")
            shared = {"out": str(video), "delivery_identity": source_identity(str(video), include_path=False),
                      "stem_identities": {"voice": source_identity(str(stem), include_path=False)}}
            renderer = {"payload": dict(shared, info={"stems": {"voice": str(stem)}},
                                        rendered_output_qc_path=str(qc)), "metadata": {"artifact_type": "render"}}
            final = {"payload": dict(shared, stems={"voice": str(stem)}, report=str(report),
                                     subtitles=[str(subs)], rendered_review_report=str(qc)),
                     "metadata": {"artifact_type": "final"}}
            self.assertTrue(delivered_files_present("renderer", renderer))
            self.assertTrue(delivered_files_present("finalize", final))
            subs.unlink()
            self.assertTrue(delivered_files_present("renderer", renderer))
            self.assertFalse(delivered_files_present("finalize", final))
            subs.write_bytes(b"original")
            report.write_bytes(b"")
            self.assertFalse(delivered_files_present("finalize", final))
            report.write_bytes(b"original")
            qc.unlink()
            self.assertFalse(delivered_files_present("renderer", renderer))
            self.assertFalse(delivered_files_present("finalize", final))
            qc.write_bytes(b"original")
            stamp = stem.stat()
            stem.write_bytes(b"replaced")
            os.utime(stem, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            self.assertFalse(delivered_files_present("renderer", renderer))
            self.assertFalse(delivered_files_present("finalize", final))
