"""A failed deployment must stay eligible for retry until the matching snapshot is served."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

from scripts.check_publication import PUBLICATION_URL, is_published
from scripts.repository import METADATA, PUBLICATION_MARKER, PUBLIC_FILES, SNAPSHOT_INPUTS, snapshot_id


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="discord-publication-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in SNAPSHOT_INPUTS:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"Fixture: {name}\n")
        self.marker = {"schema": 1, "snapshot": snapshot_id(self.root)}

    def response(self, marker):
        response = Mock()
        response.json.return_value = marker
        return response

    def test_skip_requires_the_matching_published_snapshot(self):
        with patch("scripts.check_publication.requests.get", return_value=self.response(self.marker)) as fetch:
            self.assertTrue(is_published(self.root))
            fetch.assert_called_once_with(PUBLICATION_URL, timeout=(5, 15), headers={"Cache-Control": "no-cache"})

    def test_outage_and_failed_deployment_remain_pending_until_recovery(self):
        unavailable = self.response(None)
        unavailable.raise_for_status.side_effect = requests.HTTPError("503 Pages unavailable")
        previous = self.response({"schema": 1, "snapshot": "0" * 64})
        recovered = self.response(self.marker)
        before = {name: (self.root / name).read_bytes() for name in SNAPSHOT_INPUTS}
        with patch("scripts.check_publication.requests.get", side_effect=[unavailable, previous, recovered]):
            self.assertFalse(is_published(self.root))
            self.assertFalse(is_published(self.root))
            self.assertTrue(is_published(self.root))
        self.assertEqual(before, {name: (self.root / name).read_bytes() for name in SNAPSHOT_INPUTS})
        self.assertFalse((self.root / PUBLICATION_MARKER).exists(), "Checking publication must not write a marker to the source tree")

    def test_missing_invalid_or_unreachable_marker_never_causes_a_skip(self):
        missing = self.response(None)
        missing.raise_for_status.side_effect = requests.HTTPError("404 marker not found")
        malformed = self.response(None)
        malformed.json.side_effect = ValueError("Invalid JSON")
        cases = [
            missing, malformed, requests.Timeout("connection timeout"), requests.ConnectionError("offline"),
            self.response({"schema": 2, "snapshot": self.marker["snapshot"]}), self.response([]), self.response(None),
        ]
        for response in cases:
            with self.subTest(response=response):
                kwargs = {"side_effect": response} if isinstance(response, Exception) else {"return_value": response}
                with patch("scripts.check_publication.requests.get", **kwargs):
                    self.assertFalse(is_published(self.root))

    def test_missing_inrelease_requires_publication_before_checking_the_live_marker(self):
        (self.root / "debian/InRelease").unlink()
        with patch("scripts.check_publication.requests.get") as fetch:
            self.assertFalse(is_published(self.root))
            fetch.assert_not_called()

    def test_changes_to_packages_documentation_or_build_inputs_need_publication(self):
        for name in ("manifests/stable_packages.json", "debian/Release", "debian/InRelease", "README.md", "assets/discord-apt.gpg",
                     "scripts/repository.py", ".github/workflows/update.yml"):
            with self.subTest(name=name):
                path = self.root / name
                before = path.read_bytes()
                path.write_bytes(before + b"changed")
                with patch("scripts.check_publication.requests.get", return_value=self.response(self.marker)):
                    self.assertFalse(is_published(self.root))
                path.write_bytes(before)
        self.assertEqual(snapshot_id(self.root), self.marker["snapshot"])

    def test_marker_and_local_files_do_not_change_snapshot_identity(self):
        for name in (PUBLICATION_MARKER, ".signing/fake-private-key", ".venv/local-file", "site/unrelated-file"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"unselected": "local test data"}))
        self.assertEqual(snapshot_id(self.root), self.marker["snapshot"])

    def test_snapshot_identity_uses_mapped_publication_bytes(self):
        output = self.root / "site"
        public = {**PUBLIC_FILES, **{f"debian/{name}": f"debian/{name}" for name in METADATA}}
        for source_name, public_name in public.items():
            destination = output / public_name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes((self.root / source_name).read_bytes())
        self.assertEqual(snapshot_id(self.root, output), self.marker["snapshot"])
        # Once copied, the marker must describe the public bytes rather than a subsequent checkout edit.
        (self.root / "assets/discord-apt.gpg").write_bytes(b"changed checkout key")
        self.assertNotEqual(snapshot_id(self.root), self.marker["snapshot"])
        self.assertEqual(snapshot_id(self.root, output), self.marker["snapshot"])
        (output / "discord-apt.gpg").write_bytes(b"changed published key")
        self.assertNotEqual(snapshot_id(self.root, output), self.marker["snapshot"])


if __name__ == "__main__":
    unittest.main()
