# FLOW Engine documents: where to look

FLOW Engine is A Fork of Blender 5.3 that aims to make Blender faster without changing what it
produces. Everything that belongs to the fork, and not to Blender, is in this `fork/` folder,
plus the front page (`.github/README.md`) and `CLAUDE.md` at the top of the repository.

**Current** documents describe the state of the fork now and are kept up to date.
**Historical** ones are a record of how a decision was reached; each starts with a line saying
what became of it.

## Start here

| I want to | Open |
|---|---|
| See what the fork does and how much faster it is | [front page](../.github/README.md) |
| Try a release, switch changes off, report a problem | [TESTING.md](TESTING.md) |
| Know which switches exist and how to go back to stock behaviour | [README.md](README.md) |
| Build it myself | [SETUP_GUIDE.md](SETUP_GUIDE.md) |
| Know what is done, next and planned | [ROADMAP.md](ROADMAP.md) |
| Run or understand a test script | [tests/README.md](tests/README.md) |
| Read how a change was made, tested and measured | [plans/05_playback_work_log.md](plans/05_playback_work_log.md) |

## Every document

| Document | For | What it answers | State |
|---|---|---|---|
| [../.github/README.md](../.github/README.md) | everyone | What FLOW Engine is; the measured results (the one place for them) | current |
| [TESTING.md](TESTING.md) | testers | Install, switch changes off, what to report, the performance report tool | current |
| [README.md](README.md) | developers | Goals and rules; **the list of switches** (the one place for it); diagnostic variables; rolling back; branches, remotes, Git LFS | current |
| [SETUP_GUIDE.md](SETUP_GUIDE.md) | developers | **Building on Windows** (the one place for it), with Clang as the releases are | current |
| [ROADMAP.md](ROADMAP.md) | everyone | Done, next, queued, later, dropped | current |
| [TEST_SYSTEM.md](TEST_SYSTEM.md) | anyone reading numbers | The machine all measurements come from, and how runs are made | current |
| [tests/README.md](tests/README.md) | developers | Every test script: what it checks, whether it needs a window or the GPU, which run in `run_checks.sh` | current |
| [plans/05_playback_work_log.md](plans/05_playback_work_log.md) | developers | Every change and measurement in order: what, how tested, the numbers, what was dropped. The name says "playback" for historical reasons; it covers all work | current, append-only |
| [plans/00_viewport_threading_survey.md](plans/00_viewport_threading_survey.md) | – | What already runs on several cores (source reading) | historical |
| [plans/01_async_autosave.md](plans/01_async_autosave.md) | – | Plan for autosave without the freeze; not implemented | historical |
| [plans/02_optimization_candidates.md](plans/02_optimization_candidates.md) | – | First list of candidates (source reading); render part replaced by 07 | historical |
| [plans/03_playback_survey.md](plans/03_playback_survey.md) | – | Why playback missed 24 fps (source reading) | historical |
| [plans/04_general_survey.md](plans/04_general_survey.md) | – | Undo, redraw, edit mode, overrides, textures (source reading); nothing started | historical |
| [plans/06_addon_costs.md](plans/06_addon_costs.md) | – | Playback cost of each installed add-on, measured 2026-12-05 | historical (measurement) |
| [plans/07_render_pipeline_study.md](plans/07_render_pipeline_study.md) | developers | Where a Cycles animation frame's time goes, measured on the GPU; render candidates R1 to R11 | current |
| [plans/08_volumetrics_study.md](plans/08_volumetrics_study.md) | developers | Volumes in Cycles and EEVEE (source reading, not measured); candidates V1 to V8 | current, not started |
| [plans/09_hair_cards_render_study.md](plans/09_hair_cards_render_study.md) | developers | Why hair cards render slowly in Cycles; the shadow-skip change (H1); the kernel without curve traversal (H7); why H2 is bigger than planned | current |
| [plans/10_dlss_and_startup.md](plans/10_dlss_and_startup.md) | developers | Startup measured against official; the missing DLSS denoiser; adding it without the 1.15 s startup check (switch 15, built and tested) | current |

## Tools for testers

| File | What it does |
|---|---|
| [tools/performance_report.py](tools/performance_report.py) | Run inside any Blender: measures playback of the open file, writes a text report. See [TESTING.md](TESTING.md) |
| [tools/compare_fork_on_off.bat](tools/compare_fork_on_off.bat) | Drag a `.blend` onto it in the FLOW Engine folder: runs the report twice, with the changes on and off |

## Build scripts

In [scripts/](scripts/). How to use them is in [SETUP_GUIDE.md](SETUP_GUIDE.md).

## Rules for these documents

- One home per fact: switches in `README.md`, results on the front page (details in the work
  log), build steps in `SETUP_GUIDE.md`. Other documents link there instead of repeating.
- Every number says what it was measured on (build, compiler, date or work log entry).
- Say what is measured, what is read from the source only, and what is not known.
- Personal add-ons and the user's own files are never named.
