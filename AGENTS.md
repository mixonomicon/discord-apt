# Project instructions

These instructions apply throughout this repository. Read this file before working, then inspect the relevant source files for details.

## Keeping these instructions useful

- Keep `AGENTS.md` at or below **32,000 UTF-8 bytes**. This is a hard ceiling, not a target; prefer a much smaller file.
- Describe the project's current state, context, and working rules. Update existing sections when the project changes and remove obsolete information.
- Do not append session logs, completed-task lists, dated progress reports, change histories, or transcripts. Use Git history when history matters.
- Keep `CLAUDE.md` as a reference to this file; maintain shared instructions here.
- Reference authoritative project files instead of duplicating information that changes frequently, such as dependency versions and release numbers.

## Purpose and ownership

- This is `mixonomicon/discord-apt`, independently maintained by `mixonomicon`. Its public repository URL is
  `https://github.com/mixonomicon/discord-apt`, and its APT endpoint is `https://mixonomicon.github.io/discord-apt/debian/`.
- Rehost Discord's official Stable, PTB, and Canary Debian packages unchanged. The application packages are downloaded binaries; they are not built,
  unpacked, patched, or repacked here.
- The supported application architecture is currently `amd64` (x86-64).
- Users configure APT through manual instructions or `install.sh`. There is no repository-configuration `.deb` package or Debian packaging directory.
- The repository code is AGPLv3; Discord's binaries retain their own terms. Preserve `LICENSE`, original notices in `COPYRIGHT`, and credit in
  `CONTRIBUTORS`. List copyright entries newest to oldest and include `https://github.com/mixonomicon` beside the maintainer's handle.

## Engineering approach

- Keep source and Markdown files at roughly 150 characters per line. Wrap prose and code at natural boundaries; allow longer lines for URLs, generated
  data, or content whose syntax or meaning would be damaged by wrapping. Keep an orphaned trailing line of roughly 20 characters or fewer on the
  preceding line, allowing a small overrun of the preferred width when needed.
- Evaluate inherited choices on simplicity, reliability, security, and maintenance cost. Consider worthwhile alternatives, including alternatives to
  the current tooling and workflow structure. Explain material tradeoffs.
- Keep changes focused on the user's objective and preserve unrelated work in the working tree. Make improvements concrete and reviewable.
- Prefer clear, small implementations and meaningful checks. Scale testing to the behavior and risk of the change; documentation-only edits do not
  need a full application test run.
- Report what changed, what was verified, and any remaining limitations. Distinguish local changes from committed, pushed, or deployed changes.

## Project map

| File or directory | Responsibility |
| --- | --- |
| `README.md` | User setup, maintenance, signing, and hosting instructions |
| `install.sh` | POSIX shell installer for the repository configuration |
| `discord.sources` | Public Deb822 APT source configuration |
| `discord-apt.gpg.asc` | Standalone ASCII public key used by installation |
| `discord-apt.gpg` | Binary public key used to verify repository signatures |
| `signing-key.fingerprint` | Full fingerprint selected for repository signing |
| `get_new_package.py` | Discover official releases, update manifests, download packages |
| `stable_packages.json`, `ptb_packages.json`, `canary_packages.json` | Retained package filenames and official download URLs |
| `debian/pool/` | Downloaded application `.deb` files, ignored by Git |
| `debian/Packages`, `Packages.gz`, `Release`, `Release.gpg`, `Release.gz` | Generated, tracked APT metadata under `debian/` |
| `Makefile` | Index generation, signing, environment synchronization, and tests |
| `pyproject.toml`, `uv.lock`, `.tool-versions` | Python dependencies and current toolchain configuration |
| `tests/test_install.py` | Isolated installer behavior tests |
| `.github/workflows/` | Release update and GitHub Pages deployment workflows |
| `.github/renovate.json5` | Current dependency update policy |

## Python environment and local checks

- Run Python scripts and tests with the repository's **`.venv`**, never the system Python. Use `.venv/bin/python` explicitly or `uv run` with this project.
- Create or synchronize the environment with `uv sync --frozen`. Keep `.venv/` and Python caches Git-ignored. Test helper subprocesses must use
  `sys.executable` so they inherit the selected interpreter.
- The current project requires Python 3.14 or newer. Consult `pyproject.toml`, `uv.lock`, and `.tool-versions` for exact requirements and pins.
- Keep the dependency declarations and lockfile consistent when changing dependencies. Do not edit the lockfile's package hashes by hand.
- Run commands from the repository root:

  ```sh
  uv sync --frozen
  make test
  sh -n install.sh
  git diff --check
  ```

- `make test` invokes `.venv/bin/python -m unittest discover -s tests -v`. Installer tests mock system commands and use temporary directories. They do
  not require root, network access, or changes to the host's APT configuration.
- Do not run `install.sh` against the developer machine just to validate a code change. Use isolated tests for privileged operations and failure cases.

## Installation behavior

- `install.sh` configures the repository and refreshes APT indexes. Users choose which Discord channel to install afterward.
- The script requires root and an `amd64` system. It downloads the public key over HTTPS into a temporary directory and checks its pinned SHA-256
  checksum before purging the obsolete helper package or replacing APT files.
- It purges any remaining `discord-repo` package/configuration first, then writes `/etc/apt/keyrings/discord-apt.asc` and
  `/etc/apt/sources.list.d/discord.sources` with mode `0644`.
- Preserve repeatable installation, temporary-file cleanup, failure reporting, and unrelated repositories' configurations. A failed download or
  checksum check must not remove an existing setup.
- Keep the source configuration embedded in `install.sh`, the standalone `discord.sources`, and the README example consistent. The `Signed-By` path
  must match the installed key path.

## Package update and publishing flow

1. `.github/workflows/update.yml` runs on pushes, manual dispatch, and a three-hour schedule. It imports the signing key and prepares the toolchain.
2. `get_new_package.py` queries Discord's official download endpoints for all three channels. It currently retains three versions per channel, as
   defined by `MAX_PACKAGES`, and downloads them into `debian/pool/` when updates exist.
3. Exit code `2` means no new releases; it is an expected no-op. Exit code `0` means the download/update path completed. Other failures must be surfaced.
4. The Makefile builds `Packages` with package checksums, compresses it, creates `Release` with index checksums, and signs `Release` as `Release.gpg`.
   `Release.gz` has a separate target and is not a dependency of the signing target; keep compressed metadata consistent when regenerating it.
5. The update workflow commits manifests and generated metadata. Application `.deb` files remain excluded from Git.
6. `.github/workflows/pages.yml` runs on pushes to `main` and manual dispatch. It verifies the committed signature, runs the downloader with
   `--force`, and uploads the repository contents, including downloaded binaries, to Pages.

`MY_TOKEN` currently authenticates bot pushes so they can trigger publishing. `PRIVATE_KEY` and `KEY_PASSPHRASE` supply signing credentials. Consult
the workflow files for their actual use; do not assume remote settings or secret availability from local configuration alone.

### Current implementation limitations

- Pages discovers releases again after the committed index was signed. A new upstream release between these stages can leave published files
  inconsistent with that index. Publishing the exact signed package set is a priority.
- The downloader does not validate HTTP status for package bodies, use request timeouts, validate downloaded Debian files, or write downloads
  atomically. Existing files are trusted by existence; `--force` does not replace them.
- Newly discovered filenames omit channel names, so equal version numbers from different channels can collide in the shared pool.
- The downloader executes at module import time. Isolate its side effects when testing; a normal import performs network requests and can write files.
- The update workflow has no concurrency control and runs on all push branches. The current Renovate configuration disables minor/patch updates and
  broadly enables automerge. These choices remain open to review.

Update this section as these limitations are resolved; do not accumulate a record of past fixes.

## Signing material and generated artifacts

- The signing identity is `Gray Wolf Discord Apt Repository <mixonomicon@users.noreply.github.com>`. The address is a non-receiving identity. Read the
  fingerprint from `signing-key.fingerprint` rather than selecting a key by its display name.
- `.signing/` contains private key material, protected exports, the passphrase, and revocation material. Keep it ignored and out of published
  artifacts. Access secrets only when needed for an authorized signing or configuration task; never print them in chat, logs, diffs, or instruction files.
- The public `.gpg`/`.asc` keys and `signing-key.fingerprint` are tracked. A key change requires updating both exports, the fingerprint file, the
  README fingerprint, the installer's key checksum/comment, repository signatures, and the relevant GitHub secrets. Preserve licensing and attribution throughout.
- Verify a repository signature with:

  ```sh
  gpgv --keyring "$PWD/discord-apt.gpg" debian/Release.gpg debian/Release
  ```

- Regenerate affected APT metadata together when the package set changes. Ensure indexes describe the actual bytes being published. Avoid modifying or
  re-signing generated artifacts for unrelated documentation/source changes.
- The hosting workflow currently uploads the repository root. Keep private, local, and temporary material out of committed files and publication inputs.
