# Discord APT repository

An independent APT repository for Discord, maintained by [mixonomicon](https://github.com/mixonomicon) at
[mixonomicon/discord-apt](https://github.com/mixonomicon/discord-apt). It provides Discord's official Debian packages for the Stable, PTB, and Canary
channels. The Discord packages remain the property of Discord.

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

The [source configuration](discord.sources) is:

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

| Version | Command                               |
| ------- | ------------------------------------- |
| Stable  | `sudo apt-get install discord`        |
| PTB     | `sudo apt-get install discord-ptb`    |
| Canary  | `sudo apt-get install discord-canary` |

Report issues and submit pull requests at [mixonomicon/discord-apt](https://github.com/mixonomicon/discord-apt).

For full-colour emoji support, you can also install `fonts-noto-color-emoji`.

## Disabling Discord's built-in update check

Discord has a built-in update check that runs on startup. If a new version has been released but your system hasn't picked it up via `apt` yet,
Discord will prompt you to update manually and won't let you proceed without doing so. To disable this check, add the following to
`~/.config/discord/settings.json`:

```json
"SKIP_HOST_UPDATE": true
```

This allows Discord to start even when a newer version is available, with updates arriving during the next regular `apt` update cycle.

## Manual update instructions

This should not be needed, as `.github/workflows/update.yml` should do this, but just in case..

1. `uv sync --frozen` to create or update the project `.venv`.
2. `.venv/bin/python get_new_package.py`
   - If this says `All already downloaded` (exit code 2), there's nothing to do further.
3. Export `KEY_PASSPHRASE` with the passphrase for this repository's signing key.
4. `make debian/Release.gpg`, which should regenerate all the other files.
5. Commit, push, etc and the Github Pages automation will deal with the rest.

## Local checks

Use the project virtual environment for Python scripts and tests:

```sh
uv sync --frozen
make test
```

The installer tests run with mocked system commands and temporary directories; they do not require root, access the network, or change the machine's APT setup.

## Repository signing and hosting

This fork uses its own signing key with the identity `Gray Wolf Discord Apt Repository <mixonomicon@users.noreply.github.com>`. The address identifies
the key and does not receive email. The public key is available as `discord-apt.gpg` and `discord-apt.gpg.asc`; its fingerprint is in
`signing-key.fingerprint`.

Enable GitHub Pages with GitHub Actions as the publishing source in `mixonomicon/discord-apt`, and configure these repository Actions secrets:

- `MY_TOKEN`: a token permitted to push update commits to this repository and trigger its publishing workflow.
- `PRIVATE_KEY`: the base64-encoded private signing key.
- `KEY_PASSPHRASE`: the private signing key's passphrase.

The locally generated key, protected exports, passphrase, and revocation certificate are stored in the ignored `.signing/` directory. Back up that
directory securely; it must never be published. For local signing with this key:

```sh
export GNUPGHOME="$PWD/.signing/gnupg"
export KEY_PASSPHRASE="$(cat .signing/key-passphrase)"
```

The initial `PRIVATE_KEY` secret value is in `.signing/private-key.base64`, and the `KEY_PASSPHRASE` secret value is in `.signing/key-passphrase`.

The key expires after two years. Renew or replace it and update the public key, fingerprint, fingerprint shown above, expected key checksum in
`install.sh`, and GitHub secrets before it expires.
