SIGNING_KEY_FINGERPRINT := $(strip $(shell cat signing-key.fingerprint))

debian/Packages: debian/pool/*.deb
	cd debian && dpkg-scanpackages --multiversion . > Packages

debian/Packages.gz: debian/Packages
	cd debian && gzip -9c Packages > Packages.gz

debian/Release: debian/Packages debian/Packages.gz
	cd debian && apt-ftparchive release . > Release

debian/Release.gz: debian/Release
	cd debian && gzip -9c Release > Release.gz

debian/Release.gpg: debian/Release signing-key.fingerprint
	@cd debian && printf '%s\n' "$$KEY_PASSPHRASE" | gpg --batch --yes --pinentry-mode loopback --passphrase-fd 0 -abs -o Release.gpg --local-user "$(SIGNING_KEY_FINGERPRINT)" Release

.venv/bin/python:
	uv venv

sync: .venv/bin/python requirements.txt
	uv pip sync --strict requirements.txt

requirements.txt: requirements.in .venv/bin/python
	uv pip compile requirements.in -o requirements.txt --python-version 3.14

force_get_new_package: sync
	.venv/bin/python get_new_package.py --force

get_new_package: sync
	.venv/bin/python get_new_package.py
