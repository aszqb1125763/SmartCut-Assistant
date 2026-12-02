import errno
import json
import multiprocessing
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import state_store


def _patch_in_process(path, field, ready, start):
    state = state_store.Settings(state_store.read(path))
    state[field] = field
    ready.put(field)
    if not start.wait(15):
        raise TimeoutError("second writer did not start")
    state.save(path)


class StateStoreTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "中文 目录" / "settings.json"

    def test_two_processes_merge_only_edited_fields(self):
        state_store.patch(self.path, {"future": {"enabled": True}})
        ctx = multiprocessing.get_context("spawn")
        ready, go = ctx.Queue(), ctx.Event()
        workers = [ctx.Process(target=_patch_in_process, args=(self.path, k, ready, go))
                   for k in ("desktop", "premiere")]
        try:
            for worker in workers:
                worker.start()
            self.assertEqual({ready.get(timeout=15), ready.get(timeout=15)}, {"desktop", "premiere"})
            go.set()
            for worker in workers:
                worker.join(15)
                self.assertEqual(worker.exitcode, 0)
        finally:
            go.set()
            for worker in workers:
                if worker.pid is not None:
                    if worker.is_alive():
                        worker.terminate()
                    worker.join()
            ready.close()
            ready.join_thread()
        self.assertEqual(state_store.read(self.path),
                         {"desktop": "desktop", "premiere": "premiere", "future": {"enabled": True}})

    def test_reading_absent_settings_does_not_create_file_or_directory(self):
        self.assertEqual(({}, None), state_store.read(self.path, revision=True))
        self.assertFalse(self.path.parent.exists())

    def test_first_save_after_config_recovery_accepts_returned_revision(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"bad config")
        notices = []
        empty, rev = state_store.read(self.path, revision=True, notify=notices.append)
        self.assertEqual({}, empty)
        self.assertTrue(notices)
        state_store.replace(self.path, {"recovered": True}, expected=rev)
        self.assertEqual({"recovered": True}, state_store.read(self.path))

    def test_stale_field_is_rejected_without_leaking_values(self):
        state_store.patch(self.path, {"llm_api_key": "before"})
        older = state_store.Settings(state_store.read(self.path))
        state_store.patch(self.path, {"llm_api_key": "first-secret"})
        older["llm_api_key"] = "second-secret"
        with self.assertRaises(state_store.StateConflict) as caught:
            older.save(self.path)
        self.assertNotIn("secret", str(caught.exception))
        self.assertEqual(state_store.read(self.path)["llm_api_key"], "first-secret")

    def test_failed_replace_does_not_erase_index_or_leave_temp(self):
        target = self.path.with_name("index.json")
        revision = state_store.replace(target, {"cards": ["old"]})
        real_replace = os.replace

        def full_disk(src, dst):
            if Path(dst) == target:
                raise OSError(errno.ENOSPC, "disk full")
            return real_replace(src, dst)

        with patch.object(state_store.os, "replace", side_effect=full_disk):
            with self.assertRaises(OSError):
                state_store.replace(target, {"cards": ["new"]}, expected=revision)
        self.assertEqual(state_store.read(target, revision=True), ({"cards": ["old"]}, revision))
        self.assertFalse(list(target.parent.glob("*.tmp")))
        state_store.update_index(target, lambda data: {**data, "review": True})
        with self.assertRaises(state_store.StateConflict):
            state_store.replace(target, {"cards": ["stale"]}, expected=revision)

    def test_recovery_preserves_damaged_bytes_and_reports_action(self):
        state_store.patch(self.path, {"last": 1})
        state_store.patch(self.path, {"last": 2})
        self.path.write_bytes(b"\xffBROKEN")
        warnings = []
        self.assertEqual(state_store.read(self.path, notify=warnings.append), {"last": 1})
        self.assertEqual(json.loads(self.path.read_text("utf-8")), {"last": 1})
        self.assertEqual(next(self.path.parent.glob("*.corrupt-*.bak")).read_bytes(), b"\xffBROKEN")
        self.assertIn("恢复", warnings[0])

    def test_corrupt_index_without_snapshot_does_not_turn_into_empty_index(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"truncated")
        with self.assertRaises(state_store.InvalidState):
            state_store.update_index(self.path, lambda data: {"cards": []})
        self.assertEqual(self.path.read_bytes(), b"truncated")


if __name__ == "__main__":
    unittest.main()
