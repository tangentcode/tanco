# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Tanco is a test-driven teaching environment for programmers. It consists of:
- A command-line **client** for students to work through coding challenges
- A **server** (Quart/hypercorn) that manages challenges, tests, and student progress
- A **test runner** that executes programs and validates output
- Support for both **online mode** (syncing with server) and **offline mode** (running tests from `.org` files)


## Board and methodology

This repository is on the public [B4 & Tanco board](https://github.com/orgs/tangentcode/projects/8).

- **Main branch:** `main`. The manager agent (tangentbot) merges Ready pull requests into `main`. For a pull request with the `human-review` label, it does so only after Michal moves the card to Ready.
- **Staging branch:** `work`.
- **Staging environment:** Tanco has no staging host yet. Skip the Staging steps until there is one, and say so in each pull request.
- **Workers:** run on tcode, the shared build machine, never on Michal's personal computer. tcode never runs a full test suite. Workers run only targeted tests.
- **Automated reviewer:** Codex. Request a review with `@codex review` from a human account. Codex ignores review requests from the bot app. The maximum is 10 review rounds. After 10 rounds without a clean pass, the pull request goes to Needs Input.
- **Ops agent:** cornerbot, for root-level and host changes.
- **Manager agent:** tangentbot (Triage, briefs, and the review and merge of Ready pull requests). tangentbot approves Triage tickets into Backlog and asks Michal only when it needs input.
- **`human-review`:** issues with this label stay in Triage until Michal moves them. Their pull requests go to Human Review after staging and stay there until Michal moves them to Ready.
- **`fast-track`:** jumps the queue at every swarm step ([methodology#60](https://github.com/tangentcode/methodology/issues/60)).
- **`slow-track`:** reserve work. The fill skips it until Michal says to burn spare tokens, or in the last day before his Grok token reset (Thursday 23:00 to Friday 23:00 America/New_York).
- **Full suite:** `python3 -m unittest discover --verbose`, `ruff check .`, and `mypy .` (the same commands as `.github/workflows/ci.yaml`). This suite runs in GitHub Actions, not on tcode.

## Architecture

### Core Components

**driver.py** - CLI entry point (`tanco` command)
- Implements a cmd.Cmd-based interactive shell
- Routes subcommands like `login`, `init`, `test`, `next`, `show`, etc.
- Contains the `TancoDriver` class that orchestrates all operations

**runner.py** - Test execution engine
- `spawn()`: Launches student programs as subprocesses with proper platform handling (Windows/POSIX)
- `run_test()`: Sends input to programs, captures output, validates results
- `check_output()`: Compares actual vs expected output (local validation or server-based)
- Handles configuration from `.tanco` files and environment variables

**client.py** - Server API client (`TancoClient`)
- Communicates with remote tanco server via REST API
- Manages authentication (JWT tokens), challenge fetching, and result submission
- Default server: https://tanco.tangentcode.com/ (override via `TANCO_SERVER` env var)

**app.py** - Quart web server
- REST API endpoints for challenges, attempts, authentication
- WebSocket support (`/a/<code>/live`, `/a/<code>/share`) for real-time collaboration
- "Platonic" framework: endpoints serve both HTML (htmx) and JSON (`.json` suffix)
- JWT authentication with RSA signing (requires `tanco_auth_key.pem`)

**database.py** - SQLite persistence layer
- Default location: `~/.tanco.sdb` (override via `TANCO_SDB_PATH`)
- Schema initialized from `tanco/sql/init.sql`
- Tracks: servers, users, challenges, attempts, tests, progress, tokens
- `set_attempt_state()`: Implements state machine (Start → Build → Fix/Change → Done)

**model.py** - Data models and validation
- `TestDescription`: Input lines (`ilines`), expected output (`olines`), metadata
- `Challenge`: Collection of tests with metadata
- `Config`: Runtime configuration (program args, shell mode, skip lines, etc.)
- `TestResult`: Pass/Fail/AskServer with validation rules (currently `LineDiffRule`)
- Attempt state machine: Start → Build → Change ↔ Fix → Done

**orgtest.py** - Org-mode file parser
- Reads test definitions from `.org` files (Emacs org-mode format)
- Supports two format versions (auto-detected):

**Format v0.2 (current)** - Uses org-native TEST headlines:
```org
#+tanco-format: 0.2

** TEST testname : title
#+begin_src
> input line
expected output
#+end_src

Description text goes here as plain body text.
```

**Format v0.1 (legacy)** - Uses `#+name:` directives with inline metadata:
```org
#+name: testname
#+begin_src
> input line
expected output
= title
: description line
#+end_src
```

Line prefixes (both formats):
  - `>` = input line to send to program
  - `#` = comment (shown to user, not expected output)
  - Everything else = expected output

Use `tanco migrate` to convert v0.1 files to v0.2 format.

## Common Development Tasks

### Running Tests

```bash
# Run tests from database (requires `tanco init` first)
tanco test

# Run tests from org file (local/offline mode)
tanco run -t tests.org -c 'python my_script.py'
tanco run -t tests.org -c 'node my_script.js'

# Direct executables (use -- to separate program args)
tanco run -t tests.org -- ./my_program arg1 arg2

# Filter by test name
tanco test -t tests.org foo bar
tanco run -t tests.org foo bar -c 'python my_script.py'
tanco run -t tests.org foo bar -- ./my_program arg1 arg2

# Verbose mode (show config)
tanco run -v -t tests.org -c 'python my_script.py'

# Check that program launches correctly
tanco check [program_args...]
```

### Running the Server

```bash
# Development server (Quart)
QUART_APP=tanco.app:app quart run

# Production server (hypercorn)
hypercorn tanco.app:app

# Note: Requires tanco_auth_key.pem for JWT signing
ssh-keygen -t rsa -b 4096 -m PEM -f tanco_auth_key.pem
```

### Development Installation

```bash
# Editable install (links to source code)
pip install -e .

# Regular install from PyPI
pip install tanco
```

### Code Quality

```bash
# Linting (configured in pyproject.toml)
ruff check .

# Format (configured for single quotes, 120 char lines)
ruff format .
```

## Configuration

### .tanco File Format

Student projects contain a `.tanco` file (JSON):

```json
{
  "targets": {
    "main": {
      "args": ["./my-program"],
      "shell": false
    }
  },
  "attempt": "unique-attempt-code",
  "input_path": "",
  "skip_lines": 0
}
```

### Environment Variables

- `TANCO_SERVER`: Server URL (default: https://tanco.tangentcode.com/)
- `TANCO_SDB_PATH`: Database path (default: `~/.tanco.sdb`)
- `INPUT_PATH`: Write input to file instead of stdin (for non-interactive programs)
- `SKIP_LINES`: Skip N lines of output (for languages with unavoidable headers)
- `TEST_PLAN`: Path to org file for test definitions

## Key Implementation Details

### Test Validation Flow

1. Student runs `tanco test`
2. `runner.run_tests()` iterates through tests for current attempt
3. For each test: `spawn()` program → `send_cmds()` → `communicate()` → `clean_output()`
4. `local_check_output()` compares against cached rules or asks server
5. On first pass, server validates and returns rule; client caches to database
6. On subsequent runs, local validation uses cached rule
7. Pass → notify server, advance state; Fail → show diff, stop testing

### State Machine (Attempts)

States: `Start` → `Build` → `Change` ↔ `Fix` → `Done`

- **Start**: No tests fetched yet
- **Build**: Working on new test (first time seeing it)
- **Change**: All current tests pass, ready for `tanco next`
- **Fix**: Regression (previously passing test now fails)
- **Done**: All tests complete

Transitions in `database.set_attempt_state()` based on `Transition` enum (Pass/Next/Fail).

### Platform Handling (Windows/POSIX)

- `runner.spawn()` handles executable resolution, PATHEXT on Windows
- `-c` flag forces shell mode: `'python script.py'` instead of `['./script']`
- Path normalization: forward slashes → backslashes on Windows when using shell

### WebSocket Collaboration

- `tanco share`: Student shares terminal control with server
- `tanco bind <port>`: Opens local WebSocket for testing
- Teachers can send commands through `/a/<code>/shell` endpoint
- Real-time updates via `/a/<code>/live` websocket (htmx OOB swaps)

## Testing Approach

Self-testing: Tanco includes `tanco/testplan.org` for testing itself. Run via:

```bash
tanco run --tests tanco/testplan.org -c 'tanco shell'
```

Tests use org-mode format. See `orgtest.py` for parser implementation.
