"""Validate real disposable Debian packages while mocking every upstream request."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import requests

from scripts import get_new_package
from scripts.repository import CHANNELS


@unittest.skipUnless(shutil.which("dpkg-deb"), "Download validation tests require dpkg-deb")
class DownloadTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="discord-download-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "manifests").mkdir()
        self.pool = self.root / "debian/pool"
        self.pool.mkdir(parents=True)
        self.payloads = {}
        self.names = []
        for channel, package in CHANNELS.items():
            # PTB intentionally keeps an inherited filename without a channel prefix.
            name = f"{package if channel != 'ptb' else 'discord'}-1.0.{len(self.names) + 1}.deb"
            url = f"https://downloads.example.invalid/{channel}/{name}"
            (self.root / "manifests" / f"{channel}_packages.json").write_text(json.dumps({name: url}))
            self.payloads[url] = self.make_deb(package, f"1.0.{len(self.names) + 1}")
            self.names.append(name)
        self.first = self.pool / self.names[0]
        self.url = next(iter(self.payloads))

    def make_deb(self, package="discord", version="1.0.1", architecture="amd64", payload="Original test payload"):
        with tempfile.TemporaryDirectory(dir=self.root, prefix="fixture-") as temporary:
            build = Path(temporary) / "build"
            (build / "DEBIAN").mkdir(parents=True)
            (build / "DEBIAN/control").write_text(
                f"Package: {package}\nVersion: {version}\nArchitecture: {architecture}\n"
                "Maintainer: Test <test@example.invalid>\nDescription: Disposable test package\n"
            )
            (build / "payload").write_text(payload)
            archive = Path(temporary) / "fixture.deb"
            subprocess.run(["dpkg-deb", "--build", "--root-owner-group", str(build), str(archive)],
                           capture_output=True, check=True, timeout=30)
            return archive.read_bytes()

    @staticmethod
    def response(contents):
        response = MagicMock()
        response.__enter__.return_value = response
        response.iter_content.return_value = [contents]
        return response

    def fetch(self, url, **kwargs):
        self.assertEqual(kwargs, {"stream": True, "timeout": get_new_package.REQUEST_TIMEOUT})
        return self.response(self.payloads[url])

    def assert_pool(self, names=()):
        self.assertEqual({path.name for path in self.pool.iterdir()}, set(names))

    def save_index(self, contents, prefix="pool/"):
        (self.root / "debian/Packages").write_text(
            f"Package: discord\nVersion: 1.0.1\nArchitecture: amd64\nFilename: {prefix}{self.first.name}\n"
            f"Size: {len(contents)}\nSHA256: {hashlib.sha256(contents).hexdigest()}\n"
        )

    def test_valid_packages_are_installed_atomically_and_reused_including_legacy_names(self):
        def fetch(url, **kwargs):
            response = self.fetch(url, **kwargs)
            filename = url.rsplit("/", 1)[-1]

            def chunks():
                contents = self.payloads[url]
                yield contents[:32]
                self.assertFalse((self.pool / filename).exists())
                yield contents[32:]

            response.iter_content.side_effect = lambda **kwargs: chunks()
            return response

        with patch("scripts.get_new_package.requests.get", side_effect=fetch) as http:
            get_new_package.download_selected(self.root)
        self.assertEqual(http.call_count, len(CHANNELS))
        self.assert_pool(self.names)
        for name, contents in zip(self.names, self.payloads.values()):
            self.assertEqual((self.pool / name).read_bytes(), contents)
            self.assertEqual((self.pool / name).stat().st_mode & 0o777, 0o644)
        # Both index filename conventions remain valid for cache verification.
        for prefix in ("pool/", "./pool/"):
            with self.subTest(prefix=prefix):
                self.save_index(self.payloads[self.url], prefix)
                with patch("scripts.get_new_package.requests.get", side_effect=AssertionError("Valid caches must not be fetched")):
                    get_new_package.download_selected(self.root)

    def test_http_error_never_writes_a_package_and_closes_response(self):
        response = self.response(b"upstream error page")
        response.raise_for_status.side_effect = requests.HTTPError("404 Not Found")
        with patch("scripts.get_new_package.requests.get", return_value=response):
            with self.assertRaises(requests.HTTPError):
                get_new_package.download_selected(self.root)
        response.iter_content.assert_not_called()
        response.__exit__.assert_called_once()
        self.assert_pool()

    def test_connection_timeout_leaves_no_download(self):
        with patch("scripts.get_new_package.requests.get", side_effect=requests.ConnectTimeout("connection timed out")) as http:
            with self.assertRaises(requests.ConnectTimeout):
                get_new_package.download_selected(self.root)
        self.assertEqual(http.call_args.kwargs["timeout"], get_new_package.REQUEST_TIMEOUT)
        self.assert_pool()

    def test_interrupted_stream_cleans_up_and_preserves_existing_cache(self):
        for error in (requests.ReadTimeout("read timed out"), requests.exceptions.ChunkedEncodingError("connection lost")):
            with self.subTest(error=type(error).__name__):
                self.first.write_bytes(b"old invalid cache")
                response = self.response(b"")

                def interrupted():
                    yield self.payloads[self.url][:32]
                    raise error

                response.iter_content.side_effect = lambda **kwargs: interrupted()
                with patch("scripts.get_new_package.requests.get", return_value=response):
                    with self.assertRaises(type(error)):
                        get_new_package.download_selected(self.root)
                response.__exit__.assert_called_once()
                self.assertEqual(self.first.read_bytes(), b"old invalid cache")
                self.assert_pool([self.first.name])

    def test_incorrect_identity_or_corrupt_archive_is_rejected(self):
        valid = self.payloads[self.url]
        payloads = {
            "html": b"<html>Service unavailable</html>",
            "wrong package": self.make_deb(package="discord-ptb"),
            "wrong version": self.make_deb(version="1.0.99"),
            "wrong architecture": self.make_deb(architecture="arm64"),
            "truncated payload archive": valid[:-40],
        }
        truncated = self.root / "truncated.deb"
        truncated.write_bytes(payloads["truncated payload archive"])
        # Prove that control-only validation would accept this broken payload.
        result = subprocess.run(["dpkg-deb", "--field", str(truncated), "Package"], capture_output=True, check=True, timeout=30)
        self.assertEqual(result.stdout.strip(), b"discord")
        for label, contents in payloads.items():
            with self.subTest(label=label):
                with patch("scripts.get_new_package.requests.get", return_value=self.response(contents)):
                    with self.assertRaises(ValueError):
                        get_new_package.download_selected(self.root)
                self.assert_pool()

    def test_corrupt_and_incorrect_cached_packages_are_fetched_again(self):
        for contents in (b"partial download", self.make_deb(package="discord-canary")):
            with self.subTest(contents=contents[:16]):
                self.first.write_bytes(contents)
                with patch("scripts.get_new_package.requests.get", side_effect=self.fetch) as http:
                    get_new_package.download_selected(self.root)
                self.assertIn(self.url, [call.args[0] for call in http.call_args_list])
                self.assertEqual(self.first.read_bytes(), self.payloads[self.url])
                self.assert_pool(self.names)

    def test_checksum_detects_changed_payload_with_unchanged_identity(self):
        expected = self.payloads[self.url]
        self.save_index(expected)
        self.first.write_bytes(self.make_deb(payload="Modified test payload"))
        with patch("scripts.get_new_package.requests.get", side_effect=self.fetch) as http:
            get_new_package.download_selected(self.root)
        self.assertEqual(http.call_count, len(CHANNELS))
        self.assertEqual(self.first.read_bytes(), expected)
        self.assert_pool(self.names)

    def test_changed_upstream_bytes_cannot_replace_a_known_package(self):
        expected = self.payloads[self.url]
        self.save_index(expected)
        self.first.write_bytes(b"invalid cache to preserve on failure")
        changed = self.make_deb(payload="Modified test payload")
        with patch("scripts.get_new_package.requests.get", return_value=self.response(changed)):
            with self.assertRaisesRegex(ValueError, "Size mismatch|SHA256 mismatch"):
                get_new_package.download_selected(self.root)
        self.assertEqual(self.first.read_bytes(), b"invalid cache to preserve on failure")
        self.assert_pool([self.first.name])

    def test_symlink_cache_is_replaced_without_changing_its_target(self):
        target = self.root / "external.deb"
        target.write_bytes(self.payloads[self.url])
        self.first.symlink_to(target)
        with patch("scripts.get_new_package.requests.get", side_effect=self.fetch):
            get_new_package.download_selected(self.root)
        self.assertFalse(self.first.is_symlink())
        self.assertEqual(self.first.read_bytes(), target.read_bytes())
        self.assert_pool(self.names)

    def test_changed_selection_reuses_retained_packages_and_fetches_only_the_new_release(self):
        for name, contents in zip(self.names, self.payloads.values()):
            (self.pool / name).write_bytes(contents)
        self.save_index(self.payloads[self.url])
        name = "discord-1.0.4.deb"
        url = f"https://downloads.example.invalid/stable/{name}"
        (self.root / "manifests/stable_packages.json").write_text(json.dumps({name: url}))
        self.payloads[url] = self.make_deb(version="1.0.4")
        with patch("scripts.get_new_package.requests.get", side_effect=self.fetch) as http:
            get_new_package.download_selected(self.root, prune=True)
        http.assert_called_once_with(url, stream=True, timeout=get_new_package.REQUEST_TIMEOUT)
        self.assert_pool([*self.names[1:], name])
        self.assertEqual((self.pool / name).read_bytes(), self.payloads[url])

    def test_pruning_is_explicit_and_preserves_documentation_and_symlink_targets(self):
        obsolete = self.pool / "discord-0.0.1.deb"
        obsolete.write_bytes(b"no longer selected")
        readme = self.pool / "README.md"
        readme.write_text("Keep this pool documentation")
        target = self.root / "outside.deb"
        target.write_bytes(b"Keep this unrelated file")
        link = self.pool / "discord-0.0.2.deb"
        link.symlink_to(target)
        with patch("scripts.get_new_package.requests.get", side_effect=self.fetch):
            get_new_package.download_selected(self.root)
        self.assertTrue(obsolete.exists())
        self.assertTrue(link.is_symlink())
        with patch("scripts.get_new_package.requests.get", side_effect=AssertionError("Exact cache hits still validate without HTTP")):
            self.assertEqual(get_new_package.main(["--download-only", "--prune"], self.root), 0)
        self.assert_pool([*self.names, readme.name])
        self.assertEqual(readme.read_text(), "Keep this pool documentation")
        self.assertEqual(target.read_bytes(), b"Keep this unrelated file")

    def test_failed_refresh_does_not_prune_the_previous_selection(self):
        for name, contents in zip(self.names[:-1], self.payloads.values()):
            (self.pool / name).write_bytes(contents)
        obsolete = self.pool / "discord-0.0.1.deb"
        obsolete.write_bytes(b"previous cache")
        before = {path.name: path.read_bytes() for path in self.pool.iterdir()}
        with patch("scripts.get_new_package.requests.get", side_effect=requests.ConnectTimeout("upstream unavailable")):
            with self.assertRaises(requests.ConnectTimeout):
                get_new_package.download_selected(self.root, prune=True)
        self.assertEqual(before, {path.name: path.read_bytes() for path in self.pool.iterdir()})


if __name__ == "__main__":
    unittest.main()
