# Deferred actions

These actions from `IMPROVEMENT_SPEC_2026-09-11.md` were not carried out. They delete tracked
files, stop tracking them, or overwrite a binary, which the "stage, don't destroy" rule forbids.
Everything else in the spec is done. Read the "Check first" line before running any command.
Run the commands from the project root.

## 1. Delete the archived review specs

- **What:** `docs/archive/` holds `CRITIQUE_SPEC.md` through `_5`, `IMPROVEMENTS.md`,
  `ideas.txt`, and `specs/01`–`10`.
- **Why:** spec item 5 asks for these to be merged into one `ROADMAP.md` and `CHANGELOG.md`.
  That merge is done, and the originals were moved out of the root instead of deleted.
- **Check first:** skim `ROADMAP.md` (triage table and open items) and `CHANGELOG.md`, and make
  sure nothing you care about exists only in the archive. The open parts of CRITIQUE_SPEC_5 are
  listed in the roadmap. The full write-ups stay in git history either way.
- **Command:**
  ```bash
  git rm -r docs/archive
  sed -i 's#`docs/archive/`#git history#g' README.md CHANGELOG.md ROADMAP.md CLAUDE.md
  git commit -m "Remove review specs merged into ROADMAP/CHANGELOG"
  ```
  Afterwards, fix the `docs/archive/specs/` references in `deck/build_deck.py` and
  `deck/POWERPOINT_SPEC.md` by hand.

## 2. Move the improvement spec out of the root

- **What:** `IMPROVEMENT_SPEC_2026-09-11.md` is still in the root.
- **Why:** the spec's target root is README, CLAUDE.md, ROADMAP, CHANGELOG, backend, frontend,
  scripts, and deck. It was left in place because it is the spec under review, and tools may
  refer to it by that path.
- **Check first:** confirm you have finished reviewing this round of work.
- **Command:**
  ```bash
  git mv IMPROVEMENT_SPEC_2026-09-11.md docs/archive/
  git mv DEFERRED_ACTIONS.md docs/archive/   # once the items below are resolved
  git commit -m "Archive improvement spec"
  ```

## 3. Stop tracking `frontend/dist/`

- **What:** the committed build output is stale. It predates every change in this round.
- **Why:** it keeps the root from being clean source-only (spec item 5). CI builds `dist` fresh,
  and the Railway deploy job runs `rm -rf frontend/dist` before uploading anyway.
- **Check first:** confirm that no deploy path serves the committed `dist` directly, such as
  GitHub Pages per `docs/GITHUB_DEPLOYMENT.md` or a static host pointed at the repo.
- **Command:**
  ```bash
  git rm -r --cached frontend/dist
  echo "frontend/dist/" >> .gitignore
  git commit -am "Stop tracking frontend build output"
  ```
  This leaves the files on disk and only stops tracking them.

## 4. Rebuild the slide deck

- **What:** regenerate `deck/two_streams.pptx`.
- **Why:** spec item 5 wants reference numbers usable in the deck. Right now slide 7 shows made-up
  timings, and slides 4, 6, and 8 describe the old "VRAM" readout and "no tests/CI".
  `deck/build_deck.py` already has the text fixes for slides 6 and 8 and the new output path.
  Rebuilding would overwrite the committed binary.
- **Check first:** update `slide_demo()` and `slide_metrics()` in `deck/build_deck.py` with the
  numbers in `deck/reference_runs/` (or the README table). Also check that `python-pptx` is
  installed; it is not in this machine's system Python.
- **Command:**
  ```bash
  cp deck/two_streams.pptx /tmp/two_streams.pptx.bak
  python3 -m venv /tmp/deckenv && /tmp/deckenv/bin/pip install python-pptx
  /tmp/deckenv/bin/python deck/build_deck.py
  git commit -am "Rebuild deck with reference run numbers"
  ```

## 5. Decide on `docs/GITHUB_DEPLOYMENT.md`

- **What:** a GitHub Pages and GHCR deployment guide. The repo has both `origin` (GitHub) and
  `gitlab` remotes, but the only CI is GitLab → Railway.
- **Why:** not required by the spec. It was moved out of the root under item 5, and it contradicts
  the actual pipeline.
- **Check first:** confirm whether GitHub deployment is still planned.
- **Command (only if it is not):**
  ```bash
  git rm docs/GITHUB_DEPLOYMENT.md && git commit -m "Remove unused GitHub deployment guide"
  ```

## Not done: pushing

The new commits are local only. Nothing was pushed to `origin` or `gitlab`. Pushing to `gitlab`
main triggers a Railway deploy.
