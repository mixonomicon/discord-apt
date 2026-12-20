SIGNING_KEY_FINGERPRINT := $(strip $(shell cat signing-key.fingerprint))

.PHONY: sync download get_new_package test metadata sign stage

metadata: .venv/bin/python
	.venv/bin/python repository.py build

debian/Release.gpg debian/InRelease: sign

sign: metadata signing-key.fingerprint
	@if ! .venv/bin/python repository.py verify-signature >/dev/null 2>&1; then \
		cd debian && printf '%s\n' "$$KEY_PASSPHRASE" | \
		gpg --batch --yes --pinentry-mode loopback --passphrase-fd 0 -abs -o Release.gpg --local-user "$(SIGNING_KEY_FINGERPRINT)" Release; \
	fi
	@if ! .venv/bin/python repository.py verify-signature --signature InRelease >/dev/null 2>&1; then \
		cd debian && printf '%s\n' "$$KEY_PASSPHRASE" | \
		gpg --batch --yes --pinentry-mode loopback --passphrase-fd 0 --clearsign -o InRelease --local-user "$(SIGNING_KEY_FINGERPRINT)" Release; \
	fi

.venv/bin/python:
	uv venv

sync:
	uv sync --frozen

download: sync
	.venv/bin/python get_new_package.py --download-only

get_new_package: sync
	.venv/bin/python get_new_package.py

test: .venv/bin/python
	.venv/bin/python -m unittest discover -s tests -v

stage: .venv/bin/python
	.venv/bin/python repository.py stage
