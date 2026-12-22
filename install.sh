#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
set -eu

if [ "$#" -gt 0 ]; then
    case "$1" in
        -h|--help)
            printf 'Usage: sudo sh install.sh\nConfigure the Discord APT repository and refresh package indexes.\n'
            exit 0
            ;;
        *)
            printf 'Usage: sudo sh install.sh\n' >&2
            exit 1
            ;;
    esac
fi

if [ "$(id -u)" -ne 0 ]; then
    printf 'Run this script as root: sudo sh %s\n' "$0" >&2
    exit 1
fi

for command in curl dpkg dpkg-query apt-get install mktemp sha256sum; do
    if ! command -v "$command" >/dev/null 2>&1; then
        printf 'Required command not found: %s\n' "$command" >&2
        exit 1
    fi
done

if [ "$(dpkg --print-architecture)" != amd64 ]; then
    printf 'This repository supports amd64 (x86-64) systems only.\n' >&2
    exit 1
fi

repo_url=https://mixonomicon.github.io/discord-apt
# Signing key: 8618 4487 82A0 1BDE 04E2 2B0E 110D 9DB1 F476 542A (expires 2036-12-16)
expected_key_sha256=1fa7faab4fb5b7dcba5ebb661fd461082f114f50251969e9b1393c21e0bd174a
work_dir=$(mktemp -d)
trap 'rm -rf "$work_dir"' 0
trap 'exit 1' HUP INT TERM

curl --fail --silent --show-error --location --proto '=https' \
    --connect-timeout 15 --max-time 120 \
    --output "$work_dir/discord-apt.asc" "$repo_url/discord-apt.gpg.asc"

if ! printf '%s  %s\n' "$expected_key_sha256" "$work_dir/discord-apt.asc" \
    | sha256sum --check --status; then
    printf 'The downloaded signing key does not match the expected checksum.\n' >&2
    exit 1
fi

cat > "$work_dir/discord.sources" <<'EOF'
Types: deb
URIs: https://mixonomicon.github.io/discord-apt/debian/
Suites: ./
Architectures: amd64
Signed-By: /etc/apt/keyrings/discord-apt.asc
EOF

# Purge the old helper first so its conffile cleanup cannot remove our new source.
legacy_status=$(dpkg-query -W -f='${db:Status-Status}' discord-repo 2>/dev/null || true)
case "$legacy_status" in
    ''|not-installed) ;;
    *)
        printf 'Removing the obsolete discord-repo helper package...\n'
        dpkg --purge discord-repo
        ;;
esac

install -d -m 0755 /etc/apt/keyrings /etc/apt/sources.list.d
install -m 0644 "$work_dir/discord-apt.asc" /etc/apt/keyrings/discord-apt.asc
install -m 0644 "$work_dir/discord.sources" /etc/apt/sources.list.d/discord.sources

apt-get update
printf '\nDiscord APT repository configured.\n'
printf 'Install Stable with: apt-get install discord\n'
printf 'Other channels: apt-get install discord-ptb OR apt-get install discord-canary\n'
