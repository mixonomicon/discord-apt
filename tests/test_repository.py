"""Check real Debian indexes and signatures using disposable packages and a temporary test key."""

from datetime import datetime, timedelta, timezone
import gzip
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.full_packages import FULL_REVISION
from scripts.repository import (
    BUILD_INPUTS, CHANNELS, METADATA, PUBLICATION_MARKER, PUBLIC_FILES, ROOT,
    build_metadata, control_records, package_records, publication_packages, selected_packages, snapshot_id, stage_snapshot, verify_signature,
)


TOOLS_AVAILABLE = all(shutil.which(tool) for tool in ("ar", "dpkg-deb", "dpkg-scanpackages", "gpg", "gpgv", "make"))


@unittest.skipUnless(TOOLS_AVAILABLE, "Repository integration tests require dpkg-dev, GnuPG, and make")
class RepositoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key_directory = tempfile.TemporaryDirectory(prefix="discord-test-key-")
        cls.key_home = Path(cls.key_directory.name)
        cls.addClassCleanup(cls.key_directory.cleanup)
        cls.addClassCleanup(cls.stop_agent)
        cls.gpg("--pinentry-mode", "loopback", "--passphrase", "", "--quick-generate-key",
                "Disposable Discord APT test key <test@example.invalid>", "ed25519", "sign", "0")
        cls.public_key = cls.gpg("--export").stdout
        cls.ascii_key = cls.gpg("--armor", "--export").stdout
        listing = cls.gpg("--with-colons", "--list-keys").stdout.decode()
        cls.fingerprint = next(line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr:"))

    @classmethod
    def stop_agent(cls):
        subprocess.run(["gpgconf", "--homedir", str(cls.key_home), "--kill", "all"], capture_output=True, timeout=30)

    @classmethod
    def gpg(cls, *args):
        result = subprocess.run(["gpg", "--no-options", "--homedir", str(cls.key_home), "--batch", "--yes", *args],
                                capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError(f"Disposable test-key command failed: {result.stderr.decode()}")
        return result

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="discord-snapshot-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.debian = self.root / "debian"
        self.pool = self.debian / "pool"
        self.pool.mkdir(parents=True)
        for name in (*PUBLIC_FILES, *BUILD_INPUTS):
            destination = self.root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, destination)
        (self.root / "assets/discord-apt.gpg").write_bytes(self.public_key)
        (self.root / "assets/discord-apt.gpg.asc").write_bytes(self.ascii_key)
        (self.root / "assets/signing-key.fingerprint").write_text(self.fingerprint + "\n")
        (self.root / "manifests").mkdir()
        for channel, package in CHANNELS.items():
            manifest = {}
            for version in ("1.0.1", "1.0.2"):
                filename = f"{package}-{version}.deb"
                manifest[filename] = f"https://downloads.example.invalid/{channel}/{version}/Discord.deb"
                self.make_deb(filename, package, version)
            (self.root / "manifests" / f"{channel}_packages.json").write_text(json.dumps(manifest))
        build_metadata(self.root)
        self.sign()

    def make_deb(self, filename, package, version):
        with tempfile.TemporaryDirectory(dir=self.root, prefix="package-") as temporary:
            build = Path(temporary)
            (build / "DEBIAN").mkdir()
            (build / "DEBIAN/control").write_text(
                f"Package: {package}\nVersion: {version}\nArchitecture: amd64\nMaintainer: Test <test@example.invalid>\nDescription: Test fixture\n"
            )
            payload = build / f"usr/share/{package}"
            payload.mkdir(parents=True)
            (payload / "payload").write_text(f"{package} {version}\n")
            subprocess.run(["dpkg-deb", "--build", "--root-owner-group", str(build), str(self.pool / filename)],
                           capture_output=True, check=True, timeout=30)

    def sign(self):
        self.gpg("--pinentry-mode", "loopback", "--passphrase", "", "--local-user", self.fingerprint,
                 "--armor", "--detach-sign", "--output", str(self.debian / "Release.gpg"), str(self.debian / "Release"))
        self.sign_inrelease(self.debian / "Release")

    def sign_inrelease(self, source):
        self.gpg("--pinentry-mode", "loopback", "--passphrase", "", "--local-user", self.fingerprint,
                 "--clearsign", "--output", str(self.debian / "InRelease"), str(source))

    def test_publishes_exact_snapshot_and_excludes_private_or_stale_files(self):
        for name in (".signing/fake-private-key", ".venv/fake-local-file", ".git/fake-config", "unexpected.txt", "debian/pool/stale.deb"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("Unselected test data")
        # A stale invalid .deb and old metadata must not affect a fresh index.
        build_metadata(self.root)
        output = self.root / "site"
        with patch("requests.get", side_effect=AssertionError("Staging must not access the network")):
            stage_snapshot(self.root, output)
        expected = {*PUBLIC_FILES.values(), *(f"debian/{name}" for name in METADATA), *(f"debian/pool/{name}" for name in publication_packages(self.root))}
        actual = {str(path.relative_to(output)) for path in output.rglob("*") if path.is_file()}
        self.assertEqual(actual, expected | {PUBLICATION_MARKER})
        self.assertTrue({"discord.sources", "discord-apt.gpg", "discord-apt.gpg.asc", "signing-key.fingerprint"} <= actual)
        self.assertFalse(any(name.startswith(("assets/", "scripts/", "manifests/")) for name in actual))
        sources = {public_name: source_name for source_name, public_name in PUBLIC_FILES.items()}
        for name in expected:
            self.assertEqual((output / name).read_bytes(), (self.root / sources.get(name, name)).read_bytes())
            self.assertFalse((output / name).is_symlink())
        self.assertEqual(json.loads((output / PUBLICATION_MARKER).read_text()), {"schema": 1, "snapshot": snapshot_id(self.root)})
        release = control_records((output / "debian/Release").read_text())[0]
        for algorithm in ("SHA256", "SHA512"):
            self.assertEqual({line.split()[-1] for line in release[algorithm].splitlines() if line.strip()}, {"Packages", "Packages.gz"})

    def test_corruption_or_missing_files_prevent_any_publication(self):
        package = next(iter(selected_packages(self.root)))
        cases = {
            "package digest": (f"pool/{package}", lambda data: bytes([data[0] ^ 1]) + data[1:]),
            "package size": (f"pool/{package}", lambda data: data[:-1]),
            "missing package": (f"pool/{package}", None),
            "package index": ("Packages", lambda data: data.replace(b"Description", b"DescriptioN", 1)),
            "compressed index": ("Packages.gz", lambda data: data + b"corrupt"),
            "release signature": ("Release.gpg", lambda data: b"invalid signature"),
            "clearsigned release": ("InRelease", lambda data: data.replace(b"Architectures: amd64", b"Architectures: arm64")),
            "missing clearsigned release": ("InRelease", None),
            "signed release": ("Release", lambda data: data + b"Unexpected: tampering\n"),
            "compressed release": ("Release.gz", lambda data: gzip.compress(b"stale Release", mtime=0)),
        }
        for name, (relative, mutate) in cases.items():
            with self.subTest(name=name):
                source = self.debian / relative
                before = source.read_bytes()
                if mutate is None:
                    source.unlink()
                else:
                    source.write_bytes(mutate(before))
                output = self.root / "site"
                with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                    stage_snapshot(self.root, output)
                self.assertFalse(output.exists())
                self.assertEqual(list(self.root.glob(".discord-site-*")), [])
                source.write_bytes(before)

    def test_manifest_and_signed_index_must_describe_the_same_set(self):
        path = self.root / "manifests/stable_packages.json"
        manifest = json.loads(path.read_text())
        manifest.pop(next(iter(manifest)))
        path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "Unexpected or duplicate indexed package"):
            stage_snapshot(self.root, self.root / "site")
        self.assertFalse((self.root / "site").exists())

    def test_signature_must_match_the_configured_full_fingerprint(self):
        (self.root / "assets/signing-key.fingerprint").write_text("0" * 40 + "\n")
        for signature in ("Release.gpg", "InRelease"):
            with self.subTest(signature=signature), self.assertRaisesRegex(ValueError, "does not match signing-key.fingerprint"):
                verify_signature(self.root, signature)
        with self.assertRaisesRegex(ValueError, "does not match signing-key.fingerprint"):
            stage_snapshot(self.root, self.root / "site")
        self.assertFalse((self.root / "site").exists())

    def test_validly_signed_inrelease_with_different_content_is_rejected(self):
        different = self.root / "different-release"
        different.write_bytes((self.debian / "Release").read_bytes() + b"Label: Different snapshot\n")
        self.sign_inrelease(different)
        with self.assertRaisesRegex(ValueError, "InRelease content does not match Release"):
            stage_snapshot(self.root, self.root / "site")
        self.assertFalse((self.root / "site").exists())

    def test_rebuild_keeps_existing_date_signature_and_metadata_when_unchanged(self):
        before = {name: ((self.debian / name).read_bytes(), (self.debian / name).stat().st_mtime_ns) for name in METADATA}
        with patch("scripts.repository.datetime") as clock:
            clock.now.return_value = datetime.now(timezone.utc) + timedelta(days=1)
            build_metadata(self.root)
        after = {name: ((self.debian / name).read_bytes(), (self.debian / name).stat().st_mtime_ns) for name in METADATA}
        self.assertEqual(before, after)

    def test_make_reuses_valid_signatures_and_repairs_invalid_or_missing_signatures(self):
        interpreter = self.root / ".venv/bin/python"
        interpreter.parent.mkdir(parents=True)
        interpreter.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
        interpreter.chmod(0o755)
        signatures = ("Release.gpg", "InRelease")
        cases = ((None, False, "sign"), ("Release.gpg", False, "debian/Release.gpg"),
                 ("InRelease", False, "debian/InRelease"), ("InRelease", True, "sign"))
        for damaged, missing, target in cases:
            before = {name: ((self.debian / name).read_bytes(), (self.debian / name).stat().st_mtime_ns) for name in signatures}
            if damaged:
                if missing:
                    (self.debian / damaged).unlink()
                else:
                    (self.debian / damaged).write_text("invalid signature")
            result = subprocess.run(["make", target], cwd=self.root,
                                    env={**os.environ, "GNUPGHOME": str(self.key_home), "KEY_PASSPHRASE": ""},
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in signatures:
                verify_signature(self.root, name)
                if name != damaged:
                    signature = self.debian / name
                    self.assertEqual((signature.read_bytes(), signature.stat().st_mtime_ns), before[name])
        result = subprocess.run(["make", "stage"], cwd=self.root, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = self.root / "site"
        self.assertTrue((output / "discord-apt.gpg").is_file())
        self.assertEqual(json.loads((output / PUBLICATION_MARKER).read_text()), {"schema": 1, "snapshot": snapshot_id(self.root)})

    def test_existing_publication_directory_is_preserved(self):
        output = self.root / "site"
        output.mkdir()
        marker = output / "keep.txt"
        marker.write_text("existing output")
        with self.assertRaisesRegex(ValueError, "already exists"):
            stage_snapshot(self.root, output)
        self.assertEqual(marker.read_text(), "existing output")

    @unittest.skipUnless(shutil.which("apt-get"), "APT compatibility check requires apt-get")
    def test_apt_prefers_inrelease_without_detached_signature_fallback(self):
        output = self.root / "site"
        stage_snapshot(self.root, output)
        result, lists = self.apt_update(output)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("W:", result.stderr)
        names = {path.name for path in lists.iterdir()}
        self.assertTrue(any(name.endswith("_InRelease") for name in names))
        self.assertFalse(any(name.endswith(("_Release", "_Release.gpg")) for name in names))
        self.assertTrue(any("Packages" in name for name in names))
        self.assertNotRegex(result.stdout, r"(?m)^Ign:\d+ .*InRelease")

    @unittest.skipUnless(shutil.which("apt-get"), "APT compatibility check requires apt-get")
    def test_apt_can_still_use_release_and_detached_signature(self):
        output = self.root / "site"
        stage_snapshot(self.root, output)
        (output / "debian/InRelease").unlink()
        result, lists = self.apt_update(output)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("W:", result.stderr)
        self.assertTrue(any(path.name.endswith("_Release") for path in lists.iterdir()))

    @unittest.skipUnless(shutil.which("apt-get"), "APT compatibility check requires apt-get")
    def test_apt_full_variants_require_fonts_switch_exclusively_and_allow_other_channels(self):
        self.make_deb("fonts.deb", "fonts-noto-color-emoji", "1.0.0")
        dependency_repository = self.root / "dependencies"
        dependency_repository.mkdir()
        font = dependency_repository / "fonts.deb"
        (self.pool / "fonts.deb").rename(font)
        index = subprocess.run(["dpkg-scanpackages", "."], cwd=dependency_repository, capture_output=True, check=True, timeout=30).stdout
        (dependency_repository / "Packages").write_bytes(index)
        output = self.root / "site"
        stage_snapshot(self.root, output)
        result, _ = self.apt_update(output, dependency_repository)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        def simulate(installed, *packages):
            status = ""
            for archive in installed:
                control = subprocess.run(["dpkg-deb", "--field", str(archive)], capture_output=True, check=True, timeout=30).stdout.decode()
                status += control.rstrip() + "\nStatus: install ok installed\n\n"
            (self.root / "isolated-apt/status").write_text(status)
            return subprocess.run([*self.apt_command, "--simulate", "install", *packages], env=self.apt_environment,
                                  capture_output=True, text=True, timeout=30)

        result = simulate([], "discord-full")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Inst fonts-noto-color-emoji ", result.stdout)
        self.assertIn("Inst discord-full ", result.stdout)
        self.assertNotIn("Inst discord ", result.stdout)
        result = simulate([self.pool / "discord-1.0.1.deb"], "discord-full")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Remv discord ", result.stdout)
        self.assertIn("Inst discord-full ", result.stdout)
        installed = [self.pool / f"discord-full-1.0.1+full{FULL_REVISION}.deb", font]
        result = simulate(installed, "discord=1.0.2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Remv discord-full ", result.stdout)
        self.assertIn("Inst discord ", result.stdout)
        result = simulate(installed, "discord", "discord-full-")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Remv discord-full ", result.stdout)
        self.assertIn("Inst discord ", result.stdout)
        result = simulate(installed, "discord-full")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"Inst discord-full [1.0.1+full{FULL_REVISION}] (1.0.2+full{FULL_REVISION}", result.stdout)
        for package in CHANNELS.values():
            with self.subTest(conflict=package):
                result = simulate([], f"{package}=1.0.2", f"{package}-full")
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        result = simulate([], "discord-full", "discord-canary-full", "discord-ptb")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for package in ("discord-full", "discord-canary-full", "discord-ptb"):
            self.assertIn(f"Inst {package} ", result.stdout)

    def apt_update(self, output, dependency_repository=None):
        apt = self.root / "isolated-apt"
        (apt / "lists/partial").mkdir(parents=True)
        (apt / "cache/archives/partial").mkdir(parents=True)
        (apt / "status").write_text("")
        (apt / "apt.conf.d").mkdir()
        (apt / "empty.conf").write_text("")
        config = apt / "apt.conf"
        config.write_text(f'Dir::Etc "{apt}";\nDir::Etc::main "empty.conf";\nDir::Etc::parts "apt.conf.d";\n')
        sources = apt / "sources.list"
        sources.write_text(f"deb [arch=amd64 signed-by={output / 'discord-apt.gpg'}] {output.as_uri()}/debian/ ./\n")
        if dependency_repository is not None:
            with sources.open("a") as source:
                source.write(f"deb [trusted=yes arch=amd64] {dependency_repository.as_uri()}/ ./\n")
        options = {
            "Dir::Etc::sourcelist": sources, "Dir::Etc::sourceparts": "-", "Dir::State::lists": apt / "lists",
            "Dir::State::status": apt / "status", "Dir::Cache": apt / "cache", "Dir::Cache::pkgcache": "",
            "Dir::Cache::srcpkgcache": "", "Dir::Log": apt, "Debug::NoLocking": "true", "APT::Sandbox::User": str(os.getuid()),
        }
        command = ["apt-get"]
        for name, value in options.items():
            command.extend(["-o", f"{name}={value}"])
        self.apt_command = command
        self.apt_environment = {**os.environ, "APT_CONFIG": str(config)}
        result = subprocess.run([*command, "update"], env=self.apt_environment,
                                capture_output=True, text=True, timeout=30)
        return result, apt / "lists"


class SelectionValidationTests(unittest.TestCase):
    def test_rejects_duplicate_or_unsafe_index_paths(self):
        expected = {"discord-1.0.1.deb"}
        for filename in ("../discord-1.0.1.deb", "pool/../discord-1.0.1.deb", "/pool/discord-1.0.1.deb", "pool/other.deb"):
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                package_records(f"Filename: {filename}\n", expected)
        record = "Filename: pool/discord-1.0.1.deb\n"
        with self.assertRaises(ValueError):
            package_records(record + "\n" + record, expected)

    def test_rejects_filename_collisions_between_channels(self):
        with tempfile.TemporaryDirectory(prefix="discord-manifest-test-") as temporary:
            root = Path(temporary)
            (root / "manifests").mkdir()
            for channel in CHANNELS:
                (root / "manifests" / f"{channel}_packages.json").write_text(json.dumps({"discord-1.0.1.deb": "https://example.invalid/Discord.deb"}))
            with self.assertRaisesRegex(ValueError, "multiple channels"):
                selected_packages(root)


if __name__ == "__main__":
    unittest.main()
