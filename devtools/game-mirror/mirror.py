r"""A game folder for plugin tests that leaves the real install alone.

    python -P -E devtools/game-mirror/mirror.py make <dir> [--game <game folder>] [--laa]
    python -P -E devtools/game-mirror/mirror.py remove <dir>

`make` builds <dir> as a stand-in for the game folder: a copy of every file at the top of the install
(riseofnations.exe and its libraries, about 70 MB) and a directory junction for every folder (Data,
art, sounds, ...), so the exe started from <dir> finds the whole game but loads the DLLs placed in
<dir> (the plugin loader's shfolder.dll) and reads <dir>\plugins\. The install's own shfolder.dll,
winmm.dll and plugins\ are left out; <dir>\plugins\ starts empty.

Run the game from it with rondbg: set RON_DIR=<dir> (devtools/rondbg reads it). rondbg takes the stock
exe, or the stock exe with the 4 GB (LAA) flag. When the install's exe is the stock one plus the flag
and a header checksum (what the tool that set the flag wrote), `make` clears both in its copy, so the
copy is the stock exe with 2 GB of address space; `--laa` sets the flag again in the copy, for runs that
need 4 GB. The install's exe is never touched.

The junctions lead into the real install: what the game writes into its folders while running (Logs\,
mods\) lands there, as in any run. Never delete <dir> with a recursive delete: `remove` takes the
junctions away first (os.rmdir on a junction removes the link, not the folder it points to), then the
rest, and refuses anything under <dir> it does not recognise.
"""
import hashlib
import os
import shutil
import stat
import struct
import subprocess
import sys

DEFAULT_GAME = r"C:\Program Files (x86)\Steam\steamapps\common\Rise of Nations"
STOCK_SHA256 = "30478a44b577cb11ebcbbbf53d3e93ba02fd2aacf3bdefa6552c9b6449625079"  # as devtools/rondbg/common.py
LEFT_OUT = {"shfolder.dll", "winmm.dll", "plugins"}
MARK = ".game-mirror"  # names the install this mirror points to


def is_junction(p):
    try:
        return bool(os.lstat(p).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return False


def make(dst, game, laa=False):
    if not os.path.isfile(os.path.join(game, "riseofnations.exe")):
        sys.exit(f"mirror: no riseofnations.exe in {game}")
    if os.path.exists(dst) and os.listdir(dst):
        sys.exit(f"mirror: {dst} exists and is not empty (remove it first)")
    os.makedirs(dst, exist_ok=True)
    files = dirs = 0
    for name in sorted(os.listdir(game)):
        if name.lower() in LEFT_OUT:
            continue
        src = os.path.join(game, name)
        to = os.path.join(dst, name)
        if os.path.isdir(src):
            r = subprocess.run(["cmd", "/c", "mklink", "/J", to, src], capture_output=True, text=True)
            if r.returncode:
                sys.exit(f"mirror: junction {name} failed: {r.stdout}{r.stderr}")
            dirs += 1
        else:
            shutil.copy2(src, to)
            files += 1
    os.makedirs(os.path.join(dst, "plugins"), exist_ok=True)
    with open(os.path.join(dst, MARK), "w", encoding="utf-8") as f:
        f.write(game + "\n")
    print(f"mirror: {dst}: {files} files copied, {dirs} folders joined, plugins\\ empty")
    print("mirror: riseofnations.exe " + stock_exe(os.path.join(dst, "riseofnations.exe"), laa))


LAA_FLAG = 0x20  # IMAGE_FILE_LARGE_ADDRESS_AWARE in the PE FileHeader's Characteristics


def normalize_exe(b):
    """The 4 GB (LAA) flag cleared and the PE CheckSum zeroed: a tool that sets the flag may also write
    a checksum (the install's exe carries 0x00985604), and the stock exe has neither."""
    pe = struct.unpack_from("<I", b, 0x3C)[0]
    ch = struct.unpack_from("<H", b, pe + 22)[0]
    struct.pack_into("<H", b, pe + 22, ch & ~LAA_FLAG)
    struct.pack_into("<I", b, pe + 88, 0)
    return b


def set_laa(b):
    """The 4 GB (LAA) flag set; nothing else changes."""
    pe = struct.unpack_from("<I", b, 0x3C)[0]
    ch = struct.unpack_from("<H", b, pe + 22)[0]
    struct.pack_into("<H", b, pe + 22, ch | LAA_FLAG)
    return b


def stock_exe(exe, laa=False):
    """The copy as an exe rondbg accepts: the stock exe, or with laa the stock exe with the 4 GB flag
    (CheckSum 0). An install whose exe is the stock one plus the flag (and a checksum) is brought back
    to the stock bytes first."""
    with open(exe, "rb") as f:
        b = bytearray(f.read())
    if hashlib.sha256(b).hexdigest() == STOCK_SHA256:
        said = "is the stock exe"
    elif hashlib.sha256(normalize_exe(b)).hexdigest() == STOCK_SHA256:
        said = "had the 4 GB flag and a header checksum: cleared in the copy, now the stock exe"
    else:
        return "is NOT the stock exe (rondbg will refuse it)"
    if laa:
        set_laa(b)
        said += "; the copy has the 4 GB flag (4 GB of address space)"
    with open(exe, "wb") as f:
        f.write(b)
    return said


def remove(dst):
    mark = os.path.join(dst, MARK)
    if not os.path.isfile(mark):
        sys.exit(f"mirror: {dst} has no {MARK}: not a mirror, nothing removed")
    junctions = 0
    for name in os.listdir(dst):
        p = os.path.join(dst, name)
        if is_junction(p):
            os.rmdir(p)  # the link only
            junctions += 1
    for root, ds, _ in os.walk(dst):
        for d in ds:
            if is_junction(os.path.join(root, d)):
                sys.exit(f"mirror: a junction inside {root}\\{d}: removed nothing more")
    shutil.rmtree(dst)
    print(f"mirror: removed {dst} ({junctions} junctions unlinked first)")


def main():
    a = sys.argv[1:]
    if len(a) < 2 or a[0] not in ("make", "remove"):
        sys.exit(__doc__)
    game = DEFAULT_GAME
    if "--game" in a:
        game = a[a.index("--game") + 1]
    if a[0] == "make":
        make(os.path.abspath(a[1]), game, "--laa" in a)
    else:
        remove(os.path.abspath(a[1]))


if __name__ == "__main__":
    main()
