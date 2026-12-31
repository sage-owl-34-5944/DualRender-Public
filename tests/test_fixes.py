"""Regression tests use mock scene objects and disposable files only."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from dualrender import core

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "shot-driver"



def command_child(fn):
    def start(*args, **kwargs):
        proc = fn(*args, **kwargs)
        proc.wait = lambda: proc.returncode
        proc.interrupt = lambda: None
        return contextlib.nullcontext(proc)
    return start

class FixTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.co = core.Coordinator(self.root / "host")
        self.client = mock.Mock()
        self.client.put.return_value = {"ok": True}
        self.w = core.Worker(self.client, self.root / "cache", None, "test", report=lambda _: None)
        self.w.stopfile = self.root / "STOP"

    def test_archive_failed_replace_preserves_active_snapshot(self):
        job = self.co.prepare(driver="command", template="dummy", span="1")["job"]
        orig = os.replace

        def blocked(src, dst):
            if Path(dst).name == "archived-active.json":
                raise PermissionError("locked")
            return orig(src, dst)

        with mock.patch.object(core.os, "replace", side_effect=blocked):
            with self.assertRaises(PermissionError):
                self.co.archive()
        self.assertEqual(self.co.status()["job"], job)
        self.assertEqual(core.Coordinator(self.co.root).status()["job"], job)
        self.assertTrue(self.co.archive())
        self.assertEqual(self.co.prepare_repeat(job)["total"], 1)

    def test_failed_automatic_archive_or_new_snapshot_keeps_old_job(self):
        job = self.co.prepare(driver="command", template="dummy", span="1")["job"]
        self.co.state["mode"] = "complete"
        for failure in ("_archive_current_snapshot", "_write_snapshot"):
            with mock.patch.object(self.co, failure, side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    self.co.prepare(driver="command", template="dummy", span="2")
            self.assertEqual(self.co.status()["job"], job)
            self.assertEqual(core.read(self.co.snapshotfile)["job"], job)
            self.assertTrue(self.co.jobdir().exists())

    def shot(self, profile, span="", target="final", override=""):
        dummy = self.root / "dummy.blend"
        dummy.write_bytes(b"dummy")
        with mock.patch.object(core, "version", return_value="mock"):
            old = self.co.prepare(driver="shot", model=dummy, engine_dir=EXAMPLES,
                                  blender=dummy, profile=profile, span=span)
            self.co.archive()
            new = self.co.prepare_repeat(old["job"], profile=target, span=override, blender=dummy)
        return [x["id"] for x in self.co.state["frames"]]

    def test_preview_to_final_all_shots(self):
        self.assertEqual(self.shot("preview"), list(range(1, 121)))

    def test_draft_to_final_all_shots(self):
        self.assertEqual(self.shot("draft"), list(range(1, 121)))

    def test_preview_selection_expands_only_selected_shots(self):
        self.assertEqual(self.shot("preview", "2"), list(range(49, 97)))

    def test_partial_time_range_across_cut(self):
        self.assertEqual(self.shot("draft", "24-25"), [47, 48, 49, 50])

    def test_reduce_fps_deduplicates(self):
        self.assertEqual(self.shot("final", "47-50", target="draft"), [24, 25])

    def test_explicit_range_wins(self):
        self.assertEqual(self.shot("preview", "2", override="1,99"), [1, 99])

    def command(self, fn):
        core.atomic_json(self.root / "job.json", {"template": "{frame}"})
        task = dict(job="example", lease="lease", frames=[[1, 1], [2, 2]])

        def fake(cmd, **kw):
            fn(int(cmd), Path(kw["cwd"]))
            return NS(returncode=0)

        with mock.patch.object(core.children, 'Child', side_effect=command_child(fake)):
            return self.w._run_command(task, self.root, self.root, None)

    def test_stale_auxiliary_never_accepted(self):
        def write(i, folder):
            if i == 1:
                (folder / "000001.png").write_bytes(b"intended")
                (folder / "extra.png").write_bytes(b"other")

        self.assertEqual(self.command(write), "error")
        self.assertEqual(self.client.put.call_count, 1)
        self.assertEqual(self.client.put.call_args.args[0], 1)

    def test_ambiguous_candidates_rejected(self):
        def write(i, folder):
            for name in ("left.png", "right.png"):
                (folder / name).write_bytes(b"other")

        self.assertEqual(self.command(write), "error")
        self.client.put.assert_not_called()

    def test_command_halt_uploads_current_frame(self):
        def write(i, folder):
            self.w.halt()
            (folder / "out.png").write_bytes(b"frame")

        self.assertEqual(self.command(write), "paused")
        self.assertEqual(self.client.put.call_count, 1)
        self.assertEqual(self.client.put.call_args.args[0], 1)

    def test_command_obeys_pause_in_upload_response(self):
        self.client.put.return_value = {"ok": True, "mode": "paused"}
        self.assertEqual(self.command(lambda i, d: (d / "out.png").touch()), "paused")
        self.assertEqual(self.client.put.call_count, 1)

    def test_stale_heartbeat_does_not_stop_next_batch(self):
        self.w.task = {"job": "a", "lease": "old"}

        def changed(*args, **kwargs):
            self.w.task = {"job": "a", "lease": "new"}
            return {"mode": "paused", "valid": False}

        self.client.json.side_effect = changed
        self.w._heartbeat()
        self.assertFalse(self.w.stopfile.exists())
        self.client.json.side_effect = None
        self.client.json.return_value = {"mode": "running", "valid": False}
        self.w._heartbeat()
        self.assertTrue(self.w.stopfile.exists())
        self.assertTrue(self.w._lease_lost.is_set())

    def test_stop_renews_lease_through_final_upload(self):
        self.w.task = {"job": "a", "lease": "abc"}
        self.w.halt()
        self.client.json.return_value = {"mode": "paused", "valid": True}
        with mock.patch.object(self.w._finished, "wait", side_effect=[False, True]):
            self.w.heartbeat_loop()
        self.assertEqual(self.client.json.call_args.args[1]["lease"], "abc")

    def test_generic_stop_uses_mock_scene(self):
        # No Blender process. Simulate the output event using an empty marker.
        path = self.root / "test.json"
        core.atomic_json(path, {"root": str(self.root), "options": {"device": "CPU"},
                                "todo": [[1, 1], [2, 2]], "wait_for_upload": True})
        settings = NS(engine="mock", image_settings=NS(), resolution_x=1,
                      resolution_y=1, resolution_percentage=100)
        scene = NS(render=settings, cycles=NS(), frame_set=mock.Mock())

        def marker(write_still):
            Path(settings.filepath).touch()
            self.w.halt()
            return {"FINISHED"}

        fake = NS(context=NS(scene=scene), ops=NS(render=NS(render=marker)))
        with mock.patch.dict(sys.modules, {"bpy": fake}), mock.patch.object(sys, "argv", ["mock", "--", str(path)]):
            with contextlib.redirect_stdout(io.StringIO()) as log:
                exec(core.GENERIC_DRIVER, {"__file__": str(self.root / "generic_driver.py")})
        scene.frame_set.assert_called_once_with(1)
        self.assertIn("DR PAUSED", log.getvalue())
        self.assertNotIn("DR COMPLETE", log.getvalue())
