FLOW Engine @VERSION@
=================

An unofficial optimization fork of Blender 5.3.1, for Windows (64-bit).
Built with Clang, the same compiler as the official Blender download.
Not made or supported by the Blender Foundation. Do not report problems with this build to
blender.org. Report them at:
  https://github.com/Kenjjoo/blender-optimization-fork/issues

Source code, what is changed, measured results and tester instructions:
  https://github.com/Kenjjoo/blender-optimization-fork  (branch "perf")

How to run
----------
Unzip anywhere and start "FLOW Engine.exe". Nothing is installed. To remove it, delete the
folder. "FLOW Engine Launcher.exe" starts the same program without the text window that
flashes up at the start.

Up to version 0.1.1 the program was called blender.exe. If another program can only find
Blender by that name, make a copy of "FLOW Engine.exe" in the same folder and call it
blender.exe.

It uses the same settings, add-ons and extensions as an installed Blender 5.3. To keep it
separate, create an empty folder named "portable" next to "FLOW Engine.exe" before
the first start.

Back up your files before saving them with a new program.

Switching the changes off
-------------------------
Every change can be switched off. In a Command Prompt opened in this folder:

  set BLENDER_FORK_DISABLE=all
  "FLOW Engine.exe"

"all" gives stock Blender 5.3.1 behaviour. Single changes: list their names separated by
commas. The names are in fork/README.md in the source repository.

License
-------
Blender is free software under the GNU General Public License. This fork and its source are
distributed under the same license; see the "license" folder. "Blender" is a trademark of the
Blender Foundation.
