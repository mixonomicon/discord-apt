# Discord APT repository

An independent APT repository for Discord, maintained by
[mixonomicon](https://github.com/mixonomicon) at
[mixonomicon/discord-apt](https://github.com/mixonomicon/discord-apt).
It provides Discord's official Debian packages for the Stable, PTB, and Canary
channels. The Discord packages remain the property of Discord.

## License and attribution

The repository code is licensed under the GNU Affero General Public License,
version 3; see [LICENSE](LICENSE). Original copyright notices and historical
changelog entries are preserved. See [CONTRIBUTORS](CONTRIBUTORS) for the original
author and other contributors. Discord's packages are distributed under their own
terms, as described in [debian/pool/README.md](debian/pool/README.md).

## Usage instructions

1. Download the file https://mixonomicon.github.io/discord-apt/discord-repo_1.3_all.deb and install it (e.g. `sudo apt install ./discord-repo_1.3_all.deb` or whatever graphical tool you use for .deb files)
   * Note this uses a [debian.sources](https://wiki.debian.org/SourcesList#debian.sources_format) format repo entry, but all modern versions of apt should support this. This repo doesn't support anything that this doesn't work with.
2. `sudo apt-get update`
3. Install the desired version

| Version | Command                               |
| ------- | ------------------------------------- |
| Stable  | `sudo apt-get install discord`        |
| PTB     | `sudo apt-get install discord-ptb`    |
| Canary  | `sudo apt-get install discord-canary` |

Report issues and submit pull requests at
[mixonomicon/discord-apt](https://github.com/mixonomicon/discord-apt).

When migrating from the original repository, install this fork's `discord-repo`
package to replace its source and signing key. If upgrading from version 1.1 or
earlier, also remove the obsolete `/etc/apt/sources.list.d/discord.list` entry.
Check that `/etc/apt/sources.list.d/discord.sources` uses the mixonomicon URL
before running `apt-get update`.

## Disabling Discord's built-in update check

Discord has a built-in update check that runs on startup. If a new version has been released but your system hasn't picked it up via `apt` yet, Discord will prompt you to update manually and won't let you proceed without doing so. To disable this check, add the following to `~/.config/discord/settings.json`:

```json
"SKIP_HOST_UPDATE": true
```

This allows Discord to start even when a newer version is available, with updates arriving during the next regular `apt` update cycle.

## Manual update instructions

This should not be needed, as `.github/workflows/update.yml` should do this, but just in case..

1. `uv sync`
2. `uv run get_new_package.py`
   - If this says `All already downloaded` (exit code 2), there's nothing to do further.
3. Export `KEY_PASSPHRASE` with the passphrase for this repository's signing key.
4. `make debian/Release.gpg`, which should regenerate all the other files.
5. Commit, push, etc and the Github Pages automation will deal with the rest.

## Repository signing and hosting

This fork uses its own signing key with the identity
`Gray Wolf Discord Apt Repository <mixonomicon@users.noreply.github.com>`.
The address identifies the key and does not receive email. The public key is
available as `discord-apt.gpg` and `discord-apt.gpg.asc`; its fingerprint is in
`signing-key.fingerprint`.

Enable GitHub Pages with GitHub Actions as the publishing source in
`mixonomicon/discord-apt`, and configure these repository Actions secrets:

- `MY_TOKEN`: a token permitted to push update commits to this repository and
  trigger its publishing workflow.
- `PRIVATE_KEY`: the base64-encoded private signing key.
- `KEY_PASSPHRASE`: the private signing key's passphrase.

The locally generated key, protected exports, passphrase, and revocation
certificate are stored in the ignored `.signing/` directory. Back up that
directory securely; it must never be published. For local signing with this key:

```sh
export GNUPGHOME="$PWD/.signing/gnupg"
export KEY_PASSPHRASE="$(cat .signing/key-passphrase)"
```

The initial `PRIVATE_KEY` secret value is in `.signing/private-key.base64`, and
the `KEY_PASSPHRASE` secret value is in `.signing/key-passphrase`.

The key expires after two years. Renew or replace it and update the public key,
fingerprint, installer, and GitHub secrets before it expires.

## discord-repo build

1. cd `discord-repo`
2. `fakeroot ./debian/rules binary`

`fonts-noto-color-emoji` is a dependency for full-colour emojis. The discord packages really should depend on that, but apparently don't for some reason.
