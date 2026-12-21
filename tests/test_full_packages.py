"""Check control-only repacks using disposable packages, without running any package scripts."""

import hashlib
import io
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
import unittest

from scripts.full_packages import FULL_REVISION, build_full_package, full_control
from scripts.repository import CHANNELS, command_output, control_records


@unittest.skipUnless(all(shutil.which(tool) for tool in ("ar", "dpkg-deb")), "Full package tests require binutils and dpkg")
class FullPackageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="discord-full-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "original.deb"
        self.destination = self.root / "discord-full.deb"
        self.build = self.root / "build"
        (self.build / "DEBIAN").mkdir(parents=True)
        (self.build / "usr/share/discord").mkdir(parents=True)
        (self.build / "usr/share/discord/payload").write_bytes(b"Original Discord application bytes\x00\xff")
        (self.build / "usr/share/discord/executable").symlink_to("payload")
        (self.build / "DEBIAN/control").write_text(
            "Package: discord\nVersion: 1.0.1\nArchitecture: amd64\nMaintainer: Original <original@example.invalid>\n"
            "Depends: libc6 (>= 2.31),\n libnss3 | other-nss\nRecommends: optional-library\n"
            "Provides: old-compatibility\nConflicts: old-discord\nReplaces: old-discord\n"
            "Description: Chat application\n Original description and attribution.\n .\n Another paragraph.\n"
        )
        self.script = self.build / "DEBIAN/postinst"
        self.script.write_text(f"#!/bin/sh\ntouch '{self.root / 'script-was-executed'}'\n")
        self.script.chmod(0o755)
        (self.build / "DEBIAN/md5sums").write_text("Unchanged upstream checksum listing\n")
        command_output(["dpkg-deb", "--build", "--root-owner-group", str(self.build), str(self.source)], timeout=30)

    def test_payload_and_other_control_files_are_preserved_and_scripts_never_run(self):
        before = self.source.read_bytes()
        build_full_package(self.source, self.destination, "discord", "1.0.1")
        members = command_output(["ar", "t", str(self.source)]).decode().splitlines()
        self.assertEqual(command_output(["ar", "p", str(self.source), members[2]]),
                         command_output(["ar", "p", str(self.destination), members[2]]))
        control = command_output(["dpkg-deb", "--ctrl-tarfile", str(self.destination)])
        with tarfile.open(fileobj=io.BytesIO(control)) as archive:
            for name in ("postinst", "md5sums"):
                member = archive.getmember(f"./{name}")
                self.assertEqual(archive.extractfile(member).read(), (self.build / "DEBIAN" / name).read_bytes())
            self.assertEqual(archive.getmember("./postinst").mode, 0o755)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertFalse((self.root / "script-was-executed").exists())
        self.assertEqual(self.destination.stat().st_mode & 0o777, 0o644)

    def test_control_keeps_upstream_dependencies_and_adds_only_matching_channel_relationships(self):
        contents = (self.build / "DEBIAN/control").read_bytes()
        for package in CHANNELS.values():
            with self.subTest(package=package):
                original = contents.replace(b"Package: discord\n", f"Package: {package}\n".encode())
                fields = control_records(full_control(original, package, "1.0.1").decode())[0]
                self.assertEqual(fields["Package"], f"{package}-full")
                self.assertEqual(fields["Version"], f"1.0.1+full{FULL_REVISION}")
                self.assertEqual(fields["Depends"], "libc6 (>= 2.31), libnss3 | other-nss, fonts-noto-color-emoji")
                self.assertEqual(fields["Provides"], f"old-compatibility, {package} (= 1.0.1)")
                self.assertEqual(fields["Conflicts"], f"old-discord, {package}")
                self.assertEqual(fields["Replaces"], f"old-discord, {package}")
                self.assertEqual(fields["Original-Maintainer"], "Original <original@example.invalid>")
                self.assertEqual(fields["Recommends"], "optional-library")
                self.assertEqual(fields["Description"],
                                 "Chat application (with emoji fonts)\nOriginal description and attribution.\n.\nAnother paragraph.")

    def test_repeated_builds_have_identical_bytes_and_preserve_destination_timestamp(self):
        build_full_package(self.source, self.destination, "discord", "1.0.1")
        before = (self.destination.read_bytes(), self.destination.stat().st_mtime_ns)
        build_full_package(self.source, self.destination, "discord", "1.0.1")
        self.assertEqual((self.destination.read_bytes(), self.destination.stat().st_mtime_ns), before)
        self.destination.unlink()
        previous = os.umask(0o077)
        try:
            build_full_package(self.source, self.destination, "discord", "1.0.1")
        finally:
            os.umask(previous)
        self.assertEqual(self.destination.read_bytes(), before[0])

    def test_failed_repack_preserves_existing_destination_and_cleans_up(self):
        self.destination.write_bytes(b"previous package")
        with self.assertRaisesRegex(ValueError, "Unexpected original package identity"):
            build_full_package(self.source, self.destination, "discord-canary", "1.0.1")
        self.assertEqual(self.destination.read_bytes(), b"previous package")
        self.assertEqual(list(self.root.glob(".discord-full.deb-*")), [])

    def test_indexed_variant_bytes_cannot_change_without_a_revision_bump(self):
        build_full_package(self.source, self.destination, "discord", "1.0.1")
        contents = self.destination.read_bytes()
        record = {"Size": str(len(contents)), "SHA256": hashlib.sha256(contents).hexdigest()}
        (self.build / "usr/share/discord/payload").write_text("Changed application bytes")
        command_output(["dpkg-deb", "--build", "--root-owner-group", str(self.build), str(self.source)], timeout=30)
        with self.assertRaisesRegex(ValueError, "Size mismatch|SHA256 mismatch"):
            build_full_package(self.source, self.destination, "discord", "1.0.1", record)
        self.assertEqual(self.destination.read_bytes(), contents)
        self.assertEqual(list(self.root.glob(".discord-full.deb-*")), [])


if __name__ == "__main__":
    unittest.main()
