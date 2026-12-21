"""Build APT metadata and stage one verified, self-contained publication snapshot."""

import argparse
from datetime import datetime, timezone
from email.utils import format_datetime
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
CHANNELS = {"stable": "discord", "ptb": "discord-ptb", "canary": "discord-canary"}
INDEXES = ("Packages", "Packages.gz")
METADATA = (*INDEXES, "Release", "Release.gz", "Release.gpg", "InRelease")
# Source paths map to public paths so checkout organization does not change installation URLs.
PUBLIC_FILES = {
    "README.md": "README.md",
    "LICENSE": "LICENSE",
    "COPYRIGHT": "COPYRIGHT",
    "CONTRIBUTORS": "CONTRIBUTORS",
    "install.sh": "install.sh",
    "assets/discord.sources": "discord.sources",
    "assets/discord-apt.gpg": "discord-apt.gpg",
    "assets/discord-apt.gpg.asc": "discord-apt.gpg.asc",
    "assets/signing-key.fingerprint": "signing-key.fingerprint",
    "debian/pool/README.md": "debian/pool/README.md",
}
PUBLICATION_MARKER = "publication.json"
BUILD_INPUTS = (
    "scripts/__init__.py", "scripts/repository.py", "scripts/get_new_package.py", "scripts/check_publication.py", "scripts/full_packages.py",
    "Makefile", "pyproject.toml", "uv.lock", ".tool-versions", ".github/workflows/update.yml",
)
SNAPSHOT_INPUTS = (
    *PUBLIC_FILES, *(f"debian/{name}" for name in METADATA), *(f"manifests/{channel}_packages.json" for channel in CHANNELS), *BUILD_INPUTS,
)


def snapshot_id(root: Path, publication_root: Path | None = None) -> str:
    """Identify the public bytes and the saved selection/build inputs, without reading ignored files."""
    public = {**PUBLIC_FILES, **{f"debian/{name}": f"debian/{name}" for name in METADATA}}
    digests = {}
    for name in SNAPSHOT_INPUTS:
        source = publication_root / public[name] if publication_root is not None and name in public else root / name
        digests[name] = hashlib.sha256(source.read_bytes()).hexdigest()
    # Package bytes are already bound to this identity by their SHA-256 entries in Packages.
    return hashlib.sha256(json.dumps(digests, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def selected_packages(root: Path) -> dict[str, str]:
    selected = {}
    for channel in CHANNELS:
        manifest = json.loads((root / "manifests" / f"{channel}_packages.json").read_text())
        if not isinstance(manifest, dict) or not manifest:
            raise ValueError(f"Empty or invalid {channel} manifest")
        for name, url in manifest.items():
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+_~-]*\.deb", name):
                raise ValueError(f"Invalid package filename: {name}")
            if not isinstance(url, str) or not url.startswith("https://"):
                raise ValueError(f"Invalid package URL: {url}")
            if name in selected:
                raise ValueError(f"Package filename occurs in multiple channels: {name}")
            selected[name] = url
    return selected


def publication_packages(root: Path) -> set[str]:
    # Import at runtime: variant construction also uses the shared selection and control parsers in this module.
    from scripts.full_packages import full_selection

    return set(selected_packages(root)) | set(full_selection(root))


def control_records(text: str) -> list[dict[str, str]]:
    records = []
    fields = {}
    previous = None
    for line in [*text.splitlines(), ""]:
        if not line:
            if fields:
                records.append(fields)
            fields = {}
            previous = None
        elif line[0].isspace():
            if previous is None:
                raise ValueError("Control field continuation without a field")
            fields[previous] += "\n" + line[1:]
        else:
            name, separator, value = line.partition(":")
            if not separator or name in fields:
                raise ValueError(f"Invalid or duplicate control field: {line}")
            fields[name] = value.lstrip()
            previous = name
    return records


def package_records(index: str, expected: set[str]) -> dict[str, dict[str, str]]:
    indexed = {}
    for record in control_records(index):
        filename = record["Filename"]
        name = filename.removeprefix("./").removeprefix("pool/")
        if filename not in (f"pool/{name}", f"./pool/{name}") or name not in expected or name in indexed:
            raise ValueError(f"Unexpected or duplicate indexed package: {filename}")
        indexed[name] = record
    if indexed.keys() != expected:
        raise ValueError(f"Package index does not match the selected manifests: {sorted(expected - indexed.keys())}")
    return indexed


def command_output(command: list[str], **kwargs) -> bytes:
    try:
        return subprocess.run(command, capture_output=True, check=True, **kwargs).stdout
    except subprocess.CalledProcessError as error:
        raise ValueError(f"{command[0]} failed: {error.stderr.decode().strip()}") from error


def build_metadata(root: Path) -> None:
    """Scan only selected packages; stale pool files and previous metadata cannot enter the new indexes."""
    from scripts.full_packages import build_full_packages

    build_full_packages(root)
    selected = publication_packages(root)
    debian = root / "debian"
    with tempfile.TemporaryDirectory(prefix="discord-index-") as temporary:
        scan = Path(temporary)
        (scan / "pool").mkdir()
        for name in selected:
            source = debian / "pool" / name
            if not source.is_file() or source.is_symlink():
                raise ValueError(f"Missing or nonregular package: {source}")
            (scan / "pool" / name).symlink_to(source.resolve())
        packages = command_output(["dpkg-scanpackages", "--multiversion", "pool"], cwd=scan)
    package_records(packages.decode(), set(selected))
    indexes = {"Packages": packages, "Packages.gz": gzip.compress(packages, mtime=0)}
    release = f"Date: {format_datetime(datetime.now(timezone.utc), usegmt=True)}\nArchitectures: amd64\n"
    for algorithm in ("sha256", "sha512"):
        release += f"{algorithm.upper()}:\n"
        for name, contents in indexes.items():
            digest = hashlib.new(algorithm, contents).hexdigest()
            release += f" {digest} {len(contents):16d} {name}\n"
    # Keep a snapshot's date and signature when only documentation or other source files changed.
    previous = debian / "Release"
    if previous.exists():
        old_release = previous.read_text()
        if old_release.startswith("Date: ") and old_release.partition("\n")[2] == release.partition("\n")[2]:
            release = old_release
    outputs = {**indexes, "Release": release.encode(), "Release.gz": gzip.compress(release.encode(), mtime=0)}
    for name, contents in outputs.items():
        destination = debian / name
        if not destination.exists() or destination.read_bytes() != contents:
            destination.write_bytes(contents)


def check_file(path: Path, size: str, digest: str, algorithm: str = "sha256") -> None:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or nonregular snapshot file: {path}")
    if path.stat().st_size != int(size):
        raise ValueError(f"Size mismatch: {path}")
    with path.open("rb") as source:
        actual = hashlib.file_digest(source, algorithm).hexdigest()
    if actual != digest:
        raise ValueError(f"{algorithm.upper()} mismatch: {path}")


def verify_signature(root: Path, signature: str = "Release.gpg", *, key_directory: Path | None = None) -> None:
    """Use checkout assets by default; staged verification explicitly selects the public key directory."""
    if signature not in ("Release.gpg", "InRelease"):
        raise ValueError(f"Unsupported signature format: {signature}")
    debian = root / "debian"
    keys = key_directory if key_directory is not None else root / "assets"
    expected = (keys / "signing-key.fingerprint").read_text().strip().upper()
    if not re.fullmatch(r"(?:[0-9A-F]{40}|[0-9A-F]{64})", expected):
        raise ValueError("Invalid signing-key.fingerprint")
    with tempfile.TemporaryDirectory(prefix="discord-verify-") as key_home:
        if signature == "InRelease":
            recovered = Path(key_home) / "Release"
            arguments = ["--output", str(recovered), str(debian / signature)]
        else:
            arguments = [str(debian / signature), str(debian / "Release")]
        status = command_output(
            ["gpgv", "--homedir", key_home, "--status-fd", "1", "--keyring", str((keys / "discord-apt.gpg").resolve()),
             *arguments],
        ).decode()
        if signature == "InRelease" and recovered.read_bytes() != (debian / "Release").read_bytes():
            raise ValueError("InRelease content does not match Release")
    signatures = [line.split() for line in status.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")]
    # VALIDSIG identifies both the signing key and, when signing with a subkey, its primary key.
    if not any(expected in (fields[2], fields[-1]) for fields in signatures):
        raise ValueError(f"{signature} signature does not match signing-key.fingerprint")


def verify_snapshot(root: Path, expected: set[str]) -> None:
    """Verify a publication tree, where public signing assets live at its root."""
    debian = root / "debian"
    verify_signature(root, key_directory=root)
    verify_signature(root, "InRelease", key_directory=root)
    releases = control_records((debian / "Release").read_text())
    if len(releases) != 1:
        raise ValueError("Expected one Release record")
    for algorithm in ("sha256", "sha512"):
        indexed = set()
        for line in releases[0][algorithm.upper()].splitlines():
            if not line.strip():
                continue
            digest, size, name = line.split()
            if name not in INDEXES or name in indexed:
                raise ValueError(f"Unexpected or duplicate Release entry: {name}")
            check_file(debian / name, size, digest, algorithm)
            indexed.add(name)
        if indexed != set(INDEXES):
            raise ValueError("Release does not describe both package indexes")
    for name in ("Packages", "Release"):
        if gzip.decompress((debian / f"{name}.gz").read_bytes()) != (debian / name).read_bytes():
            raise ValueError(f"Compressed metadata mismatch: {name}.gz")
    for name, record in package_records((debian / "Packages").read_text(), expected).items():
        check_file(debian / "pool" / name, record["Size"], record["SHA256"])


def stage_snapshot(root: Path, output: Path) -> None:
    """Copy an explicit allowlist, verify the copied bytes, then expose the completed directory."""
    if output.exists() or output.is_symlink():
        raise ValueError(f"Publication directory already exists: {output}; choose a fresh directory")
    selected = publication_packages(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".discord-site-", dir=output.parent) as temporary:
        staged = Path(temporary)
        files = {
            **PUBLIC_FILES,
            **{f"debian/{name}": f"debian/{name}" for name in METADATA},
            **{f"debian/pool/{name}": f"debian/pool/{name}" for name in selected},
        }
        for source_name, public_name in files.items():
            source = root / source_name
            if source.is_symlink() or not source.is_file():
                raise ValueError(f"Missing or nonregular publication file: {source}")
            destination = staged / public_name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            destination.chmod(0o644)
        verify_snapshot(staged, set(selected))
        marker = {"schema": 1, "snapshot": snapshot_id(root, staged)}
        (staged / PUBLICATION_MARKER).write_text(json.dumps(marker, indent=2) + "\n")
        (staged / PUBLICATION_MARKER).chmod(0o644)
        staged.chmod(0o755)
        staged.rename(output)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "stage", "verify-signature"))
    parser.add_argument("--output", type=Path, default=ROOT / "site")
    parser.add_argument("--signature", choices=("Release.gpg", "InRelease"), default="Release.gpg")
    args = parser.parse_args(argv)
    if args.command == "build":
        build_metadata(ROOT)
    elif args.command == "stage":
        stage_snapshot(ROOT, args.output.resolve())
    else:
        verify_signature(ROOT, args.signature)


if __name__ == "__main__":
    main()
