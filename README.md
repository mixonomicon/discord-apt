# Discord APT repository

An independent APT repository for Discord, maintained by [mixonomicon](https://github.com/mixonomicon) at
[mixonomicon/discord-apt](https://github.com/mixonomicon/discord-apt). It provides Discord's official Debian packages for the Stable, PTB, and Canary
channels, plus optional `-full` variants that require emoji fonts. Discord's application files remain unchanged and retain Discord's terms.

## License and attribution

The repository code is licensed under the GNU Affero General Public License, version 3; see [LICENSE](LICENSE). Original copyright notices are
preserved in [COPYRIGHT](COPYRIGHT). See [CONTRIBUTORS](CONTRIBUTORS) for the original author and other contributors. Discord's packages are
distributed under their own terms, as described in [debian/pool/README.md](debian/pool/README.md).

## Usage instructions

This repository supports Debian-based systems with APT and an `amd64` (x86-64) architecture. Choose either setup method below, then install your
desired Discord channel. Both methods use a Deb822 `.sources` entry and a repository-specific key in `/etc/apt/keyrings/`.

Both methods require `curl` and HTTPS certificate support. If needed, install them with `sudo apt-get install curl ca-certificates`.

### Manual setup

If you previously installed the `discord-repo` helper package, purge it before setting up the repository manually:

```sh
sudo apt-get purge discord-repo
```

Download the public signing key and source configuration:

```sh
curl -fsSLO https://mixonomicon.github.io/discord-apt/discord-apt.gpg.asc
curl -fsSLO https://mixonomicon.github.io/discord-apt/discord.sources
```

After both downloads succeed, install the files and refresh the package index:

```sh
sudo install -d -m 0755 /etc/apt/keyrings
sudo install -m 0644 discord-apt.gpg.asc /etc/apt/keyrings/discord-apt.asc
sudo install -m 0644 discord.sources /etc/apt/sources.list.d/discord.sources
sudo apt-get update
```

The [source configuration](https://mixonomicon.github.io/discord-apt/discord.sources) is:

```text
Types: deb
URIs: https://mixonomicon.github.io/discord-apt/debian/
Suites: ./
Architectures: amd64
Signed-By: /etc/apt/keyrings/discord-apt.asc
```

The signing key fingerprint is:

```text
8618 4487 82A0 1BDE 04E2 2B0E 110D 9DB1 F476 542A
```

The key expires on December 16, 2036. If your installed copy expires in 2028, download and run the latest `install.sh` or repeat the manual setup
before December 15, 2028. The fingerprint is unchanged. Running `apt-get update` alone does not refresh the key file.

### Setup with install.sh

Download and review [install.sh](install.sh), then run it with root privileges:

```sh
curl -fsSLO https://mixonomicon.github.io/discord-apt/install.sh
less install.sh
sudo sh ./install.sh
```

The script requires `curl`, verifies the downloaded key's checksum, installs the repository configuration, and runs `apt-get update`. It also purges
any old `discord-repo` helper package or its leftover package configuration before replacing its files. Rerunning the script updates the same files.

If you added an older Discord source manually, remove its duplicate entry before using either setup method. Other repositories' configurations are left unchanged.

### Install Discord

| Channel | Official package | Full variant with emoji fonts |
| --- | --- | --- |
| Stable | `sudo apt-get install discord` | `sudo apt-get install discord-full` |
| PTB | `sudo apt-get install discord-ptb` | `sudo apt-get install discord-ptb-full` |
| Canary | `sudo apt-get install discord-canary` | `sudo apt-get install discord-canary-full` |

Each full variant adds a required dependency on `fonts-noto-color-emoji` and replaces the official package for the same channel. The full and
official variants of that channel cannot be installed together. Different channels can coexist, for example `discord-full` and `discord-canary`.
Full variants receive updates through APT under their own package names.

To switch back to an official package, explicitly remove its full variant in the same transaction, for example:

```sh
sudo apt-get install discord discord-full-
```

Report issues and submit pull requests at [mixonomicon/discord-apt](https://github.com/mixonomicon/discord-apt).

With an official package, you can also install `fonts-noto-color-emoji` separately for full-colour emoji support.

## Disabling Discord's built-in update check

Discord has a built-in update check that runs on startup. If a new version has been released but your system hasn't picked it up via `apt` yet,
Discord will prompt you to update manually and won't let you proceed without doing so. To disable this check, add the following to
`~/.config/discord/settings.json`:

```json
"SKIP_HOST_UPDATE": true
```

This allows Discord to start even when a newer version is available, with updates arriving during the next regular `apt` update cycle.

## Manual update instructions

The release workflow normally handles updates. To build a snapshot locally, install `dpkg-dev`, binutils, GnuPG, and `make`, then:

1. `uv sync --frozen` to create or update the project `.venv`.
2. `.venv/bin/python -m scripts.get_new_package`
   - Exit code 2 means no new releases were selected. To download the saved manifests anyway, use
     `.venv/bin/python -m scripts.get_new_package --download-only`; this does not query the latest-release endpoints.
3. Configure the signing key and export `KEY_PASSPHRASE` as described below.
4. `make sign` to build the full variants, generate all metadata, and sign both `Release.gpg` and `InRelease`. Unchanged metadata retains its date
   and valid signatures. The existing `make debian/Release.gpg` target also generates both formats.
5. `make stage` to copy and verify the publication snapshot in a fresh `site/` directory. It refuses to overwrite an existing output directory;
   choose another with `.venv/bin/python -m scripts.repository stage --output /path/to/fresh-directory`.
6. Review and commit the channel manifests and generated metadata, then push to `main`. The release workflow builds and deploys a verified snapshot.

Run these commands from the repository root. Maintenance modules live in `scripts/`, retained release manifests in `manifests/`, and public signing
keys, the fingerprint, and source configuration in `assets/`. Staging maps those assets to their existing public paths; installation URLs stay the same.

### Automated publication

`.github/workflows/update.yml` handles pushes to `main`, manual dispatch on `main`, and scheduled checks every three hours. One concurrency group
serializes the entire build and deployment. Queued runs check out current `main`; a concurrent push that prevents the metadata commit from being
pushed also prevents that run from publishing.

The build job queries each channel's latest-release endpoint once and retains up to three versions per channel. A separate download step fetches
exactly the URLs saved in those manifests. New package filenames include the channel where applicable; existing manifest filenames are preserved.
Only selected originals and their generated full variants enter the new index, so stale files in a local pool do not enter a release.

When publication is needed, the workflow restores downloaded `.deb` files from GitHub Actions Cache. The cache key hashes the selected manifests;
a fallback to the previous selection lets unchanged packages be reused when a release arrives. Every restored package is validated, even on an
exact cache hit. Missing or invalid files are downloaded again. After all selected packages pass validation, CI uses `--download-only --prune` to
remove unselected `.deb` files and saves a new cache before signing and deployment. Local downloads retain unselected files unless `--prune` is
explicitly requested. Only the selected original packages are cached; full variants are generated afterward. Metadata and signing material are
excluded. Cache failures do not prevent publication.

Discovery and downloads use connection and read timeouts, and HTTP errors stop the build. Each download stays in a temporary directory until
`dpkg-deb` verifies its package name, version, architecture, and payload archive. Validation reads the archive without extracting files or running
package scripts. Cached files undergo the same checks; invalid files are fetched again. Only validated downloads replace their destination, so a
failed replacement preserves the existing file and removes temporary data.

For packages already described by the tracked `Packages` index, cached and newly fetched bytes must also match its size and SHA-256. New versions
have no previously recorded checksum; their first download relies on HTTPS and archive/identity checks. These checks do not establish publisher
authenticity or detect every change to a well-formed archive. Official package bytes remain unchanged throughout this process.

`scripts/full_packages.py` generates one full variant for each retained original. It rewrites the control metadata while preserving the original
compressed application payload byte-for-byte; it neither extracts application files nor runs package scripts. Existing dependencies, recommendations,
control scripts, and notices are preserved. Full variants add the font dependency and matching-channel `Provides`, `Conflicts`, and `Replaces` fields;
their maintainer is mixonomicon, with the original maintainer retained in `Original-Maintainer`.

Full versions append `+full1` to the original version. The packaging revision is defined by `FULL_REVISION` in `scripts/full_packages.py` and must be
bumped when changing a published recipe. Builds are deterministic for the same inputs, reuse identical outputs, and refuse changed bytes for a full
version already recorded in `Packages`. Package contents and checksums therefore stay stable across publication retries.

The build job creates `Packages`, `Packages.gz`, `Release`, `Release.gz`, `Release.gpg`, and `InRelease`. `Release` describes the two package indexes;
it never includes a checksum of itself. `InRelease` combines that metadata with a readable signature, which APT prefers. The detached `Release.gpg`
signature remains available for compatibility.

Before uploading, staging verifies both signatures and their full fingerprints, confirms the metadata recovered from `InRelease` exactly matches
`Release`, and checks index checksums, compressed metadata, and every indexed package's size and SHA-256. A failure prevents publication.

The `site/` artifact contains only the APT metadata, selected packages, public keys, installation files, and public documentation listed in
`scripts/repository.py`. The deployment job publishes that exact artifact. It does not check out the source, discover releases, download packages, or sign
anything. Application packages are never committed to Git. Official packages are published unchanged alongside the full variants.

Scheduled checks without new releases skip publication only when the live `publication.json` marker matches the expected snapshot. The marker is
generated inside the verified artifact and is never committed. Its identity covers public files, signed metadata, manifests, and build inputs;
package checksums in `Packages` bind the downloaded binaries to that identity.

A failed deployment leaves the old marker in place. A missing, different, invalid, or unreachable marker causes the next three-hour check to retry
publication, even without a new Discord release. Once the matching marker is served, unchanged scheduled checks skip again. This check creates no
Git commits. Pushes and manual runs always attempt publication; unchanged package metadata and signatures are reused.

Release selection and the live-marker check run before indexing-tool installation and tests. An unchanged scheduled run with a matching marker
skips those steps and all package-cache work. Pushes, manual runs, and scheduled publication attempts run the full tests before downloading or signing.

Retries reuse validated cached packages where available and fetch missing files from the saved URLs. The cache can be evicted or unavailable, so
retained packages must remain downloadable upstream for a build without a usable cache. An unavailable or stale marker can cause an extra
publication attempt; uncertainty never counts as success. You can manually run the workflow to retry before the next scheduled check.

## Local checks

Use the project virtual environment for Python scripts and tests:

```sh
uv sync --frozen
make test
```

Tests require `dpkg-dev`, binutils (`ar`), GnuPG, and `make` for repository integration checks. They use mocked HTTP requests, disposable Debian
packages, and a temporary test signing key. An APT compatibility check uses only temporary configuration, state, and cache directories with a local file source.
It checks both preferred `InRelease` use and detached-signature fallback. APT simulations check full-variant dependencies, conflicts, switching,
upgrades, and channel coexistence. Installer tests mock system commands. Tests do not require root, access the network, use the production private
key, or change the machine's APT setup.

## Repository signing and hosting

This fork uses its own signing key with the identity `Gray Wolf Discord Apt Repository <mixonomicon@users.noreply.github.com>`. The address identifies
the key and does not receive email. The public key and fingerprint are tracked in `assets/` as `discord-apt.gpg`, `discord-apt.gpg.asc`, and
`signing-key.fingerprint`. Published copies remain at the site root.

Enable GitHub Pages with GitHub Actions as the publishing source in `mixonomicon/discord-apt`, and configure these repository Actions secrets:

- `PRIVATE_KEY`: the base64-encoded private signing key.
- `KEY_PASSPHRASE`: the private signing key's passphrase.

The build job uses the automatic `GITHUB_TOKEN` with `contents: write` to commit manifests and signed metadata to `main`. Repository policies and
branch rules must permit those pushes. Deployment happens in the same workflow, so a separate personal access token (`MY_TOKEN`) is not needed.
The deploy job has Pages and OIDC permissions and receives no signing secrets.

The locally generated key, protected exports, passphrase, and revocation certificate are stored in the ignored `.signing/` directory. Back up that
directory securely; it must never be published. For local signing with this key:

```sh
export GNUPGHOME="$PWD/.signing/gnupg"
export KEY_PASSPHRASE="$(cat .signing/key-passphrase)"
```

The local `PRIVATE_KEY` export is in `.signing/private-key.base64`, and the `KEY_PASSPHRASE` value is in `.signing/key-passphrase`.
After importing the private key, the workflow merges the signed expiry from `assets/discord-apt.gpg`. Extending the same key keeps the fingerprint
and GitHub secrets valid. Refresh both public exports, the installer checksum, and the protected local backups together when renewing the key.
