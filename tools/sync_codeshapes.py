"""Update the copy of Code Shapes that CodeNodes ships.

Code Shapes (the language, its mesh kernel and its browser build) is its own project:
https://github.com/quacktheplanet/CodeShapes. A Blender add-on has to carry what it needs, so
CodeNodes keeps a copy, pinned to one commit:

    codenodes/shapes/                              the `codeshapes` package
    examples/shapes/                               the example .shape files
    skills/codenodes/reference/shape-language.md   the language reference
    codenodes/shapes/LICENSE                       Code Shapes' own licence (MIT), kept with the copy

Never edit those by hand: change Code Shapes, then run this from a checkout of both.

    python tools/sync_codeshapes.py /path/to/CodeShapes        copy, and record what was copied
    python tools/sync_codeshapes.py --check                    are the copies still what was recorded?

`codenodes/shapes/VENDORED.json` records the commit and a SHA-256 of every copied file;
tests/test_shapes_vendored.py runs the check.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "codenodes", "shapes", "VENDORED.json")
UPSTREAM = "https://github.com/quacktheplanet/CodeShapes"

# (folder in Code Shapes, folder here, which files)
FOLDERS = (
    ("codeshapes", "codenodes/shapes", (".py", ".js")),
    ("examples", "examples/shapes", (".shape",)),
)
# (file in Code Shapes, file here): documents, whose links to their neighbours are made absolute
DOCUMENTS = (
    ("docs/language.md", "skills/codenodes/reference/shape-language.md"),
)
# (file in Code Shapes, file here): copied as they are. Code Shapes is MIT and CodeNodes is GPL;
# the MIT licence asks that its notice stays with every copy.
FILES = (
    ("LICENSE", "codenodes/shapes/LICENSE"),
)


def _digest(data):
    # line endings differ between checkouts (Windows), so hash the text, not the bytes on disk
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def _read(path):
    with open(path, "rb") as fh:
        return fh.read()


def _absolute_links(text, commit):
    """`](roadmap.md)` only works beside the other documents; point it at the repository."""
    base = f"{UPSTREAM}/blob/{commit}/docs/"
    for name in ("roadmap.md", "design.md", "language.md"):
        text = text.replace(f"]({name})", f"]({base}{name})")
    return text


def sync(source):
    source = os.path.abspath(source)
    if not os.path.isdir(os.path.join(source, "codeshapes")):
        raise SystemExit(f"{source} isn't a checkout of Code Shapes (no codeshapes/ folder)")
    git = lambda *args: subprocess.run(("git", "-C", source) + args, capture_output=True, text=True, check=True).stdout.strip()
    commit = git("rev-parse", "HEAD")
    if git("status", "--porcelain", "--", "codeshapes", "examples", "docs/language.md", "LICENSE"):
        raise SystemExit("that checkout has uncommitted changes: commit them first, so the copy matches a commit")
    files = {}
    for theirs, ours, endings in FOLDERS:
        target = os.path.join(ROOT, ours)
        for old in os.listdir(target) if os.path.isdir(target) else ():
            if old.endswith(endings):
                os.remove(os.path.join(target, old))
        os.makedirs(target, exist_ok=True)
        for name in sorted(os.listdir(os.path.join(source, theirs))):
            if name.endswith(endings):
                shutil.copyfile(os.path.join(source, theirs, name), os.path.join(target, name))
                files[f"{ours}/{name}"] = _digest(_read(os.path.join(target, name)))
    for theirs, ours in DOCUMENTS:
        text = _absolute_links(_read(os.path.join(source, theirs)).decode("utf-8"), commit)
        with open(os.path.join(ROOT, ours), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        files[ours] = _digest(text.encode("utf-8"))
    for theirs, ours in FILES:
        shutil.copyfile(os.path.join(source, theirs), os.path.join(ROOT, ours))
        files[ours] = _digest(_read(os.path.join(ROOT, ours)))
    version = ""
    for line in _read(os.path.join(source, "codeshapes", "__init__.py")).decode("utf-8").splitlines():
        if line.startswith("__version__"):
            version = line.split("=")[1].strip().strip('"')
    with open(RECORD, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"from": UPSTREAM, "commit": commit, "version": version, "files": files}, fh, indent=1, sort_keys=True)
        fh.write("\n")
    print(f"copied {len(files)} files from Code Shapes {version} ({commit[:10]})")


def check():
    """[problems]: files that are missing, changed, or not in the record."""
    with open(RECORD, encoding="utf-8") as fh:
        record = json.load(fh)
    problems = []
    for path, digest in record["files"].items():
        full = os.path.join(ROOT, path)
        if not os.path.exists(full):
            problems.append(f"{path} is missing")
        elif _digest(_read(full)) != digest:
            problems.append(f"{path} was edited here: change it in Code Shapes and run tools/sync_codeshapes.py")
    for _theirs, ours, endings in FOLDERS:
        for name in sorted(os.listdir(os.path.join(ROOT, ours))):
            if name.endswith(endings) and f"{ours}/{name}" not in record["files"]:
                problems.append(f"{ours}/{name} isn't part of Code Shapes: it belongs elsewhere in CodeNodes")
    return record, problems


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--check":
        record, problems = check()
        for problem in problems:
            print("FAIL: " + problem)
        print(f"Code Shapes {record['version']} ({record['commit'][:10]}): "
              + ("the copies match" if not problems else f"{len(problems)} problem(s)"))
        sys.exit(1 if problems else 0)
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sync(sys.argv[1])
