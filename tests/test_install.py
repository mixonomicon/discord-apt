"""Exercise repository setup without root privileges, networking, or real APT changes."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MOCK_COMMAND = r'''
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

name = Path(sys.argv[0]).name
args = sys.argv[1:]
root = Path(os.environ["TEST_ROOT"])
with open(os.environ["TEST_LOG"], "a") as log:
    log.write(json.dumps([name, *args]) + "\n")

if name == "id":
    print(os.environ.get("TEST_UID", "0"))
elif name == "curl":
    if os.environ.get("TEST_DOWNLOAD_FAILURE"):
        sys.exit(22)
    destination = Path(args[args.index("--output") + 1])
    if os.environ.get("TEST_BAD_KEY"):
        destination.write_text("unexpected key contents")
    else:
        shutil.copyfile(os.environ["TEST_PUBLIC_KEY"], destination)
elif name == "dpkg-query":
    status = os.environ.get("TEST_LEGACY_STATUS")
    if not status:
        sys.exit(1)
    print(status, end="")
elif name == "dpkg":
    if args == ["--print-architecture"]:
        print(os.environ.get("TEST_ARCH", "amd64"))
    elif args == ["--purge", "discord-repo"]:
        if os.environ.get("TEST_PURGE_FAILURE"):
            sys.exit(1)
        for filename in ["discord.sources", "discord.list"]:
            (root / "etc/apt/sources.list.d" / filename).unlink(missing_ok=True)
    else:
        sys.exit("Unexpected dpkg invocation")
elif name == "install":
    mapped = [str(root / arg.lstrip("/")) if arg.startswith("/etc/") else arg
              for arg in args]
    subprocess.run([os.environ["TEST_REAL_INSTALL"], *mapped], check=True)
elif name == "apt-get":
    if args != ["update"]:
        sys.exit("Installer must only refresh indexes")
    sys.exit(int(os.environ.get("TEST_APT_STATUS", "0")))
else:
    sys.exit("Unexpected mock command")
'''


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="discord-install-test-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.system = self.directory / "system"
        self.bin = self.directory / "bin"
        self.bin.mkdir()
        self.work = self.directory / "work"
        self.work.mkdir()
        self.log = self.directory / "commands.jsonl"
        self.sources = self.system / "etc/apt/sources.list.d/discord.sources"
        self.key = self.system / "etc/apt/keyrings/discord-apt.asc"
        for name in ["id", "curl", "dpkg", "dpkg-query", "install", "apt-get"]:
            executable = self.bin / name
            executable.write_text(f"#!{sys.executable}\n{MOCK_COMMAND}")
            executable.chmod(0o755)
        self.environment = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "TMPDIR": str(self.work),
            "TEST_ROOT": str(self.system),
            "TEST_LOG": str(self.log),
            "TEST_PUBLIC_KEY": str(ROOT / "assets/discord-apt.gpg.asc"),
            "TEST_REAL_INSTALL": shutil.which("install"),
        }

    def run_installer(self, **overrides):
        result = subprocess.run(
            ["sh", str(ROOT / "install.sh")],
            env={**self.environment, **overrides},
            capture_output=True,
            text=True,
        )
        self.assertEqual(list(self.work.iterdir()), [], "Temporary files remain")
        return result

    def commands(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_setup_and_repeat_preserve_other_repositories(self):
        other = self.sources.with_name("other.sources")
        other.parent.mkdir(parents=True)
        other.write_text("unrelated repository")
        for _ in range(2):
            result = self.run_installer()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.key.read_bytes(), (ROOT / "assets/discord-apt.gpg.asc").read_bytes())
            self.assertEqual(self.sources.read_text(), (ROOT / "assets/discord.sources").read_text())
            self.assertEqual(self.key.stat().st_mode & 0o777, 0o644)
            self.assertEqual(self.sources.stat().st_mode & 0o777, 0o644)
            self.assertEqual(other.read_text(), "unrelated repository")
        self.assertEqual(self.commands().count(["apt-get", "update"]), 2)

    def test_requires_root_before_changing_system(self):
        result = self.run_installer(TEST_UID="1000")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("sudo", result.stderr)
        self.assertFalse(self.system.exists())

    def test_unsupported_architecture_stops_before_downloading(self):
        result = self.run_installer(TEST_ARCH="arm64")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(command[0] == "curl" for command in self.commands()))
        self.assertFalse(self.system.exists())

    def test_failed_or_invalid_download_preserves_existing_setup(self):
        self.sources.parent.mkdir(parents=True)
        self.sources.write_text("existing repository")
        for overrides in [{"TEST_DOWNLOAD_FAILURE": "1"}, {"TEST_BAD_KEY": "1"}]:
            with self.subTest(overrides=overrides):
                result = self.run_installer(TEST_LEGACY_STATUS="installed", **overrides)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.sources.read_text(), "existing repository")
                self.assertNotIn(["dpkg", "--purge", "discord-repo"], self.commands())
                self.assertFalse(self.key.exists())

    def test_legacy_package_is_purged_before_installing_new_config(self):
        for status in ["installed", "config-files", "unpacked", "half-configured"]:
            with self.subTest(status=status):
                self.sources.parent.mkdir(parents=True, exist_ok=True)
                self.sources.write_text("legacy repository")
                old_list = self.sources.with_name("discord.list")
                old_list.write_text("legacy list")
                self.log.unlink(missing_ok=True)
                result = self.run_installer(TEST_LEGACY_STATUS=status)
                self.assertEqual(result.returncode, 0, result.stderr)
                commands = self.commands()
                purge = commands.index(["dpkg", "--purge", "discord-repo"])
                first_install = next(i for i, command in enumerate(commands) if command[0] == "install")
                self.assertLess(purge, first_install)
                self.assertEqual(self.sources.read_text(), (ROOT / "assets/discord.sources").read_text())
                self.assertFalse(old_list.exists())

    def test_purge_failure_stops_before_replacing_existing_setup(self):
        self.sources.parent.mkdir(parents=True)
        self.sources.write_text("legacy repository")
        result = self.run_installer(TEST_LEGACY_STATUS="installed", TEST_PURGE_FAILURE="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.sources.read_text(), "legacy repository")
        self.assertFalse(self.key.exists())

    def test_failed_apt_update_reports_failure(self):
        result = self.run_installer(TEST_APT_STATUS="100")
        self.assertEqual(result.returncode, 100)
        self.assertNotIn("repository configured", result.stdout)


if __name__ == "__main__":
    unittest.main()
