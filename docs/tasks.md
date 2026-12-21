# Maintenance tasks

- [ ] Reduce unnecessary work: defer indexing-tool setup and integration tests on unchanged scheduled runs, reuse verified packages across runs, and
  evaluate HTTP session reuse and HEAD requests for release discovery. Keep cache verification and publication recovery intact.
- [ ] Clean up the repository root: group maintenance scripts, release manifests, and supporting assets into suitable subdirectories. Keep only
  necessary entry points and conventional project files at the root. Update imports, workflows, Make targets, tests, documentation, and snapshot
  input paths together; preserve public installation and APT URLs through the publication layout.
