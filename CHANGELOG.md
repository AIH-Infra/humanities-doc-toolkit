# Changelog

All notable changes to Humanities Doc Toolkit (HDT) are documented in this file.

## Unreleased

- License HDT as a whole under AGPL-3.0-only. See NOTICE for attribution, origin and network source obligations. Preserve the original MIT notice in LICENSE-MIT.

## v0.5.0 - 2026-12-10

HDT adds book-length translation workflows, safer batch renaming, a service worker, and PDF text-layer inspection.

### Added

- `hdt.core`: editions (`personal`, `service`), `run_job` (one job entry for both), JSONL events, `run_manifest.json` (version, model, prompt fingerprints, input hashes, usage; secrets redacted).
- `hdt-worker`: service-edition entry for the AIH-Infra literature gateway. Paths are confined to the job workspace (journals are checked before undo), AI services are whitelisted, jobs have token and worker caps. Exit codes 0 / 3 / 1 / 2 = ok / partial / error / rejected.
- Unified AI client (`hdt.common.ai_client`): `ChatResult` with finish reason, truncation flag and usage; error kinds (transient, rate limit, auth, bad request, bad response, config); exponential backoff and `Retry-After`; keys retired on 401/403; `temperature: null` omits the field.
- Renamer: per-run journal (`--journal`) and `--undo JOURNAL` (never overwrites); circuit breaker `max_consecutive_ai_failures`; `ai_attempts`; per-file progress hook.
- Translator: automatic QA per segment (`review` status with reasons), `hdt translator qa` (re-check without model calls), `--segments` re-translation of any status, `--force` for `init`, `--workers`, `max_job_tokens`, per-document lock with heartbeat, `polished` status and `drafts` history.
- Automated tests use a local OpenAI-compatible fake server for AI workflows.

### Changed

- Translator segments by Markdown paragraph: hard-wrapped lines are joined (with de-hyphenation), page-split paragraphs are joined across `{N}` / `---` markers, and page markers, rules and lone images pass through untranslated.
- Translator output is aligned by `[[Sn]]` tags instead of `===` separators. Truncated, mis-tagged or skewed batches are retried, then split in halves; a segment that still fails is marked `failed` and retried on the next run. Auth and config errors stop the run.
- Translator state: one file per document (`.<name>.translator-state.yaml`, the old shared file is still read if it belongs to the document), atomic save after every batch, content-hash resync after source edits (unmatched translations kept in `orphans`).
- Polish keeps the previous text in `drafts`, rejects a polish whose QA is worse, and retries then splits batches whose reply lacks tags (seen with gpt-6-luna); prompt worded for humanities publishing.
- `hdt-worker` looks for tool configs next to the global config (not the current directory) and falls back to built-in defaults for translator.
- `init` default output is `<name>_translated.md` (was `_bilingual.md`, which export overwrote); language pair and threshold now come from `translator.yaml` unless given.
- `--json` keeps stdout to a single JSON object (progress goes to stderr) in `hdt` and `hdt-renamer`.

### Fixed

- Renamer: failures no longer move or rename the original file; names are sanitized (reserved names, trailing dots, 240-byte cap); years 1400 onward accepted; placeholder values matched as whole values; moves never overwrite.
- Translator: parallel export hard-coded zh/en; marker regex rejected language tags such as `zh-Hans`; the first wrapped body line after a heading was taken as an author line and left untranslated; QA merged numbers across ", " and flagged bibliography entries, short citations and decades.

### Translation and service limitations

- Footnotes continued across a page are not joined; "See" in footnotes is sometimes left in English.
- Front matter `title` is not translated.
- Classifier and Sorter only received the shared-client and service-pool patches; their search and classification design is unchanged.

### PDF, ScholarMD, and other improvements

- Added `hdt pdf-layers` and `hdt.pdf_quality.layers`: classify each PDF as `native`, `ocr_invisible_only` (a scan carrying an invisible OCR layer), `mixed_layers` (visible text plus an invisible layer) or `image_only`, and optionally write a copy with the invisible (render mode 3) text removed. The input is read-only and existing outputs are never overwritten. `hdt pdf-quality` is unchanged.
- Added `HDT_CONFIG_DIR` and a per-user config directory fallback (`%APPDATA%\hdt`, `$XDG_CONFIG_HOME/hdt` or `~/.config/hdt`) for pip-installed copies; the source tree `configs/` is still used for editable installs.

### Fixed

- ScholarMD: `compile` produced a docx that pandoc could not read (and Word could flag as damaged) because ElementTree rewrote the XML namespaces as `ns0:` and dropped the root `xmlns`/`mc:Ignorable` declarations. Root tags are now preserved.
- ScholarMD: pandoc output was decoded with the Windows default codec (GBK), raising `UnicodeDecodeError` in reader threads. Output is now decoded as UTF-8.
- Translator: `clean` without `-o` overwrote the input file; it now writes `<name>_clean<ext>`.
- Evaluator: ground-truth, compare and spot-check modes crashed with a traceback when no AI key was configured; the semantic step is now skipped and reported as `semantic_skipped`. Text output shows the overall score and grade.
- CLI: `--json` is accepted before or after any subcommand.
- Use `pymupdf` when available, avoiding the deprecated `fitz` import warning.
- Removed unused imports and variables flagged by ruff.

### Known limitations

- Real AI calls (Renamer, Classifier, Sorter, Translator, semantic evaluation) are not covered by automated tests.
- ScholarMD needs the external `pandoc` program on PATH; it is not installed by pip.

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
