"""Build full variants by changing control metadata and preserving the original compressed application payload."""

import copy
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

from scripts.repository import CHANNELS, check_file, command_output, control_records, selected_packages


FULL_REVISION = 1  # Bump when a published recipe changes; never reuse a version for different package bytes.
EMOJI_PACKAGE = "fonts-noto-color-emoji"
MAINTAINER = "mixonomicon <mixonomicon@users.noreply.github.com>"


def full_selection(root: Path) -> dict[str, tuple[str, str, str]]:
    """Map each generated filename to its original filename, channel package name, and upstream version."""
    originals = selected_packages(root)
    variants = {}
    for channel, package in CHANNELS.items():
        for original in json.loads((root / "manifests" / f"{channel}_packages.json").read_text()):
            version = original.rsplit("-", 1)[-1].removesuffix(".deb")
            filename = f"{package}-full-{version}+full{FULL_REVISION}.deb"
            if filename in originals or filename in variants:
                raise ValueError(f"Full package filename collision: {filename}")
            variants[filename] = (original, package, version)
    return variants


def full_control(contents: bytes, package: str, version: str) -> bytes:
    text = contents.decode("utf-8")
    records = control_records(text)
    if len(records) != 1 or any(records[0].get(field) != value for field, value in
                                (("Package", package), ("Version", version), ("Architecture", "amd64"))):
        raise ValueError(f"Unexpected original package identity: {package} {version} amd64")
    original = records[0]
    changes = {
        "Package": f"{package}-full",
        "Version": f"{version}+full{FULL_REVISION}",
        "Maintainer": MAINTAINER,
        "Original-Maintainer": original.get("Original-Maintainer", original["Maintainer"]),
    }
    for field, value in (("Depends", EMOJI_PACKAGE), ("Provides", f"{package} (= {version})"), ("Conflicts", package), ("Replaces", package)):
        previous = " ".join(original.get(field, "").split())
        changes[field] = previous if value in [item.strip() for item in previous.split(",")] else ", ".join(filter(None, (previous, value)))
    description = original["Description"]
    title, separator, body = description.partition("\n")
    changes["Description"] = f"{title} (with emoji fonts)" + (separator + body if separator else "")
    for field, value in changes.items():
        # Preserve all fields outside the explicit variant metadata, including multiline descriptions.
        pattern = rf"^{re.escape(field)}:[^\n]*(?:\n[ \t][^\n]*)*"
        replacement = f"{field}: " + value.replace("\n", "\n ")
        text, count = re.subn(pattern, lambda match: replacement, text, flags=re.MULTILINE)
        if not count:
            text = text.rstrip("\n") + "\n" + replacement + "\n"
    return (text.rstrip("\n") + "\n").encode("utf-8")


def build_full_package(source: Path, destination: Path, package: str, version: str, record: dict[str, str] | None = None) -> None:
    """Rebuild only control.tar; no application files are extracted and no maintainer scripts are executed."""
    members = command_output(["ar", "t", str(source)], timeout=30).decode().splitlines()
    if (len(members) != 3 or members[0] != "debian-binary" or
            not re.fullmatch(r"control\.tar(?:\.(?:gz|xz|zst))?", members[1]) or
            not re.fullmatch(r"data\.tar(?:\.(?:gz|xz|zst|bz2|lzma))?", members[2])):
        raise ValueError(f"Unsupported Debian archive members in {source}: {members}")
    control = command_output(["dpkg-deb", "--ctrl-tarfile", str(source)], timeout=60)
    buffer = io.BytesIO()
    found = False
    with tarfile.open(fileobj=io.BytesIO(control), mode="r:") as original, tarfile.open(fileobj=buffer, mode="w:") as updated:
        for member in original:
            info = copy.copy(member)
            stream = original.extractfile(member) if member.isfile() else None
            if member.name.removeprefix("./") == "control":
                if found or stream is None:
                    raise ValueError(f"Missing, nonregular, or duplicate control file in {source}")
                contents = full_control(stream.read(), package, version)
                stream = io.BytesIO(contents)
                info.size = len(contents)
                found = True
            updated.addfile(info, stream)
    if not found:
        raise ValueError(f"Missing control file in {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{destination.name}-", dir=destination.parent) as directory:
        temporary = Path(directory)
        (temporary / "debian-binary").write_bytes(command_output(["ar", "p", str(source), "debian-binary"], timeout=30))
        (temporary / "control.tar.gz").write_bytes(gzip.compress(buffer.getvalue(), mtime=0))
        # Stream the existing compressed data member directly into the new archive, without recompression.
        with (temporary / members[2]).open("wb") as output:
            subprocess.run(["ar", "p", str(source), members[2]], stdout=output, stderr=subprocess.PIPE, check=True, timeout=120)
        for name in ("debian-binary", "control.tar.gz", members[2]):
            (temporary / name).chmod(0o644)  # ar stores member modes; the runner's umask must not change package bytes.
        archive = temporary / "full.deb"
        command_output(["ar", "qcD", str(archive), "debian-binary", "control.tar.gz", members[2]], cwd=temporary, timeout=120)
        command_output(["dpkg-deb", "--contents", str(archive)], timeout=120)
        if record is not None:
            check_file(archive, record["Size"], record["SHA256"])
        if destination.is_file() and not destination.is_symlink():
            with archive.open("rb") as new, destination.open("rb") as old:
                if hashlib.file_digest(new, "sha256").digest() == hashlib.file_digest(old, "sha256").digest():
                    return
        archive.chmod(0o644)
        archive.replace(destination)


def build_full_packages(root: Path) -> None:
    pool = root / "debian/pool"
    index = root / "debian/Packages"
    indexed = {record["Filename"]: record for record in control_records(index.read_text())} if index.exists() else {}
    for filename, (original, package, version) in full_selection(root).items():
        source = pool / original
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"Missing or nonregular original package: {source}")
        record = indexed.get(f"pool/{filename}") or indexed.get(f"./pool/{filename}")
        build_full_package(source.resolve(), pool / filename, package, version, record)
