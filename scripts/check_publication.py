"""Confirm publication from the live snapshot marker; uncertainty must trigger another attempt."""

from pathlib import Path

import requests

from scripts.repository import PUBLICATION_MARKER, ROOT, snapshot_id


PUBLICATION_URL = f"https://mixonomicon.github.io/discord-apt/{PUBLICATION_MARKER}"


def is_published(root: Path) -> bool:
    try:
        expected = {"schema": 1, "snapshot": snapshot_id(root)}
    except FileNotFoundError as error:
        print(f"Snapshot input is missing; retrying publication: {error.filename}")
        return False
    try:
        response = requests.get(PUBLICATION_URL, timeout=(5, 15), headers={"Cache-Control": "no-cache"})
        response.raise_for_status()
        marker = response.json()
    except (requests.RequestException, ValueError) as error:
        print(f"Cannot confirm publication; retrying: {error}")
        return False
    if marker != expected:
        print("Published snapshot differs or its marker is invalid; retrying")
        return False
    print("The current snapshot is already published")
    return True


if __name__ == "__main__":
    raise SystemExit(0 if is_published(ROOT) else 1)
