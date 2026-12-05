# Blender optimization fork

Performance fork of Blender 5.3. Read `fork/README.md` first: goals, hard requirements,
branch layout and the LFS rule.

- Work on `perf`. Never commit to `blender-v5.3-release` (fast-forward-only mirror of upstream).
- Remotes: `origin` = the GitHub fork, `upstream` = projects.blender.org (fetch only).
- Push with `git push --no-verify origin perf` (LFS objects live upstream, see `.lfsconfig`).
- Fork-only files go in `fork/`. Keep edits to Blender's own files minimal and local so
  upstream merges stay clean.
- Every behaviour change needs an on/off toggle and must leave the Python API, the reported
  version and the `.blend` format unchanged.
- Build on Windows with `fork\scripts\03_build.bat` (wraps `make.bat`); output goes to
  `..\build_windows_*`, log to `..\build_log.txt`.
- Follow Blender's code style (`.clang-format`, `make format`).
