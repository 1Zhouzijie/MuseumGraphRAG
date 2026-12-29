"""Packaging tests use synthetic files in empty temporary directories. No Git writes."""
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import audit, resources, sync


def save(root, key, data):
    path = root / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8")


def record(root, ancestors=()):
    files = sync.inventory(root)
    revision = sync.signature(files)
    save(root, sync.MANIFEST, json.dumps(dict(
        format=1, revision=revision, ancestors=list(ancestors), files=files)))
    return revision


class Review(unittest.TestCase):
    def test_detect_credentials_in_archives(self):
        token = b"sk-" + b"t" * 27
        self.assertIn("provider credential", audit.screen("data.json.gz", gzip.compress(token)))
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("word/document.xml", b"key=" + token)
        self.assertIn("provider credential", audit.screen("report.docx", stream.getvalue()))

    def test_detect_plain_assignments_and_tokenized_urls(self):
        for line in (b"export DB_PASSWORD=" + b"abc" * 4, b"https://user" + b":pass@invalid.test"):
            self.assertTrue(audit.screen("samples.txt", line))
        self.assertEqual(audit.screen("usage.md", b"Read $DEEPSEEK_API_KEY from the environment."), [])

    def test_reject_unsafe_names(self):
        for path in (".env", "core/.runtime/cache.json", "core/../private.txt", "trace.log",
                     "data/results.db", "/root.txt", "core/sessions/entry.txt", "x\\y"):
            self.assertFalse(audit.allowed(path))

    def test_resource_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "from", Path(tmp) / "to"
            save(src, "allowed/a.txt", "OK")
            save(src, "private.txt", "ignore")
            manifest = {"allowed/a.txt": resources.digest(src / "allowed/a.txt")}
            self.assertEqual(resources.transfer(src, dst, manifest), 1)
            self.assertEqual(resources.transfer(src, dst, manifest), 0)
            self.assertFalse((dst / "private.txt").exists())
            self.assertFalse((dst / "allowed/a.txt").samefile(src / "allowed/a.txt"))
            save(dst, "allowed/a.txt", "new")
            with self.assertRaises(ValueError):
                resources.transfer(src, dst, manifest)
            self.assertEqual((dst / "allowed/a.txt").read_text(), "new")


class Sync(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.src, self.dst = (Path(folder.name).resolve() / name for name in ("left", "right"))
        for directory in (self.src, self.dst):
            (directory / ".git").mkdir(parents=True)
            for key in ["README.md", "docs/topic.md", "instance.json", "core/.runtime/history.txt"]:
                save(directory, key, directory.name)
            save(directory, "core/unit.py", "1")
            save(directory, "core/deleted.py", "2")
            self.base = record(directory)
        (self.src / "core/deleted.py").unlink()
        save(self.src, "core/unit.py", "3")
        save(self.src, "tests/new.py", "4")
        record(self.src, [self.base])

    def test_sync_excludes_private_data_and_docs(self):
        self.assertEqual(len(sync.plan(self.src, self.dst)[2]), 4)
        self.assertEqual((self.dst / "core/unit.py").read_text(), "1")
        sync.apply(self.src, self.dst)
        self.assertEqual(sync.plan(self.src, self.dst)[2], [])
        self.assertFalse((self.dst / "core/deleted.py").exists())
        self.assertEqual((self.dst / "core/unit.py").read_text(), "3")
        self.assertEqual((self.dst / "tests/new.py").read_text(), "4")
        for key in ["README.md", "docs/topic.md", "instance.json", "core/.runtime/history.txt"]:
            self.assertEqual((self.dst / key).read_text(), "right")

    def test_unrecorded_peer_or_divergence(self):
        save(self.dst, "core/unit.py", "local")
        with self.assertRaisesRegex(ValueError, "local changes"):
            sync.apply(self.src, self.dst)
        record(self.dst, [self.base])
        with self.assertRaisesRegex(ValueError, "Divergent"):
            sync.apply(self.src, self.dst)
        self.assertEqual((self.dst / "core/unit.py").read_text(), "local")

    def test_incomplete_edits_and_symlinks(self):
        save(self.src, "core/unit.py", "pending")
        with self.assertRaisesRegex(ValueError, "Unrecorded"):
            sync.apply(self.src, self.dst)
        (self.src / "core/link.py").symlink_to(self.src / "core/unit.py")
        with self.assertRaisesRegex(ValueError, "Unexpected file"):
            sync.apply(self.src, self.dst)

    def test_failure_during_publish_rolls_back(self):
        before = sync.inventory(self.dst)
        replace = sync.os.replace

        def fail_once(src, dest):
            if Path(dest) == self.dst / "tests/new.py":
                raise OSError("simulated failure")
            return replace(src, dest)

        with patch.object(sync.os, "replace", fail_once), self.assertRaises(OSError):
            sync.apply(self.src, self.dst)
        self.assertEqual(before, sync.inventory(self.dst))
        self.assertEqual(self.base, sync.read_lock(self.dst)["revision"])

