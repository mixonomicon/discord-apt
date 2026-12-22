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
- Rehost Discord's official Stable, PTB, and Canary Debian packages unchanged, alongside repository-generated `-full` variants. Full variants change
  control metadata and require `fonts-noto-color-emoji`; the original compressed application payload and other control files are preserved. Never
  compile or patch Discord's code, extract application files, or execute upstream package scripts during repacking.
- Each full variant provides, conflicts with, and replaces its matching official package; different channels can coexist. Preserve all upstream
  dependencies, recommendations, control scripts, and notices. Attribute full variants to mixonomicon and retain the original maintainer metadata.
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
| `docs/tasks.md` | Outstanding maintenance work |
| `install.sh` | POSIX shell installer for the repository configuration |
| `assets/discord.sources` | Public Deb822 APT source configuration |
| `assets/discord-apt.gpg.asc` | Standalone ASCII public key used by installation |
| `assets/discord-apt.gpg` | Binary public key used to verify repository signatures |
| `assets/signing-key.fingerprint` | Full fingerprint selected for repository signing |
| `scripts/get_new_package.py` | Discover official releases once or download the saved selection |
| `scripts/repository.py` | Build metadata, verify snapshots, and stage the publication allowlist |
| `scripts/check_publication.py` | Check the live marker before skipping an unchanged scheduled release |
| `scripts/full_packages.py` | Build deterministic full variants by changing control metadata while preserving the compressed payload |
| `manifests/*_packages.json` | Retained package filenames and official download URLs for each channel |
| `debian/pool/` | Downloaded originals and generated full `.deb` files, ignored by Git |
| `debian/Packages`, `Packages.gz`, `Release`, `Release.gpg`, `Release.gz`, `InRelease` | Generated, tracked APT metadata under `debian/` |
| `Makefile` | Index generation, signing, environment synchronization, and tests |
| `pyproject.toml`, `uv.lock`, `.tool-versions` | Python dependencies and current toolchain configuration |
| `tests/` | Isolated installer, release-selection, and repository integration tests |
| `.github/workflows/update.yml` | Serialized release build and Pages deployment jobs |
| `site/` | Ignored, verified publication snapshot; never upload the working tree |
| `site/publication.json` | Generated artifact identity; never committed to record deployment status |
| `.github/renovate.json5` | Current dependency update policy |

## Python environment and local checks

- Run Python scripts and tests with the repository's **`.venv`**, never the system Python. Use `.venv/bin/python` explicitly or `uv run` with this project.
- Create or synchronize the environment with `uv sync --frozen`. Keep `.venv/` and Python caches Git-ignored. Test helper subprocesses must use
  `sys.executable` so they inherit the selected interpreter.
- The current project requires Python 3.14 or newer. Consult `pyproject.toml`, `uv.lock`, and `.tool-versions` for exact requirements and pins.
- Keep the dependency declarations and lockfile consistent when changing dependencies. Do not edit the lockfile's package hashes by hand.
- Run maintenance commands as modules from the repository root, for example `.venv/bin/python -m scripts.get_new_package --discover-only`.
  Keep imports under the `scripts` package; do not add root-level wrappers or manipulate `sys.path` to find maintenance code.
- Run commands from the repository root:

  ```sh
  uv sync --frozen
  make test
  sh -n install.sh
  git diff --check
  ```

- `make test` invokes `.venv/bin/python -m unittest discover -s tests -v`. Installer tests mock system commands and use temporary directories. They do
  not require root, network access, or changes to the host's APT configuration.
- Repository integration tests require `dpkg-dev`, binutils (`ar`), GnuPG, and `make`. They build disposable packages and generate a temporary signing
  key, never use production signing material, and check APT compatibility with local file sources and temporary configuration, state, and caches.
  Simulate full-variant installation, replacement, conflicts, upgrades, and channel coexistence; never install test packages on the host.
- Do not run `install.sh` against the developer machine just to validate a code change. Use isolated tests for privileged operations and failure cases.

## Installation behavior

- `install.sh` configures the repository and refreshes APT indexes. Users choose which Discord channel to install afterward.
- The script requires root and an `amd64` system. It downloads the public key over HTTPS into a temporary directory and checks its pinned SHA-256
  checksum before purging the obsolete helper package or replacing APT files.
- It purges any remaining `discord-repo` package/configuration first, then writes `/etc/apt/keyrings/discord-apt.asc` and
  `/etc/apt/sources.list.d/discord.sources` with mode `0644`.
- Preserve repeatable installation, temporary-file cleanup, failure reporting, and unrelated repositories' configurations. A failed download or
  checksum check must not remove an existing setup.
- Keep the source configuration embedded in `install.sh`, `assets/discord.sources`, and the README example consistent. The `Signed-By` path
  must match the installed key path.

## Package update and publishing flow

1. `.github/workflows/update.yml` runs on pushes to `main`, manual dispatch on `main`, and a three-hour schedule. A workflow concurrency group
   serializes builds and deployments. Queued runs check out current `main`; failed metadata pushes stop publication.
2. `.venv/bin/python -m scripts.get_new_package --discover-only` queries each official channel endpoint once and saves up to `MAX_PACKAGES` versions
   per channel. Exit code `2` means no new releases; other failures propagate. An unchanged scheduled run skips only if `scripts/check_publication.py`
   confirms the matching live `publication.json` marker. Missing, invalid, different, or unreachable markers require another attempt; pushes and manual
   runs always attempt publication.
   Selection and the marker check precede indexing-tool installation and tests. Only publication attempts install those tools and run the full tests.
3. `.venv/bin/python -m scripts.get_new_package --download-only` downloads exactly the saved manifest selection into `debian/pool/`, without
   discovering releases. Running with no arguments discovers releases and downloads on a change; a no-op returns `2`. Imports do not perform network
   requests or writes.
   Discovery and downloads use connection/read timeouts; HTTP errors stop the run. Downloads go into temporary directories in the pool and replace
   their destination only after validation. `dpkg-deb` checks the channel's package name, selected version, `amd64` architecture, and payload archive
   without extracting files or running package scripts. Cached files undergo the same checks; invalid files are fetched again. When the existing
   `Packages` index describes a filename, both cached and fetched bytes must also match its size and SHA-256. Failed replacements preserve the old file.
   CI restores only `debian/pool/*.deb` from GitHub Actions Cache, keyed by the selected manifests with a prefix fallback to a previous selection.
   Always validate restored packages, including exact cache hits. CI uses `--download-only --prune` to remove unselected `.deb` files only after all
   selected packages are valid, then saves a new cache before signing or deployment. Pruning is opt-in locally. Cache errors do not block publication;
   unchanged scheduled runs skip cache work. Never cache metadata, signing material, or the repository root.
   The cache contains selected originals only; pruning removes derived packages before caching, and full variants are generated afterward.
4. `make sign` uses `scripts/repository.py` to build full variants, scan selected originals and their full variants, compress the index, and generate
   `Release` and `Release.gz` together. `scripts/full_packages.py` changes only the control archive and copies the compressed data archive unchanged.
   Full versions append `+fullN`, with `N` defined by `FULL_REVISION`. Bump that revision for recipe changes; never publish new bytes under an existing
   version. Existing indexed full variants must match their recorded size and SHA-256. Identical deterministic builds retain the output and its timestamp.
   `Release` contains SHA-256/SHA-512 checksums of `Packages` and `Packages.gz`, never itself. Both `Release.gpg` and clearsigned `InRelease` sign the
   same metadata; missing, invalid, or inconsistent signatures are regenerated. The existing `make debian/Release.gpg` target also signs both formats.
   Identical indexes retain the existing release date, metadata bytes, and valid signatures, including on documentation-only pushes.
5. `make stage` copies the explicit publication allowlist in `scripts/repository.py` into a fresh `site/` directory. It verifies both signatures and full
   fingerprints, requires recovered `InRelease` text to exactly match `Release`, and checks index checksums, compressed metadata, the exact set of
   manifest originals and generated full filenames, and every package's size and SHA-256 before exposing the directory.
   It refuses to replace an existing output directory; use `.venv/bin/python -m scripts.repository stage --output PATH` for another fresh destination.
   `PUBLIC_FILES` maps checkout source paths to public destinations: `assets/` files publish at the site root, keeping installation URLs unchanged.
   Snapshot identity hashes the copied public bytes using that mapping. Maintenance modules and manifests are build inputs, never public files.
6. The build job commits only manifests and generated metadata with `GITHUB_TOKEN`, then uploads the staged Pages artifact. Application `.deb` files
   remain excluded from Git. The deploy job publishes that artifact without source checkout, release discovery, package fetching, or signing secrets.
7. Staging generates `publication.json` inside the verified artifact. Its hash covers public files, signed metadata, manifests, and build inputs
   listed in `scripts/repository.py`; package checksums bind the binaries. The marker is excluded from its own hash. Neither publication checks nor
   retries create a separate status commit. A failed deployment remains eligible for scheduled retry until the matching marker is served.

`PRIVATE_KEY` and `KEY_PASSPHRASE` supply signing credentials. `GITHUB_TOKEN` needs permission to push metadata commits to `main`; repository policies
and branch rules must permit this. There is no dependency on a bot push triggering another workflow, and `MY_TOKEN` is not used. Consult the workflow
for actual permissions and secret use; do not assume remote settings or secret availability from local configuration alone.

### Current implementation limitations

- Packages absent from the existing index have no previously recorded checksum. Their first download relies on HTTPS and archive/identity checks;
  these checks cannot establish publisher authenticity or detect every change to a well-formed archive. Existing indexed bytes are pinned by SHA-256.
- Package caches can be evicted or unavailable. Retained packages must remain downloadable upstream for a build or retry without a usable cache.
  Unreachable or stale publication markers can cause extra publication attempts; they never cause a pending snapshot to be skipped.
- The current Renovate configuration disables minor/patch updates and broadly enables automerge. These choices remain open to review.

Update this section as these limitations are resolved; do not accumulate a record of past fixes.

## Signing material and generated artifacts

- The signing identity is `Gray Wolf Discord Apt Repository <mixonomicon@users.noreply.github.com>`. The address is a non-receiving identity. Read the
  fingerprint from `assets/signing-key.fingerprint` rather than selecting a key by its display name.
- `.signing/` contains private key material, protected exports, the passphrase, and revocation material. Keep it ignored and out of published
  artifacts. Access secrets only when needed for an authorized signing or configuration task; never print them in chat, logs, diffs, or instruction files.
- The public `.gpg`/`.asc` keys and `signing-key.fingerprint` are tracked under `assets/`. For an expiry extension, refresh both public exports, the
  installer checksum and comment, README dates, and protected local exports. Verify both repository signatures and the unchanged fingerprint.
  Actions merges the public certificate into the imported secret key so a renewal works with the existing secrets. Users must refresh their key file.
  Replacing the key also requires updating the fingerprint file, documented fingerprint, signing secrets, and repository signatures.
- Verify a repository signature with:

  ```sh
  gpgv --keyring "$PWD/assets/discord-apt.gpg" debian/Release.gpg debian/Release
  ```

- Verify `InRelease`, including its full signer fingerprint and agreement with `Release`, with
  `.venv/bin/python -m scripts.repository verify-signature --signature InRelease`. Keep both signing formats in metadata commits and publication inputs.
- Regenerate affected APT metadata together when the package set changes. Ensure indexes describe the actual bytes being published. Avoid modifying or
  re-signing generated artifacts for unrelated documentation/source changes.
- Publish only the verified `site/` artifact, using the allowlist in `scripts/repository.py`. Keep private, local, and temporary material out of
  committed files and publication inputs; do not replace the artifact with an upload of the repository root.
