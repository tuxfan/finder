"""Prepare, tag, package, and publish a Finder release."""

import argparse
from datetime import date
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from Version import project_fields, select_version, version_parts


RELEASE_FILES = ("NEWS.md", "UNRELEASED.md", "pyproject.toml")
NEWS_HEADER = "# Release News\n"
PENDING_HEADER = "# Unreleased Changes\n"
MANIFEST = "release.json"


def git(root, *arguments):
    return subprocess.run(
        ["git", "-C", str(root), *arguments], capture_output=True, check=True,
    ).stdout


def project_version(root):
    version = project_fields((root / "pyproject.toml").read_text(encoding="utf-8"))["version"]
    version_parts(version)
    return version


def check_tree(root, *, allow_metadata=False, require_branch=False):
    top_level = Path(git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve()
    if top_level != root:
        raise ValueError("Release source must be the Git repository root")
    if require_branch and git(root, "rev-parse", "--abbrev-ref", "HEAD").strip() == b"HEAD":
        raise ValueError("Prepare and tag releases on a branch")
    status = git(root, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")
    changed = {entry[3:].decode(errors="surrogateescape") for entry in status.split(b"\0") if entry}
    unexpected = changed.difference(RELEASE_FILES) if allow_metadata else changed
    if unexpected:
        raise ValueError("Commit or remove unrelated changes before releasing: " + ", ".join(sorted(unexpected)))
    return changed


def check_identity(root):
    git(root, "var", "GIT_AUTHOR_IDENT")
    git(root, "var", "GIT_COMMITTER_IDENT")


def pending_notes(root, *, required=True):
    text = (root / "UNRELEASED.md").read_text(encoding="utf-8")
    if not text.startswith(PENDING_HEADER) or text.count(PENDING_HEADER) != 1:
        raise ValueError("UNRELEASED.md must start with one '# Unreleased Changes' heading")
    notes = text[len(PENDING_HEADER):].strip()
    if required and not re.search(r"(?m)^- \S", notes):
        raise ValueError("Add user-facing bullets to UNRELEASED.md before preparing a release")
    return notes


def prepare(root):
    check_tree(root, allow_metadata=True, require_branch=True)
    notes = pending_notes(root)
    pyproject = root / "pyproject.toml"
    original = pyproject.read_text(encoding="utf-8")
    version, updated = select_version(original, bump=True)
    tag = f"v{version}"
    if git(root, "tag", "--list", tag).strip():
        raise ValueError(f"Release tag {tag} already exists; choose a newer version")
    news = root / "NEWS.md"
    history = news.read_text(encoding="utf-8")
    if not history.startswith(NEWS_HEADER) or re.search(r"(?m)^## Unreleased\b", history):
        raise ValueError("NEWS.md must contain finalized releases under '# Release News'")
    previous = re.findall(r"(?m)^## (\d+\.\d+\.\d+) — \d{4}-\d{2}-\d{2}$", history)
    if any(version_parts(old) >= version_parts(version) for old in previous):
        raise ValueError(f"NEWS.md already contains {version} or a newer release")
    if updated != original:
        pyproject.write_text(updated, encoding="utf-8")
    entry = f"{NEWS_HEADER}\n## {version} — {date.today().isoformat()}\n\n{notes}\n"
    history = history[len(NEWS_HEADER):].lstrip("\n")
    news.write_text(entry + ("\n" + history if history else ""), encoding="utf-8")
    (root / "UNRELEASED.md").write_text(PENDING_HEADER, encoding="utf-8")
    print(f"Prepared release {version}. Review NEWS.md before tagging.")


def check_notes(root, version):
    news = (root / "NEWS.md").read_text(encoding="utf-8")
    heading = re.match(
        rf"\A{re.escape(NEWS_HEADER)}\s*## {re.escape(version)} — (\d{{4}}-\d{{2}}-\d{{2}})\n",
        news,
    )
    if heading is None or re.search(r"(?m)^## Unreleased\b", news):
        raise ValueError(f"Finalize NEWS.md for release {version} before tagging")
    date.fromisoformat(heading[1])
    notes = re.split(r"(?m)^## ", news[heading.end():], maxsplit=1)[0]
    if not re.search(r"(?m)^- \S", notes) or pending_notes(root, required=False):
        raise ValueError("Finalize the release bullets in NEWS.md and clear UNRELEASED.md")


def check_tag(root):
    check_tree(root)
    version = project_version(root)
    check_notes(root, version)
    tag = f"v{version}"
    ref = f"refs/tags/{tag}"
    if not git(root, "tag", "--list", tag).strip():
        raise ValueError(f"Create the annotated release tag {tag} with tag-release")
    if git(root, "cat-file", "-t", ref).strip() != b"tag":
        raise ValueError(f"{tag} must be an annotated release tag")
    commit = git(root, "rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()
    if commit != git(root, "rev-parse", "HEAD").decode().strip():
        raise ValueError(f"Check out {tag} before packaging or uploading this release")
    return version, tag, commit


def tag_release(root):
    changed = check_tree(root, allow_metadata=True, require_branch=True)
    version = project_version(root)
    check_notes(root, version)
    tag = f"v{version}"
    if git(root, "tag", "--list", tag).strip():
        check_tag(root)
        print(f"{tag} already identifies the current release commit.")
        return
    check_identity(root)
    if changed:
        git(root, "add", "--", *RELEASE_FILES)
        git(root, "commit", "--only", "-m", f"Prepare Release {version}", "--", *RELEASE_FILES)
    check_tree(root)
    if project_version(root) != version:
        raise ValueError("The release version changed during commit")
    check_notes(root, version)
    git(root, "tag", "-a", tag, "-m", f"Release {version}")
    print(f"Created local release tag {tag}.")


def artifacts(directory, version):
    prefix = f"tuxfan_finder-{version}"
    wheel = directory / f"{prefix}-py3-none-any.whl"
    sdist = directory / f"{prefix}.tar.gz"
    if not wheel.is_file() or not sdist.is_file():
        raise ValueError(f"Expected the release wheel and source distribution in {directory}")
    return wheel, sdist


def check_artifact_notes(files, version, expected):
    wheel, sdist = files
    prefix = f"tuxfan_finder-{version}"
    with ZipFile(wheel) as archive:
        news = archive.read(f"{prefix}.data/data/share/tuxfan-finder/NEWS.md")
        if news != expected:
            raise ValueError("Wheel NEWS.md differs from the release tag")
    with tarfile.open(sdist) as archive:
        with archive.extractfile(f"{prefix}/NEWS.md") as entry:
            if entry.read() != expected:
                raise ValueError("Source distribution NEWS.md differs from the release tag")


def provenance(root, directory, version, tag, commit):
    files = artifacts(directory, version)
    check_artifact_notes(files, version, git(root, "show", f"{commit}:NEWS.md"))
    return {
        "version": version,
        "tag": tag,
        "commit": commit,
        "files": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in files},
    }


def build_release(root, directory):
    version, tag, commit = check_tag(root)
    directory.mkdir(parents=True, exist_ok=True)
    # Stage the build before replacing any previously reviewed artifacts.
    with TemporaryDirectory(prefix=".finder-release-", dir=directory) as temporary:
        staging = Path(temporary)
        source = staging / "source"
        with ZipFile(BytesIO(git(root, "archive", "--format=zip", commit))) as archive:
            archive.extractall(source)
        subprocess.run(
            [sys.executable, "-m", "build", "--no-isolation", "--outdir", str(staging)],
            cwd=source, check=True,
        )
        manifest = provenance(root, staging, version, tag, commit)
        (staging / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        for name in (*manifest["files"], MANIFEST):
            (staging / name).replace(directory / name)
    print(f"Built {tag} from {commit}. Provenance saved in {directory / MANIFEST}.")


def check_artifacts(root, directory):
    version, tag, commit = check_tag(root)
    manifest = directory / MANIFEST
    if not manifest.is_file():
        raise ValueError("Release provenance is missing; run package-release")
    expected = json.loads(manifest.read_text(encoding="utf-8"))
    if expected != provenance(root, directory, version, tag, commit):
        raise ValueError("Release artifacts or provenance changed; rebuild and review them")
    print(f"Verified release artifacts against {tag} ({commit}).", flush=True)
    return artifacts(directory, version)


def upload_distributions(files):
    command = [sys.executable, "-m", "twine"]
    if sys.platform == "darwin" and sys.version_info >= (3, 10):
        program = """\
import runpy

try:
    import truststore
except ModuleNotFoundError:
    raise SystemExit("Run the update-deps target to install truststore for PyPI uploads.")

truststore.inject_into_ssl()
runpy.run_module("twine", run_name="__main__", alter_sys=True)
"""
        command = [sys.executable, "-c", program]
    subprocess.run([*command, "upload", *map(str, files)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "prepare", "tag", "build", "upload"))
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--dist", type=Path)
    args = parser.parse_args()
    root = args.source.resolve()
    try:
        if args.action == "preflight":
            check_tree(root, require_branch=True)
            check_identity(root)
            pending_notes(root)
            project_version(root)
        elif args.action == "prepare":
            prepare(root)
        elif args.action == "tag":
            tag_release(root)
        else:
            if args.dist is None:
                parser.error("--dist is required for build and upload")
            directory = args.dist.resolve()
            if args.action == "build":
                build_release(root, directory)
            else:
                upload_distributions(check_artifacts(root, directory))
    except (OSError, ValueError, KeyError, TypeError, BadZipFile, tarfile.TarError,
            subprocess.CalledProcessError) as error:
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            error = error.stderr.decode(errors="replace").strip()
        print(f"Release {args.action} failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
