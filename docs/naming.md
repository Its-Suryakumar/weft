# Package naming and migration

**Decision date:** 19 December 2026 · **Applies from:** 0.1.0.dev0 (unreleased),
branch `claude/next-phase`

## The problem

An unrelated, active project, [VanL/weft](https://github.com/VanL/weft) ("the
durable task substrate for agent systems", MIT, 128 releases, latest 0.9.126),
owns the `weft` name on PyPI. Its wheel was inspected (metadata and file list
only, never executed). It installs:

| | Unrelated `weft` | WEFT before | WEFT now |
|---|---|---|---|
| Distribution | `weft` | `weft-tools` | `weft-tools` |
| Import package | `weft` | `weft` ❌ | **`weft_tools`** |
| Console command | `weft` | `weft` ❌ | **`weft-tools`** |
| Per-project state directory | `.weft/` (`broker.db`, `broker.toml`, …) | `.weft/` ❌ | **`.weft-tools/`** |

With the old names, installing both packages in one environment overwrote one
package's files with the other's. The last one installed also won the `weft`
command. Running both in the same project directory would also have mixed
their state in `.weft/`.

## What changed

| Item | Before | After |
|---|---|---|
| Install | `pip install weft-tools` | unchanged |
| Command | `weft build` | `weft-tools build` (or `python -m weft_tools build`) |
| Python import | `from weft import Weft` | `from weft_tools import Weft` |
| Private workspace default | `.weft/` | `.weft-tools/` |

**What did not change:**
- **The published format:**
  - `/.well-known/weft.json`, `/.well-known/weft/…` and `weft_version` stay;
  - `generator.name` stays `"weft"`, the format's own identifier.
  Agents that read WEFT output need no change.
- **The configuration file and output folders:** `weft.yaml`, `weft-output/`
  and `weft-public/` stay. They don't collide with anything.
- **The crawler's user agent:** `WeftBot/0.1` stays.

There is deliberately **no `weft` command alias** and no `weft` import shim:
either would recreate the collision.

## Verified

- 84 tests pass against the installed wheel, in a clean Python 3.12
  environment that also has the unrelated `weft` 0.9.126 installed. `pip
  check` reports no conflicts. Each command and import package resolves to
  its own distribution.
- `tests/test_packaging.py` pins the console-script set, the absence of a
  top-level `weft` package, `python -m weft_tools`, the new workspace default
  and the unchanged format paths.
- CI builds the wheel, installs it into a clean environment and runs the tests
  against it.

Nothing was published, and no name was reserved on PyPI.

## Migrating an existing project

1. Reinstall: `pip install -e .` (or the new wheel). The old `weft` command is
   removed with the old version.
2. Replace `weft <command>` with `weft-tools <command>` in scripts and CI.
3. Replace `import weft` / `from weft import …` with `weft_tools`.
4. Pick one, for the workspace:
   - run `weft-tools build` and `weft-tools publish` again; the new
     approval goes into `.weft-tools/`, and the old `.weft/` can then be
     deleted;
   - or keep the old location by adding this to `weft.yaml`:
     ```yaml
     output:
       workspace: .weft
     ```
   If you skip this, `weft-tools serve` says it found an approval record from
   an older version and tells you how to fix it.
5. Update `.gitignore` to ignore `.weft-tools/`.

## Still open

- Distribution name `weft-tools` is free on PyPI as of 19 December 2026 but
  is **not reserved**. Reserving it is a publishing decision for the owner.
- The GitHub repository was renamed from `agentweb` to `weft` in December
  2026. GitHub redirects the old URLs, including `git clone` and `git push`.
