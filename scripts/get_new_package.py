"""Discover releases once, or download exactly the versions already selected in Git."""

import argparse
import json
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

from packaging.version import Version
import requests

from scripts.repository import CHANNELS, ROOT, check_file, command_output, control_records, selected_packages


MAX_PACKAGES = 3
REQUEST_TIMEOUT = (10, 60)  # Connection timeout and maximum idle time between received chunks.
DOWNLOAD_URL = "https://discord.com/api/downloads/distributions/app/installers/latest?arch=x64&channel={channel}&platform=linux&format=deb"


def discover(root: Path) -> bool:
    """Resolve each channel once and save the complete selection after all queries succeed."""
    selected_packages(root)  # Reject ambiguous filenames before making changes.
    selections = {}
    changed = False
    for channel, package in CHANNELS.items():
        manifest = root / "manifests" / f"{channel}_packages.json"
        existing = json.loads(manifest.read_text())
        with requests.get(DOWNLOAD_URL.format(channel=channel), allow_redirects=False, timeout=REQUEST_TIMEOUT) as response:
            response.raise_for_status()
            url = response.headers["Location"]
        version = Version(urlsplit(url).path.split("/")[-2])
        # Preserve existing filenames; give new versions channel-specific names to avoid pool collisions.
        filename = next((name for name, old_url in existing.items() if old_url == url), f"{package}-{version}.deb")
        updated = {**existing, filename: url}
        names = sorted(updated, key=lambda name: Version(name.rsplit("-", 1)[-1].removesuffix(".deb")))
        retained = {name: updated[name] for name in names[-MAX_PACKAGES:]}
        changed = changed or retained != existing
        selections[manifest] = retained
    if changed:
        for manifest, retained in selections.items():
            manifest.write_text(json.dumps(retained, indent=2) + "\n")
    return changed


def validate_package(path: Path, package: str, version: str, record: dict[str, str] | None) -> None:
    """Read package metadata and the payload archive without extracting files or running package scripts."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or nonregular package: {path}")
    if record is not None:
        check_file(path, record["Size"], record["SHA256"])
    fields = control_records(command_output(["dpkg-deb", "--field", str(path), "Package", "Version", "Architecture"], timeout=60).decode())
    expected = {"Package": package, "Version": version, "Architecture": "amd64"}
    if fields != [expected]:
        raise ValueError(f"Unexpected package identity in {path}: expected {expected}, got {fields}")
    # Reading control fields alone would accept a package with a truncated or corrupt data archive.
    command_output(["dpkg-deb", "--contents", str(path)], timeout=120)


def download_selected(root: Path, *, prune: bool = False) -> None:
    """Download the saved selection without contacting any latest-release endpoint."""
    pool = root / "debian/pool"
    pool.mkdir(parents=True, exist_ok=True)
    selected = selected_packages(root)
    identities = {
        name: package for channel, package in CHANNELS.items()
        for name in json.loads((root / "manifests" / f"{channel}_packages.json").read_text())
    }
    index = root / "debian/Packages"
    indexed = {record["Filename"]: record for record in control_records(index.read_text())} if index.exists() else {}
    for filename, url in selected.items():
        destination = pool / filename
        package = identities[filename]  # The manifest defines the channel, including for legacy filenames.
        version = filename.rsplit("-", 1)[-1].removesuffix(".deb")
        record = indexed.get(f"pool/{filename}") or indexed.get(f"./pool/{filename}")
        if destination.exists() or destination.is_symlink():
            try:
                validate_package(destination, package, version, record)
            except ValueError as error:
                print(f"Replacing invalid cached {filename}: {error}")
            else:
                continue
        print("getting", filename)
        with tempfile.TemporaryDirectory(prefix=f".{filename}-", dir=pool) as temporary_directory:
            temporary = Path(temporary_directory) / filename
            with requests.get(url, stream=True, timeout=REQUEST_TIMEOUT) as response:
                response.raise_for_status()
                with temporary.open("wb") as output:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        output.write(chunk)
            validate_package(temporary, package, version, record)
            temporary.chmod(0o644)
            temporary.replace(destination)
    # Only prune after every selected package is valid. Local downloads keep old files unless explicitly requested.
    if prune:
        for path in pool.glob("*.deb"):
            if path.name not in selected:
                path.unlink()


def main(argv=None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--discover-only", action="store_true", help="save the latest release selection without downloading")
    mode.add_argument("--download-only", action="store_true", help="download the saved selection without discovering releases")
    parser.add_argument("--prune", action="store_true", help="remove unselected .deb files after a successful --download-only run")
    args = parser.parse_args(argv)
    if args.prune and not args.download_only:
        parser.error("--prune requires --download-only")
    if args.download_only:
        download_selected(root, prune=args.prune)
        return 0
    if not discover(root):
        print("All already selected")
        return 2
    if not args.discover_only:
        download_selected(root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
