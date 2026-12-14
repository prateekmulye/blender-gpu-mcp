"""Exercise the screenplay workflow through its local command line."""

import concurrent.futures
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "scripts" / "screenplay.py"
FIRST = (
    "Title: First pass\r\n\r\n"
    "EXT. COURTYARD - NIGHT #COURT-1#\r\n\r\n"
    "A chair scrapes.\r\n\r\n"
    "/*\r\n\r\nINT. CUT SCENE - NIGHT #CUT#\r\n\r\n*/\r\n\r\n"
    ".ON THE PHONE #CALL-1#\r\n\r\n"
    "A reply arrives.\r\n"
).encode()


class ScreenplayTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name)
        self.working = self.workspace / "working.fountain"
        self.drafts = self.workspace / "screenplay" / "drafts"
        self.working.write_bytes(FIRST)
        self.sha = hashlib.sha256(FIRST).hexdigest()

    def cli(self, *args, error=None):
        result = subprocess.run(
            [sys.executable, str(CLI), "--workspace", str(self.workspace), *map(str, args)],
            capture_output=True, text=True, timeout=10,
        )
        if error:
            self.assertNotEqual(result.returncode, 0, result)
            self.assertIn(error, result.stderr)
            self.assertEqual(result.stdout, "")
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def test_draft_approval_and_breakdown(self):
        self.cli("breakdown", error="No approved screenplay")
        saved = self.cli("save", 1, self.working)
        self.assertEqual(saved, {"revision": 1, "sha256": self.sha, "path": "screenplay/drafts/0001.fountain"})
        self.assertEqual((self.drafts / "0001.fountain").read_bytes(), FIRST)
        self.cli("approve", 1, "0" * 64, error="SHA-256")
        self.cli("breakdown", error="No approved screenplay")
        self.cli("approve", 1, self.sha)
        self.working.write_bytes(FIRST.replace(b"COURTYARD", b"PATIO"))
        self.cli("save", 1, self.working, error="already exists")
        revised = self.cli("save", 2, self.working)
        self.assertEqual((self.drafts / "0001.fountain").read_bytes(), FIRST)
        self.assertEqual(self.cli("breakdown"), {
            "script_revision": 1,
            "script_sha256": self.sha,
            "scenes": [
                {"id": "COURT-1", "heading": "EXT. COURTYARD - NIGHT", "line": 3},
                {"id": "CALL-1", "heading": "ON THE PHONE", "line": 13},
            ],
        })
        self.cli("approve", 2, revised["sha256"])
        self.assertEqual(self.cli("breakdown")["scenes"][0]["id"], "COURT-1")
        self.assertEqual(self.cli("breakdown")["scenes"][0]["heading"], "EXT. PATIO - NIGHT")
        (self.drafts / "0002.fountain").write_bytes(FIRST)
        self.cli("breakdown", error="SHA-256")

    def test_invalid_scene_ids_do_not_change_approval(self):
        saved = self.cli("save", 1, self.working)
        self.cli("approve", 1, saved["sha256"])
        for revision, (changed, message) in enumerate([
            (FIRST.replace(b" #CALL-1#", b""), "scene ID"),
            (FIRST.replace(b"CALL-1", b"court-1"), "Duplicate scene ID"),
        ], 2):
            self.working.write_bytes(changed)
            saved = self.cli("save", revision, self.working)
            self.cli("approve", revision, saved["sha256"], error=message)
        self.assertEqual(self.cli("breakdown")["script_revision"], 1)

    def test_unclosed_notes_do_not_stall_or_hide_block_comments(self):
        source = (
            b"[[\n\nEXT. NOTE - DAY #NOTE#\n\n]]\n\n"
            b"EXT. STAGE - DAY #STAGE#\n\n"
            + b"[" * (256 * 1024)
            + b"\n\n/*\n\nINT. HIDDEN - DAY #HIDDEN#\n\n*/\n\n"
            b"INT. ROOM - DAY #ROOM#\n\n"
        )
        self.working.write_bytes(source)
        saved = self.cli("save", 1, self.working)
        self.cli("approve", 1, saved["sha256"])
        self.assertEqual(self.cli("breakdown")["scenes"], [
            {"id": "STAGE", "heading": "EXT. STAGE - DAY", "line": 7},
            {"id": "ROOM", "heading": "INT. ROOM - DAY", "line": 17},
        ])

    def test_competing_saves_create_only_one_revision(self):
        alt = self.workspace / "alternate.fountain"
        alt.write_bytes(FIRST.replace(b"COURTYARD", b"PATIO"))
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(
                lambda source: subprocess.run(
                    [sys.executable, str(CLI), "--workspace", str(self.workspace), "save", "1", str(source)],
                    capture_output=True, text=True, timeout=10,
                ),
                [self.working, alt],
            ))
        self.assertEqual(sorted(r.returncode for r in results), [0, 1], results)
        success = json.loads(next(r.stdout for r in results if r.returncode == 0))
        stored = (self.drafts / "0001.fountain").read_bytes()
        self.assertIn(stored, [FIRST, alt.read_bytes()])
        self.assertEqual(success["sha256"], hashlib.sha256(stored).hexdigest())
        self.assertCountEqual([p.name for p in self.drafts.iterdir()], ["0001.fountain"])


if __name__ == "__main__":
    unittest.main()
