"""Integration tests: python -m unittest discover -s tests -v.

Set BLENDER_BIN to the Blender executable if it isn't on PATH.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


BLENDER = os.environ.get("BLENDER_BIN") or shutil.which("blender")
RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "blender_job.py"
ADD_CUBE = "bpy.ops.mesh.primitive_cube_add()\n"


@unittest.skipUnless(BLENDER, "Blender is required (set BLENDER_BIN or add it to PATH)")
class BlenderJobTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.output = self.root / "output"
        self.output.mkdir()
        self.glb = self.output / "Cube.glb"

    def run_job(self, source=ADD_CUBE, export=True):
        job = self.root / "job.py"
        job.write_text(source, encoding="utf-8")
        args = [BLENDER, "-b", "--factory-startup", "--python", str(RUNNER),
                "--", str(job), str(self.output)]
        if export:
            args.append("--export")
        result = subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=90,
        )
        self.assertIn('{\n "ok":', result.stdout, result.stdout + result.stderr)
        start = result.stdout.rindex('{\n "ok":')
        report, _ = json.JSONDecoder().raw_decode(result.stdout[start:])
        manifest = json.loads((self.output / "scene.json").read_text(encoding="utf-8"))
        self.assertEqual(report["scene"], manifest)
        return result, report

    def assert_export_failed(self, result, report):
        self.assertNotEqual(result.returncode, 0)
        self.assertIs(report["ok"], False)
        entry = report["scene"]["objects"][0]
        self.assertTrue(entry.get("exportError"))
        self.assertNotIn("file", entry)
        self.assertNotIn("Cube.glb", report["files"])

    def test_successful_export(self):
        result, report = self.run_job()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIs(report["ok"], True)
        with self.glb.open("rb") as handle:
            self.assertEqual(handle.read(4), b"glTF")
        self.assertIn("Cube.glb", report["files"])
        self.assertEqual(Path(report["scene"]["objects"][0]["file"]), self.glb)

    def test_export_failure_is_not_reported_as_success(self):
        self.glb.mkdir()
        result, report = self.run_job()
        self.assert_export_failed(result, report)
        self.assertTrue(self.glb.is_dir())

    def test_cancelled_export_ignores_stale_glb(self):
        self.glb.write_bytes(b"old artifact")
        result, report = self.run_job(
            ADD_CUBE
            + "from types import SimpleNamespace\n"
            + "bpy.ops.export_scene = SimpleNamespace(gltf=lambda **kwargs: {'CANCELLED'})\n",
        )
        self.assert_export_failed(result, report)
        self.assertIn("CANCELLED", report["scene"]["objects"][0]["exportError"])
        self.assertEqual(self.glb.read_bytes(), b"old artifact")

    def test_job_without_export_still_succeeds(self):
        result, report = self.run_job(export=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIs(report["ok"], True)
        self.assertFalse(self.glb.exists())
