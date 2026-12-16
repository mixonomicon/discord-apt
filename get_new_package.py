"""Discover releases once, or download exactly the versions already selected in Git."""

import argparse
import json
from pathlib import Path
import shutil
from urllib.parse import urlsplit

from packaging.version import Version
import requests

from repository import CHANNELS, ROOT, selected_packages


MAX_PACKAGES = 3
DOWNLOAD_URL = "https://discord.com/api/downloads/distributions/app/installers/latest?arch=x64&channel={channel}&platform=linux&format=deb"


def discover(root: Path) -> bool:
    """Resolve each channel once and save the complete selection after all queries succeed."""
    selected_packages(root)  # Reject ambiguous filenames before making changes.
    selections = {}
    changed = False
    for channel, package in CHANNELS.items():
        manifest = root / f"{channel}_packages.json"
        existing = json.loads(manifest.read_text())
        response = requests.get(DOWNLOAD_URL.format(channel=channel), allow_redirects=False)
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


def download_selected(root: Path) -> None:
    """Download the saved selection without contacting any latest-release endpoint."""
    pool = root / "debian/pool"
    pool.mkdir(parents=True, exist_ok=True)
    for filename, url in selected_packages(root).items():
        destination = pool / filename
        if destination.exists():
            continue
        print("getting", filename)
        with requests.get(url, stream=True) as response:
            with destination.open("wb") as output:
                shutil.copyfileobj(response.raw, output)


def main(argv=None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--discover-only", action="store_true", help="save the latest release selection without downloading")
    mode.add_argument("--download-only", action="store_true", help="download the saved selection without discovering releases")
    args = parser.parse_args(argv)
    if args.download_only:
        download_selected(root)
        return 0
    if not discover(root):
        print("All already selected")
        return 2
    if not args.discover_only:
        download_selected(root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
