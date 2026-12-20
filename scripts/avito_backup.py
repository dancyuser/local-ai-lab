"""Local Avito source recovery. Only restore trusted, locally created snapshots."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
BRANCH = "codex/avito-hourly"
BUNDLE = "collector.bundle"
PATTERN = re.compile(
    r"scripts/avito_[a-z0-9_]+\.(?:py|cjs|ps1|md|html)"
    r"|scripts/avito_extension/(?:avito_dom\.js|avito_filters\.js|monitor\.js|monitor\.html|manifest\.json|worker\.js)"
    r"|tests/(?:test_avito_[a-z0-9_]+\.py|avito_worker\.cjs)"
    r"|docs/avito-[a-z0-9-]+\.md|\.github/workflows/avito-offline\.yml"
    r"|(?:scripts/station_|tests/test_station_)[a-z0-9_]+\.py"
    r"|docs/station_[a-z0-9_]+\.md|datasets/station_[a-z0-9_]+\.json"
    r"|marketplace/watch/avito\.example\.json|README\.md"
)


def git(*args, cwd=ROOT):
    return subprocess.check_output(["git", *args], cwd=cwd).decode("utf8").rstrip("\n")


def source(base, name):
    if not PATTERN.fullmatch(name):
        raise ValueError(f"Unexpected source: {name}")
    path = base / name
    if path.resolve() != path or path.is_symlink():
        raise ValueError(f"Linked path: {name}")
    return path


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def create(dest):
    if git("branch", "--show-current") != BRANCH or git("log", "-1", "--format=%H", "HEAD", "--", "private/"):
        raise ValueError("Expected Avito branch without tracked private history")
    if git("rev-parse", "--is-shallow-repository") != "false":
        raise ValueError("Full history required")
    head = git("rev-parse", "HEAD")
    paths = set()
    for args in [("diff", "--no-renames", "--name-only", "-z", "HEAD"),
                 ("ls-files", "--others", "--exclude-standard", "-z")]:
        paths.update(filter(None, git(*args).split("\0")))
    files = {}
    for name in sorted(paths):
        path = source(ROOT, name)
        if not path.is_file():
            raise ValueError(f"Commit deletion before backup: {name}")
        files[name] = path.read_bytes()
    dest.mkdir(parents=True)
    bundle = dest / BUNDLE
    git("bundle", "create", bundle, "refs/heads/" + BRANCH)
    git("bundle", "verify", bundle)
    if git("bundle", "list-heads", bundle) != head + " refs/heads/" + BRANCH:
        raise ValueError("Branch changed during backup")
    for name, data in files.items():
        dst = source(dest / "overlay", name)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
    manifest = dict(head=head, bundle=digest(bundle),
                    files={name: sha256(data).hexdigest() for name, data in files.items()})
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
    print(head, len(files), "local files")


def restore(folder, dest):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf8"))
    bundle = folder / BUNDLE
    if digest(bundle) != manifest["bundle"]:
        raise ValueError("Invalid bundle digest")
    files = {}
    for name, expected in manifest["files"].items():
        data = source(folder / "overlay", name).read_bytes()
        if sha256(data).hexdigest() != expected:
            raise ValueError("Invalid source digest: " + name)
        files[name] = data
    dest.mkdir(parents=True)
    git("clone", "-b", BRANCH, bundle, dest, cwd=dest.parent)
    git("fsck", "--full", cwd=dest)
    if git("rev-parse", "HEAD", cwd=dest) != manifest["head"]:
        raise ValueError("Wrong restored commit")
    for name, data in files.items():
        path = source(dest, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if digest(path) != manifest["files"][name]:
            raise ValueError("Write failed: " + name)
    print(manifest["head"], len(files), "local files restored")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=["create", "restore"])
    cli.add_argument("backup", type=Path)
    cli.add_argument("destination", type=Path, nargs="?")
    args = cli.parse_args()
    if args.command == "create" and args.destination is None:
        create(args.backup.resolve())
    elif args.command == "restore" and args.destination:
        restore(args.backup.resolve(), args.destination.resolve())
    else:
        cli.error("Use create BACKUP or restore BACKUP NEW_DIRECTORY")
