SIGNING_KEY_FINGERPRINT := $(strip $(shell cat signing-key.fingerprint))

.PHONY: sync force_get_new_package get_new_package test

debian/Packages: debian/pool/*.deb
	cd debian && dpkg-scanpackages --multiversion . > Packages

debian/Packages.gz: debian/Packages
	cd debian && gzip -9c Packages > Packages.gz

debian/Release: debian/Packages debian/Packages.gz
	cd debian && apt-ftparchive release . > Release

debian/Release.gz: debian/Release
	cd debian && gzip -9c Release > Release.gz

debian/Release.gpg: debian/Release signing-key.fingerprint
	@cd debian && printf '%s\n' "$$KEY_PASSPHRASE" | \
		gpg --batch --yes --pinentry-mode loopback --passphrase-fd 0 -abs -o Release.gpg --local-user "$(SIGNING_KEY_FINGERPRINT)" Release

.venv/bin/python:
	uv venv

sync:
	uv sync --frozen

force_get_new_package: sync
	.venv/bin/python get_new_package.py --force

get_new_package: sync
	.venv/bin/python get_new_package.py

test: .venv/bin/python
	.venv/bin/python -m unittest discover -s tests -v
