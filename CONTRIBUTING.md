# Contributing and branching

The full rules for every stage, with and without AI, are in [SDLC.md](SDLC.md).

## Branching strategy (GitHub flow)

- **`main` is protected and always releasable.** Nothing is pushed to it directly. Every change arrives as a pull request.
  A ruleset enforces it: no direct pushes, no force-pushes or deletion, and pull requests need the code owner's approval.
- Work happens on short-lived branches, named by type:

  | Prefix | For |
  |---|---|
  | `feat/…` | New features |
  | `fix/…` | Bug fixes |
  | `docs/…` | Documentation only |
  | `chore/…` | Tooling, CI, housekeeping |
  | `release/…` | Release pull requests (version bump + `CHANGELOG.md` entry) |

- **Pull requests:**
  - Must pass the checks.
  - Must be approved by the code owner (`@davidteles`). Only the owner approves and merges.
  - Are **squash-merged**, so `main` gets one clean commit per PR, titled after the PR. The branch is deleted after merging.
- **Releases** (integrations and cards) are tagged `vMAJOR.MINOR.PATCH` (semantic versioning) on `main`, with release notes. The release PR also adds a short entry at the top of `CHANGELOG.md`, so the tag includes it.
  - Patch: fixes.
  - Minor: new features.
  - Major: anything that breaks existing setups.

## Commit messages

Imperative and short ("Add water tank sensor"), with a body explaining *why* when it isn't obvious.

## Privacy

No personal data, keys, tokens, codes or private hostnames, ever. Screenshots are people-free, with maps and balances blurred.

## Checks

`python tools/check_blueprints.py` (needs `pyyaml`) runs on every pull request: each blueprint must be valid YAML, have a name, description and `source_url` pointing at its own file, and declare every `!input` it uses. Test new blueprints in Home Assistant too, and say how in the pull request.

## Scenario tests

`pip install -r requirements_test.txt && pytest` (Python 3.14) runs the real blueprint files in a test Home Assistant: devices are plain states, every service call and notification is recorded, and timers are moved forward. Every blueprint has at least one scenario: the normal run and, where it matters, a manual override, an unavailable input, duplicate events and a restart. Add a scenario when you add or change a blueprint, or when a bug report shows a case that isn't covered. The tests run on all cores and take about half a minute; for one file, or with a debugger, use `pytest -n0 tests/test_presence_light.py`.

## Try them in a real Home Assistant

`python tools/try_in_home_assistant.py` starts a real, throw-away Home Assistant on your own computer, imports every blueprint into it, makes automations with stand-in devices and drives them, also through a restart. It takes under a minute, after a first run that installs Home Assistant (it needs [uv](https://docs.astral.sh/uv/)). Nothing in your own Home Assistant is touched.

- `--ha 2026.12.3`: on another Home Assistant version
- `--links`: also import every blueprint the way the README buttons do, from GitHub
- `--evening`: also how the away simulation ends the evening (about 18 minutes)
- `python tools/try_in_home_assistant.py freezer_watch`: only that one

Add a try for a new blueprint, next to the others in that file.

## Working with AI agents

AI coding agents (Claude Code) follow the same rules, plus the agent rules in [SDLC.md](SDLC.md) (section 3) and [CLAUDE.md](CLAUDE.md):

- Only the owner merges, releases, deletes or makes anything public. An agent never approves or merges a pull request.
- Commits an agent wrote end with a `Co-Authored-By: Claude …` line, and its pull request bodies end with the "Generated with Claude Code" line.
- An agent's "tests pass" or "released" is checked (CI, the tag), not taken on its word.
