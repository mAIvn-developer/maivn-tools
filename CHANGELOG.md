# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.2.2] - 2026-12-30

### Documentation

- The file guides explain how to return images and keep generated files
  private, including what happens when the vault is unavailable.
  This release changes documentation only.

## [3.2.1] - 2026-12-21

### Changed

- Package root exports load lazily on first attribute access and accept only plain export names.

### Fixed

- Built-in OAuth sign-in descriptors resolve on first lookup without requiring an eager package import.

## [3.2.0] - 2026-12-16

### Added

- Connect email, file, calendar, feed, ticket, approval and queue sources
  to project triggers. Each connection keeps its own sign-in and sync state.
- Check the sender of incoming mail and reject messages sent to a different
  configured inbox.

### Changed

- The trigger connectors require mAIvn SDK 3.4.0 or later in the 3.x series.

## [3.1.0] - 2026-12-13

### Security

- Tools 3.1.0 requires Pillow 13 or newer for image processing and SDK 3.3.0
  or later in the 3.x line. Both packages require Python 3.11 or newer.

## [3.0.0] - 2026-11-22

### Removed
- `MCPServerSpec.soft_error_retry` (and so on `MCPStdioServer` and `MCPHttpServer`). It never had an effect: nothing in maivn-tools read it, and the SDK never ran soft-error retries. The maivn 3.0 `MCPServer` refuses the field it fed, so the bridge could not build a server from a spec that set it. Passing it now raises a `TypeError` that says to remove the argument. Fields after `rate_limit_per_minute` move up one place, so a spec built with positional arguments past that point must switch to keywords.

### Fixed
- `MCPBridge.build()` builds real maivn 3.0 `MCPServer` instances; a test now builds them from every spec field.
- The toolset guides no longer describe `ToolOverride`, which the SDK removed in maivn 3.0; they show the registration options that replace it.

## [2.2.1] - 2026-11-19

### Fixed
- Reading a document or artifact manifest while another instance replaces it no longer fails with a Windows permission error; the read retries briefly, as the write already did.

## [2.2.0] - 2026-11-17

### Changed
- Python 3.10 is the minimum again; 3.10, 3.11 and 3.12 are all supported with identical behavior.
- Depends on `typing-extensions` directly.

## [2.1.0] - 2026-11-10

### Added
- Batched document editing and presentation layout inspection.
- Artifact ownership and revision tracking for document workflows.

### Changed
- Requires maivn SDK 2.7.0 or newer in the 2.x line.
- File moves refuse to overwrite a directory or filesystem root.

### Fixed
- File-operation safeguards and HTTP request idempotency.

## [2.0.0] - 2026-09-28

The 2.x line pairs with the maivn 2.0.0 SDK and mAIvn Platform v2. It is not a drop-in upgrade from 0.1.x.

### Changed
- Depends on maivn 2.x and maivn-contracts; maivn-shared is no longer used.
- Python 3.12 is the minimum.
- Extras select the document integrations: pdf, docx, workbooks, presentations, postgres, or all.

## 0.1.1 and earlier

The 0.x history lives on the `v0.1.1` tag of this repository.
