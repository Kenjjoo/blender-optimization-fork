# Plan 01: autosave without the freeze

> **What became of this (2026-12-09): not implemented.** Only the small related change was made: autosave waits until playback stops (`autosave_skip_playback`, work log entry 1). Autosave without the freeze is still on [../ROADMAP.md](../ROADMAP.md) under Later; step A (measuring) was never done.

Status: **plan only, nothing implemented or measured on 5.3.**
Based on reading `blender-v5.3-release` at `d76c863a8a2`. Line numbers refer to that commit.

## What autosave does today

Timer fires (`wm_window.cc:2201`) → `wm_autosave_timer` → `wm_autosave_write_try` →
`WM_autosave_write` (`windowmanager/intern/wm_files.cc:2427`). Everything below runs on the
main thread, so the UI is frozen for the whole duration:

| Step | Where | Notes |
|---|---|---|
| 1. Flush edit-mode data | `ED_editors_flush_edits` | Copies edit-mesh / sculpt data back to the data-blocks. |
| 2. Pack unsaved images | `ED_image_internal_autosave_flush` (`image_ops.cc:2575`) | Encodes every dirty image into memory. Can be slow when painting. |
| 3. Prepare | `write_file_handle` (`blenloader/intern/writefile.cc:1801`) | Sync view layers, update indirect-linked info, **create library-override operations for every override**. |
| 4. Serialize | `write_id` loop, `write_libraries` | Walks every data-block and copies it into 1 MB chunks. Single-threaded. |
| 5. Compress | `ZstdWriteWrap` (`writefile.cc:223`) | Already multithreaded: each chunk is compressed by a task pool. |
| 6. Write to disk | `ZstdWriteWrap::write_compressed_frames` | Done on the main thread, interleaved with step 4. |
| 7. Finish | `ZstdWriteWrap::close`, rename `file@` → `file` | Main thread waits for the remaining compression tasks, writes the seek table, renames. |

Two facts that shape the plan:

- Since Blender 4.2 (`efb511a76d9`, Feb 2024) autosave is always a full file write. The old
  shortcut that dumped the undo memory-file to disk was removed upstream. Autosave files are
  now regular compressed `.blend` files with recovery info (`2a85a27609e`).
- Compression is already parallel. The serial parts left are steps 1–4 and the disk write.

So "write in the background" can only take steps 5–7 off the main thread for free. Steps 1–4
read live scene data and cannot simply be moved to another thread.

## Step A: measure first (tiny patch, no behaviour change)

Add timing around each step above in `WM_autosave_write` and `write_file_handle`, printed
through the existing log category `blend.writefile` (only when that log is enabled, so stock
behaviour is unchanged). Then autosave the heavy test scenes and read the split.

This decides everything else:

- If steps 6–7 are a large share → Step B gives most of the win.
- If step 4 (serialize) dominates → Step B helps little, go to Step C.
- If step 2 or 3 dominates → fix that step specifically (see "Other findings").

Trigger for testing: the existing operator `wm.save_auto_save` runs exactly this code path.

## Step B: finish the file in the background

The main thread only serializes (steps 1–4). Each chunk is already copied into its own buffer
before compression (`ZstdWriteWrap::write` does a `memcpy`), so nothing the background work
touches belongs to the live scene.

Changes:

1. `ZstdWriteWrap`: add a deferred mode in which `write()` does not call
   `write_compressed_frames()`, and `close()` can be run from another thread.
2. `BLO_write_file_impl` (`writefile.cc:1986`): split the tail (close, error handling, rename
   `file@` → `file`) into a function that can run later. New internal entry point that returns
   a handle instead of blocking, used by autosave only. Normal saves keep the blocking path.
3. `WM_autosave_write`: for the timer path, start the write, hand the tail to a background
   task, and return. Keep the result (success or error text) in the handle.
4. Main thread picks up the result on the next timer tick and shows the error banner there
   (`WM_report_banner_show`), since reports must not be touched from a worker thread.

Rules:

- Only one autosave in flight. If the timer fires while one is still finishing, skip it.
- The two synchronous callers stay synchronous: the `wm.save_auto_save` operator
  (`wm_files.cc:2523`) and the mode-switch retry (`editors/object/object_edit.cc:2142`).
- On exit, `wm_autosave_delete` (`wm_files.cc:2503`) and the quit-file write
  (`wm_init_exit.cc:544`) must first wait for an in-flight autosave.
- Loading another file or starting a normal save must also wait for it.
- The file on disk is byte-for-byte what stock produces: same data, same chunking, same order.

Memory cost: the uncompressed chunks wait in memory until compressed, which already happens
today when compression lags behind serialization.

## Step C: only if serialization dominates

Not planned in detail yet. Two directions, both larger:

- **Write from the undo snapshot.** In object mode with global undo, every undo step already
  holds a full serialized copy of the file in memory. A background thread could compress and
  write that copy with zero main-thread cost. This is what Blender did before 4.2; upstream
  removed it because those files lacked data a real save has. It would need a careful check of
  what is missing and would only work in the modes where a memory-file undo step exists.
- **Skip unchanged data-blocks.** Reuse the serialized bytes of data-blocks that did not change
  since the previous autosave. Needs reliable change tracking.

## Toggle

Fork rule: every change has an on/off switch, with no new data in `.blend` files and no change
to the Python API. A new user preference would break both (it adds a DNA field and an RNA
property). Proposal for all fork toggles:

- A runtime-only options struct in the fork's own source file, never saved.
- Initialised from an environment variable, for example `BLENDER_FORK_DISABLE=async_autosave`.
- Default: on. With the option disabled, the code takes exactly the stock path.

Open question: whether toggling inside a running session is needed for comparisons. If yes,
`bpy.app.debug_value` (already exists) can map to the same options without adding API.

## How to verify

1. **Same file.** Autosave the same scene with the option off and on. The two files must be
   identical, or differ only where stock already differs between two saves.
2. **Recovery.** File → Recover → Auto Save opens the file written by the async path.
3. **Freeze time.** Step A's timing output, before and after.
4. **Failure.** Point the temp folder at a read-only location: an error banner appears and
   Blender keeps running; no `file@` leftovers after a successful run.
5. **Exit and load during a write.** Quit, load another file, and save normally right after
   triggering an autosave on a heavy scene. No crash, no corrupt or missing file.

## Other findings worth a look later

- Step 3 calls `BKE_lib_override_library_operations_create` for every library override on
  every autosave. In scenes with many overridden characters this may cost more than the write
  itself. Step A will show it.
- `wm_autosave_write_try` skips autosave entirely while the active undo step is not a
  memory-file or image step (for example in sculpt or edit mode with global undo on), and
  retries on mode switch. That is stock behaviour and stays as is.

## Suggested session split

1. Step A (instrumentation) + build + measure on the heavy scenes.
2. Decide B or C from the numbers.
3. Step B implementation, then the five checks above.
