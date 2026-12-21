"""Packages a build for release: copies it without build by-products, gives the programs the
fork's name, writes the zip, checks it and unpacks a copy for the tests.

  python fork/scripts/package_release.py <bin/Release folder> <release folder> <version>

Build with `build_unattended.bat clang nodlss builddir <path>` first. Then run
`fork/tests/run_checks.sh` on the unpacked copy in <release folder>/check.

In the release the program is "FLOW Engine.exe" and the launcher (starts it without a console
window) is "FLOW Engine Launcher.exe". In a build folder they keep Blender's names. The program
code knows both (search for "FLOW Engine.exe" in the source).
"""
import hashlib
import os
import shutil
import sys
import zipfile

BUILD_TOOLS = {"datatoc.exe", "makesdna.exe", "makesrna.exe", "msgfmt.exe", "shader_tool.exe",
               "zstd_compress.exe"}
RENAME = {"blender.exe": "FLOW Engine.exe", "blender-launcher.exe": "FLOW Engine Launcher.exe"}
NOT_ALLOWED = ("nvsdk", "dlss", "__pycache__", ".pdb")

source, release, version = sys.argv[1:4]
name = "FLOW-Engine-%s-windows-x64" % version
folder = os.path.join(release, name)
archive = folder + ".zip"
check = os.path.join(release, "check", name)
for path in (folder, archive, check):
    if os.path.exists(path):
        sys.exit("Exists already, not overwritten: " + path)
readme = os.path.join(os.path.dirname(os.path.abspath(__file__)), "release_readme.txt")

for directory, subdirs, files in os.walk(source):
    if "__pycache__" in subdirs:
        subdirs.remove("__pycache__")
    relative = os.path.relpath(directory, source)
    top = relative == "."
    for file in files:
        if file.endswith(".pdb") or (top and (file.endswith(".lib") or file in BUILD_TOOLS)):
            continue
        target = os.path.join(folder, relative)
        os.makedirs(target, exist_ok=True)
        target = os.path.join(target, RENAME.get(file, file) if top else file)
        shutil.copy2(os.path.join(directory, file), target)
        if top and file.endswith(".cmd"):
            with open(target, "rb") as f:
                text = f.read()
            with open(target, "wb") as f:
                f.write(text.replace(b'"%~dp0\\blender"', b'"%~dp0\\FLOW Engine"'))
with open(readme, encoding="utf8") as f:
    text = f.read().replace("@VERSION@", version)
with open(os.path.join(folder, "FLOW-ENGINE-README.txt"), "w", encoding="utf8",
          newline="\r\n") as f:
    f.write(text)

paths = sorted(os.path.join(d, f) for d, _, fs in os.walk(folder) for f in fs)
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for path in paths:
        z.write(path, name + "/" + os.path.relpath(path, folder).replace("\\", "/"))

with zipfile.ZipFile(archive) as z:
    names = z.namelist()
    # Extracting also checks every file's checksum.
    z.extractall(os.path.join(release, "check"))
wrong = [n for n in names if any(word in n.lower() for word in NOT_ALLOWED)]
missing = [n for n in list(RENAME.values()) if name + "/" + n not in names]
with open(archive, "rb") as f:
    print("sha256", hashlib.file_digest(f, "sha256").hexdigest())
print("%s: %d files, %.1f MB" % (archive, len(names), os.path.getsize(archive) / 1e6))
if wrong or missing or len(names) != len(paths):
    sys.exit("FAILED: must not be in a release: %s; missing: %s" % (wrong, missing))
print("OK, unpacked for the tests in " + check)
