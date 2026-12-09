# FLOW Engine

A Fork of Blender 5.3 that makes Blender faster without changing what it produces. Read
`fork/INDEX.md` first: it says which document answers what.

- Work on `perf`. Never commit to `blender-v5.3-release` (fast-forward-only mirror of upstream).
- Remotes: `origin` = the GitHub fork, `upstream` = projects.blender.org (fetch only).
- Push with `git push --no-verify origin perf` (LFS objects live upstream, see `.lfsconfig`).
- Fork-only files go in `fork/`. Keep edits to Blender's own files minimal and local so
  upstream merges stay clean.
- Every behaviour change needs a switch (`BLI_fork_options.hh`, listed in `fork/README.md`)
  and must leave the Python API, the reported version and the `.blend` format unchanged.
  Results must be identical to stock built with the same compiler.
- Build with Clang: `fork\scripts\build_unattended.bat clang builddir <folder>`, see
  `fork/SETUP_GUIDE.md`. Check with `fork/tests/run_checks.sh`, see `fork/tests/README.md`.
- A test that needs a Blender window runs only through `fork/tests/run_on_hidden_desktop.ps1`.
- Record every change and measurement in `fork/plans/05_playback_work_log.md`. One home per
  fact: switches in `fork/README.md`, results on `.github/README.md`, build steps in
  `fork/SETUP_GUIDE.md`.
- Never name personal add-ons or the user's own files and folders in the repository.
- Follow Blender's code style (`.clang-format`, `make format`).
