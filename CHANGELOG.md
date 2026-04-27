# Changelog

All notable changes to Humanities Doc Toolkit (HDT) are documented in this file.

## v0.3.0 - 2026-04-27

### Added

- Added AIH-Infra positioning for HDT as a foundational CLI toolkit for humanities research workflows.
- Added package-internal configuration templates for first-run config bootstrap.
- Added full `hdt` interactive menu coverage for Renamer, Classifier, Classifier Apply, Sorter, ScholarMD, Translator, and Evaluator.
- Added ScholarMD workflows for Markdown migration and Markdown/docx compilation or decompilation.
- Added Translator workflows for Markdown segmentation, translation assistance, polishing, status tracking, consistency checking, and export.
- Added Evaluator workflows for OCR and structured-text quality assessment in ground-truth, spot-check, and compare modes.
- Added package data declarations for config templates, Translator profile examples, and Evaluator equivalent-character tables.
- Added smoke tests for CLI help commands, package resources, Translator state-file paths, and Evaluator minimal evaluation.

### Changed

- Updated package version to `0.3.0`.
- Updated project metadata and GitHub URLs for `AIH-Infra/humanities-doc-toolkit`.
- Expanded the README into a full user manual with module workflows, configuration notes, Agent usage boundaries, and repository hygiene rules.
- Updated the project license to Mozilla Public License 2.0 (MPL-2.0).
- Improved CLI help robustness by delaying heavy module imports until after argument parsing.
- Updated Translator state handling so `.translator-state.yaml` is stored next to the input file instead of depending on the current working directory.
- Added package resource loading for configuration templates so installed versions can bootstrap configs outside the source tree.

### Security

- Removed local runtime configurations from the release tree.
- Sanitized configuration examples so API keys use placeholder values only.
- Excluded local configs, API keys, Translator state files, logs, output directories, cache files, build artifacts, and sync-conflict files from the release repository.

### Validation

Validated locally with Python 3.12:

- `py -3.12 -m compileall src tests`
- `py -3.12 -m pytest -q tests`
- `py -3.12 -m pip install -e ".[dev]"`
- Secret and runtime-artifact scan
- Sync-conflict and Translator state-file scan

### Known limitations

- Translator currently supports chapter-level or long-form Markdown translation assistance. Full book-level translation remains a future enhancement.
- Tests cover smoke paths and local minimal workflows; real external API calls require user-provided service configuration and keys.
- HDT is a CLI toolkit and workflow base layer, not a full research platform or GUI application.
