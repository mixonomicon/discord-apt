"""Exercise release selection and fetching without contacting Discord."""

import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import requests

from scripts import get_new_package
from scripts.repository import CHANNELS, ROOT, selected_packages


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="discord-selection-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "manifests").mkdir()
        for channel, package in CHANNELS.items():
            manifest = {f"{package}-1.0.{number}.deb": self.url(channel, f"1.0.{number}") for number in range(1, 4)}
            (self.root / "manifests" / f"{channel}_packages.json").write_text(json.dumps(manifest))

    @staticmethod
    def url(channel, version):
        return f"https://downloads.example.invalid/{channel}/{version}/Discord.deb"

    def latest(self, url, **kwargs):
        self.assertEqual(kwargs, {"allow_redirects": False, "timeout": get_new_package.REQUEST_TIMEOUT})
        channel = parse_qs(urlsplit(url).query)["channel"][0]
        response = MagicMock()
        response.headers = {"Location": self.url(channel, "1.0.4")}
        response.__enter__.return_value = response
        return response

    def test_upstream_change_after_selection_cannot_change_downloads(self):
        with patch("scripts.get_new_package.requests.get", side_effect=self.latest) as discover:
            self.assertEqual(get_new_package.main(["--discover-only"], self.root), 0)
            self.assertEqual(discover.call_count, len(CHANNELS))
            self.assertEqual({parse_qs(urlsplit(call.args[0]).query)["channel"][0] for call in discover.call_args_list}, set(CHANNELS))
        selected = selected_packages(self.root)
        self.assertEqual(len(selected), 3 * len(CHANNELS))
        for channel, package in CHANNELS.items():
            self.assertNotIn(f"{package}-1.0.1.deb", selected)
            self.assertEqual(selected[f"{package}-1.0.4.deb"], self.url(channel, "1.0.4"))

        def download(url, **kwargs):
            # Latest is now 1.0.5. Any attempt to rediscover it must fail this test.
            self.assertNotIn("/latest?", url)
            self.assertIn(url, selected.values())
            self.assertEqual(kwargs, {"stream": True, "timeout": get_new_package.REQUEST_TIMEOUT})
            response = MagicMock()
            response.iter_content.return_value = [url.encode()]
            response.__enter__.return_value = response
            return response

        before = {path.name: path.read_bytes() for path in self.root.glob("manifests/*.json")}
        with patch("scripts.get_new_package.requests.get", side_effect=download) as fetch, patch("scripts.get_new_package.validate_package"):
            self.assertEqual(get_new_package.main(["--download-only"], self.root), 0)
            self.assertEqual(fetch.call_count, len(selected))
        self.assertEqual(before, {path.name: path.read_bytes() for path in self.root.glob("manifests/*.json")})
        for filename, url in selected.items():
            self.assertEqual((self.root / "debian/pool" / filename).read_bytes(), url.encode())

    def test_no_change_returns_two_without_writing_or_downloading(self):
        before = {path.name: path.read_bytes() for path in self.root.glob("manifests/*.json")}

        def unchanged(url, **kwargs):
            response = self.latest(url, **kwargs)
            response.headers["Location"] = response.headers["Location"].replace("1.0.4", "1.0.3")
            return response

        with patch("scripts.get_new_package.requests.get", side_effect=unchanged) as fetch:
            self.assertEqual(get_new_package.main([], self.root), 2)
            self.assertEqual(fetch.call_count, len(CHANNELS))
        self.assertEqual(before, {path.name: path.read_bytes() for path in self.root.glob("manifests/*.json")})
        self.assertFalse((self.root / "debian").exists())

    def test_failed_discovery_does_not_save_a_partial_selection(self):
        before = {path.name: path.read_bytes() for path in self.root.glob("manifests/*.json")}
        response = self.latest(get_new_package.DOWNLOAD_URL.format(channel="stable"), allow_redirects=False, timeout=get_new_package.REQUEST_TIMEOUT)
        with patch("scripts.get_new_package.requests.get", side_effect=[response, requests.HTTPError("upstream failure")]):
            with self.assertRaises(requests.HTTPError):
                get_new_package.main(["--discover-only"], self.root)
        self.assertEqual(before, {path.name: path.read_bytes() for path in self.root.glob("manifests/*.json")})

    def test_discovery_timeout_does_not_save_a_partial_selection(self):
        before = {path.name: path.read_bytes() for path in self.root.glob("manifests/*.json")}
        with patch("scripts.get_new_package.requests.get", side_effect=requests.ConnectTimeout("upstream unavailable")) as fetch:
            with self.assertRaises(requests.ConnectTimeout):
                get_new_package.discover(self.root)
        self.assertEqual(fetch.call_args.kwargs["timeout"], get_new_package.REQUEST_TIMEOUT)
        self.assertEqual(before, {path.name: path.read_bytes() for path in self.root.glob("manifests/*.json")})

    def test_import_has_no_network_or_update_side_effects(self):
        with patch("requests.get", side_effect=AssertionError("Import must not query Discord")) as fetch:
            runpy.run_path(str(ROOT / "scripts/get_new_package.py"))
            fetch.assert_not_called()

    def test_existing_channel_filenames_are_preserved(self):
        path = self.root / "manifests/ptb_packages.json"
        manifest = json.loads(path.read_text())
        manifest["discord-1.0.23.deb"] = manifest.pop("discord-ptb-1.0.3.deb").replace("1.0.3", "1.0.23")
        path.write_text(json.dumps(manifest))

        def unchanged(url, **kwargs):
            response = self.latest(url, **kwargs)
            version = "1.0.23" if "channel=ptb&" in url else "1.0.3"
            response.headers["Location"] = response.headers["Location"].replace("1.0.4", version)
            return response

        with patch("scripts.get_new_package.requests.get", side_effect=unchanged):
            self.assertFalse(get_new_package.discover(self.root))
        self.assertEqual(json.loads(path.read_text()), manifest)


if __name__ == "__main__":
    unittest.main()
