# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **`--dir` / `-d` flag for `init` command**: `tanco init --dir <dir>` creates `<dir>` (and its parents) if it does not exist and writes `.tanco` there instead of in the current directory.

### Fixed
- Command-line arguments that contain spaces or quotes now keep their boundaries (for example `tanco init --dir "my project"` and `tanco run -c 'python script.py'`). Before, `tanco` joined and split the arguments again.
- `tanco init` now saves the `attempt` code in `.tanco`. Before, the code was dropped, so a second `tanco init` was not refused.

## [0.4.0] - 2026-03-13

### Added
- **Test name filtering for `run` command**: Both `test` and `run` commands now support filtering by test name. Use positional args for test names and `--` to separate program args (e.g., `tanco run -t tests.org foo bar -- ./my_program`).
- **`-c` flag for `run` command**: Shell commands are now specified as a proper flag (`-c 'python script.py'`) rather than being passed as a raw program argument.
- **Org file format v0.2**: New org-native format using TEST headlines instead of `#+name:` directives, with cleaner syntax and better org-mode integration.
- **Migration tool**: New `tanco migrate` command to convert v0.1 org files to v0.2 format, with `--check` option for previewing changes before applying. Preserves original headline text when no `=` title line exists, and saves conflicting headlines as comments.
- **Format auto-detection**: Parser automatically detects org file format version based on `#+tanco-format:` directive.
- **Test file override**: `tanco test` now supports `-t/--tests` flag to override test file, matching the behavior of `tanco run` for consistency.
- **Error handling for missing test files**: Better error messages when test files or tests are not found.
- **Optional restart configuration**: `restart-cmd` and `restart-expect` strings in config.

### Changed
- **Org file syntax**: Test definitions now use `** TEST name : title` headlines instead of separate `#+name:` directives.
- **Test metadata**: Test titles and descriptions moved from inline `=` and `:` prefixes to headline and post-src-block body text.
- **Test headlines**: TODO/DONE keywords removed from test headlines; TEST keyword now identifies tests vs. section headers.

### Documentation
- Updated CLAUDE.md with comprehensive org file format documentation, including examples of both v0.1 and v0.2 formats.
- Added migration instructions and process description.

## [0.1.0] - 2025-11-12

### Fixed
- **Cross-platform shell handling**: `shell: false` now works correctly on all platforms (Windows, Mac, Linux) by searching PATH for executables like `node`, `python`, etc. This eliminates the need to toggle `shell` settings based on operating system.
- **POSIX shell argument passing**: When using `shell: true` on POSIX systems, arguments are now properly passed to the command instead of to the shell itself.
- **orgtest**: Fixed issue where first test was incorrectly skipped in local mode.

### Changed
- Generated `.tanco` config files now omit `"shell": false` (the default), only including `"shell": true` when explicitly needed.
- Updated to new PyPI license specifier format in `pyproject.toml`.

### Documentation
- Added note about `tanco run` command to README.

## [0.0.10] - 2025-01-XX

Previous releases not documented in changelog.
