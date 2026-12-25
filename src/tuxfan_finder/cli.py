"""Manage folder views recursively using existing Finder .DS_Store files."""

import argparse
import errno
from functools import lru_cache
import os
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata

from . import completion


VIEWS = {"icon": b"icnv", "list": b"Nlsv", "column": b"clmv", "gallery": b"glyv"}
LIST_OPTIONS = (b"lsvp", b"lsvP", b"lsvC")
STORE_NAME = ".DS_Store"
PERMISSION_ERRORS = {errno.EACCES, errno.EPERM, errno.EROFS}
FINDER_APP = 'application id "com.apple.finder"'


def is_permission_error(error):
    return isinstance(error, OSError) and error.errno in PERMISSION_ERRORS


def read_records(path, store_class):
    with store_class.open(str(path), "r") as store:
        return {(entry.filename, entry.code): (entry.type, entry.value) for entry in store}


def name_key(name):
    return unicodedata.normalize("NFD", name).lower()


@lru_cache(maxsize=1)
def standard_list_views():
    try:
        data = subprocess.check_output(
            ["/usr/bin/defaults", "export", "com.apple.finder", "-"],
            stderr=subprocess.DEVNULL, timeout=5,
        )
        return plistlib.loads(data).get("StandardViewSettings", {})
    except (OSError, subprocess.SubprocessError, plistlib.InvalidFileException):
        return {}


def ascending_list_view(options, code):
    # Finder can ignore sparse list settings and use the global sort direction.
    defaults = standard_list_views()
    columns = options.get("columns")
    array_format = isinstance(columns, list) or (columns is None and code == b"lsvC")
    defaults_key = "ExtendedListViewSettingsV2" if array_format else "ListViewSettings"
    standard = defaults.get(defaults_key, {})
    fallback = {
        "calculateAllSizes": False,
        "iconSize": 16,
        "scrollPositionX": 0,
        "scrollPositionY": 0,
        "showIconPreview": True,
        "textSize": 13,
        "useRelativeDates": True,
        "viewOptionsVersion": 1,
    }
    settings = {**fallback, **standard, **options, "sortColumn": "name"}
    name_defaults = {"ascending": True, "visible": True, "width": 300}
    if array_format:
        columns = [column.copy() for column in (settings.get("columns") or [])]
        for column in columns:
            if column.get("identifier") == "name":
                column["ascending"] = True
                break
        else:
            columns.insert(0, {**name_defaults, "identifier": "name"})
    else:
        columns = dict(settings.get("columns") or {})
        columns["name"] = {
            **name_defaults, "index": 0, **columns.get("name", {}), "ascending": True,
        }
    settings["columns"] = columns
    return settings


def set_alphabetical(records, name, updates):
    updates[name, b"GRP0"] = (b"ustr", "None")
    codes = [code for code in LIST_OPTIONS if (name, code) in records]
    for code in codes or [b"lsvp"]:
        key = (name, code)
        if key in records:
            record_type, data = records[key]
            if record_type != b"blob":
                raise ValueError(f"unexpected list settings type for {name!r}")
            options = plistlib.loads(data)
        else:
            options = {}

        old = plistlib.dumps(options, fmt=plistlib.FMT_BINARY)
        new = plistlib.dumps(ascending_list_view(options, code), fmt=plistlib.FMT_BINARY)
        if key not in records or new != old:
            updates[key] = (b"blob", new)


def plan_updates(records, folders, view, alphabetical):
    # Match existing spelling so Finder's record key is preserved on disk.
    spellings = {name_key(name): name for name, _ in records}
    if len({name_key(name) for name in folders}) != len(folders):
        raise ValueError("folder names collide under Finder's case-insensitive record keys")
    updates = {}
    for folder in folders:
        name = spellings.get(name_key(folder), folder)
        updates[name, b"vstl"] = (b"type", view)
        for code in (b"icvl", b"bRsV"):
            if records.get((name, code), (None,))[0] == b"type":
                updates[name, code] = (b"type", view)
        if alphabetical:
            set_alphabetical(records, name, updates)
    return {key: value for key, value in updates.items() if records.get(key) != value}


def file_version(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("expected a regular .DS_Store file")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def build_tree(path, entries, allocator_class):
    # Pack leaves first, promoting separator records until one root remains.
    # The library's bulk writer can produce invalid multi-page trees.
    entries.sort(key=lambda entry: (entry.filename.lower(), entry.code))
    largest = max(entry.byte_length() for entry in entries)
    page_size = max(4096, 1 << (largest + 15).bit_length())
    with allocator_class.open(str(path), "w+") as allocator:
        header = allocator.allocate(20)
        allocator["DSDB"] = header
        children = []
        depth = 0
        node_count = 0
        record_count = len(entries)
        while True:
            nodes = []
            separators = []
            start = 0
            pointer_size = 4 if children else 0
            used = 8
            for index, entry in enumerate(entries):
                size = pointer_size + entry.byte_length()
                if used + size > page_size:
                    nodes.append((start, index))
                    separators.append(entry)
                    start = index + 1
                    used = 8
                else:
                    used += size
            nodes.append((start, len(entries)))

            block_numbers = []
            for start, end in nodes:
                number = allocator.allocate(page_size)
                block_numbers.append(number)
                with allocator.get_block(number) as block:
                    block.write(b">II", children[end] if children else 0, end - start)
                    for index in range(start, end):
                        if children:
                            block.write(b">I", children[index])
                        entries[index].write(block)
            node_count += len(block_numbers)
            if len(block_numbers) == 1:
                with allocator.get_block(header) as block:
                    block.write(b">IIIII", block_numbers[0], depth, record_count, node_count, page_size)
                return
            children = block_numbers
            entries = separators
            depth += 1


def write_store(path, version, records, updates, store_class, entry_class):
    from ds_store.buddy import Allocator

    with tempfile.TemporaryDirectory(prefix=".finder-view-", dir=path.parent) as directory:
        staged = Path(directory) / STORE_NAME
        shutil.copy2(path, staged)
        expected = {**records, **updates}
        entries = [
            entry_class(name, code, record_type, value)
            for (name, code), (record_type, value) in expected.items()
        ]
        build_tree(staged, entries, Allocator)
        if read_records(staged, store_class) != expected:
            raise ValueError("verification of the updated store failed")
        if file_version(path) != version:
            raise ValueError("store changed while it was being edited; retry after closing Finder windows")

        backup = path.with_name(STORE_NAME + ".finder-view.bak")
        try:
            backup_file = backup.open("xb")
        except FileExistsError:
            pass
        else:
            try:
                with backup_file, path.open("rb") as source:
                    shutil.copyfileobj(source, backup_file)
                    backup_file.flush()
                    os.fsync(backup_file.fileno())
            except BaseException:
                backup.unlink()
                raise

        if file_version(path) != version:
            raise ValueError("store changed before replacement; retry after closing Finder windows")
        os.replace(staged, path)


def add_view_options(parser, *, include_parent=False):
    parser.add_argument("directory", metavar="DIRECTORY", type=Path, help="root directory to scan recursively")
    parser.add_argument("--view", choices=VIEWS, default="list", help="Finder view (default: list)")
    parser.add_argument("--alphabetical", action="store_true", help="in List view, sort A–Z by Name and disable grouping")
    parent_default = "included" if include_parent else "excluded"
    parser.add_argument(
        "--include-parent", action=argparse.BooleanOptionalAction, default=include_parent,
        help=f"include the root folder's record in its parent's existing store (default: {parent_default})",
    )
    parser.set_defaults(view_parser=parser)


def add_set_view_options(parser, *, include_parent):
    add_view_options(parser, include_parent=include_parent)
    parser.add_argument(
        "--dryrun", dest="apply", action="store_false",
        help="preview changes without writing files or relaunching Finder",
    )
    parser.add_argument(
        "--relaunch-finder", action=argparse.BooleanOptionalAction, default=True,
        help="quit Finder before writing and reopen it afterward (default: enabled; can close Finder windows)",
    )


def finder_command(script):
    result = subprocess.run(
        ["/usr/bin/osascript", "-e", script],
        capture_output=True, text=True, timeout=15,
    )
    if result.returncode:
        raise OSError(result.stderr.strip() or f"osascript exited with status {result.returncode}")
    return result.stdout.strip()


def update_with_finder_relaunch(args, root):
    running = f"{FINDER_APP} is running"
    status = 1
    try:
        if finder_command(running) == "true":
            print("Quitting Finder before updating its saved views.", flush=True)
            finder_command(f"tell {FINDER_APP} to quit")
            deadline = time.monotonic() + 5
            while finder_command(running) == "true":
                if time.monotonic() >= deadline:
                    raise TimeoutError("Finder did not quit")
                time.sleep(0.15)
        status = update_folders(args, root)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"Error updating with Finder closed: {error}", file=sys.stderr)
    finally:
        try:
            finder_command(f"tell {FINDER_APP} to launch")
            print("Finder relaunched.")
        except (OSError, subprocess.TimeoutExpired) as error:
            print(f"Error relaunching Finder: {error}", file=sys.stderr)
            status = 1
    return status


def main():
    if Path(sys.argv[0]).name == "finder":
        if sys.argv[1:3] == ["completion", "--_candidates"]:
            for candidate in completion.candidates(sys.argv[3:], VIEWS):
                print(candidate)
            return 0
        command = argparse.ArgumentParser(
            description=__doc__,
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog=f"""View command usage
  finder set-view DIRECTORY [OPTIONS]
  finder test-view DIRECTORY [OPTIONS]

  DIRECTORY         Required root directory to scan recursively.

Options for set-view and test-view
  --view VIEW       Choose {", ".join(VIEWS)} (default: list).
  --alphabetical    In List view, sort A–Z by Name and turn off grouping.
  --no-include-parent
                    Skip the root folder's record in its parent's existing store.
                    The parent record is included by default.

Options for set-view
  --dryrun          Preview changes without writing files or relaunching Finder.
  --no-relaunch-finder
                    Keep Finder running. By default, set-view quits Finder before writing
                    and reopens it afterward. This can close Finder windows.

Examples
  finder test-view ~/Documents --alphabetical
  finder set-view ~/Desktop --view icon
  finder set-view ~/Documents --alphabetical --no-include-parent --no-relaunch-finder
  finder completion install

View commands skip paths with insufficient permissions.
Run finder COMMAND --help for details on a command.""",
        )
        subcommands = command.add_subparsers(title="commands", metavar="COMMAND", required=True)
        apply_help = "Apply folder view changes immediately."
        set_view = subcommands.add_parser(
            "set-view", help=apply_help, description=apply_help,
            epilog="The first original of each changed store is saved as .DS_Store.finder-view.bak.",
        )
        add_set_view_options(set_view, include_parent=True)
        test_help = "Preview folder view changes without writing to disk."
        test_view = subcommands.add_parser("test-view", help=test_help, description=test_help)
        add_view_options(test_view, include_parent=True)
        test_view.set_defaults(apply=False)
        completion_parser = subcommands.add_parser(
            "completion", help="Print shell completions or install activation hooks."
        )
        completion_parser.add_argument(
            "shell", choices=(*completion.SHELLS, "install"), nargs="?", default="bash",
            help="shell script to print, or install hooks in this virtual environment",
        )
        completion_parser.set_defaults(run_completion=True)
    else:
        command = argparse.ArgumentParser(
            description="Apply folder view changes immediately.",
            epilog="The first original of each changed store is saved as .DS_Store.finder-view.bak.",
        )
        add_set_view_options(command, include_parent=False)
    args = command.parse_args()
    if getattr(args, "run_completion", False):
        if args.shell == "install":
            try:
                return completion.install()
            except (OSError, ValueError) as error:
                print(f"Error installing completion: {error}", file=sys.stderr)
                return 1
        print(completion.SCRIPTS[args.shell].rstrip("\n"))
        return 0
    parser = args.view_parser
    if args.alphabetical and args.view != "list":
        parser.error("--alphabetical requires --view list")
    root = args.directory.expanduser()
    try:
        root = root.resolve()
        if not root.is_dir():
            parser.error(f"not a directory: {root}")
    except OSError as error:
        if not is_permission_error(error):
            raise
        print(f"Skipped {root} (insufficient permissions)")
        print("Scanned 0 stores, skipped 1 path for permissions, 0 errors.")
        return 0

    if args.apply and getattr(args, "relaunch_finder", False):
        return update_with_finder_relaunch(args, root)
    return update_folders(args, root)


def update_folders(args, root):
    parser = args.view_parser
    try:
        from ds_store import DSStore
        from ds_store.store import DSStoreEntry, codecs
    except ImportError:
        parser.error("install the dependency with: python3 -m pip install 'ds-store==1.3.1'")

    # Only decode the property lists we edit. Preserve other blobs byte for byte.
    codecs.clear()
    failed = 0
    changed = 0
    scanned = 0
    skipped = set()

    def skip_permissions(path):
        if path not in skipped:
            skipped.add(path)
            print(f"Skipped {path} (insufficient permissions)")

    def report_error(path, error):
        nonlocal failed
        if is_permission_error(error):
            skip_permissions(path)
            return
        failed += 1
        print(f"Error: {path}: {error}", file=sys.stderr)

    def writable_directory(path):
        if os.access(path, os.W_OK | os.X_OK):
            return True
        skip_permissions(path)
        return False

    def walk_error(error):
        report_error(Path(error.filename) if error.filename else root, error)

    def process(path, folders):
        nonlocal scanned, changed
        try:
            version = file_version(path)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            report_error(path, error)
            return
        if not writable_directory(path.parent):
            return
        if not os.access(path, os.R_OK | os.W_OK):
            skip_permissions(path)
            return
        scanned += 1
        try:
            records = read_records(path, DSStore)
            updates = plan_updates(records, folders, VIEWS[args.view], args.alphabetical)
            if updates:
                if args.apply:
                    write_store(path, version, records, updates, DSStore, DSStoreEntry)
                changed += 1
                action = "Updated" if args.apply else "Would update"
                print(f"{action} {path} ({len(updates)} records)")
        except Exception as error:
            report_error(path, error)

    if args.include_parent and root != root.parent and writable_directory(root):
        process(root.parent / STORE_NAME, [root.name])
    for directory, subdirectories, files in os.walk(root, onerror=walk_error):
        parent = Path(directory)
        if not writable_directory(parent):
            continue
        if STORE_NAME in files:
            folders = [
                name for name in subdirectories
                if not (parent / name).is_symlink() and writable_directory(parent / name)
            ]
            process(parent / STORE_NAME, [".", *folders])

    action = "updated" if args.apply else "would update"
    print(f"Scanned {scanned} stores, {action} {changed}, skipped {len(skipped)} for permissions, {failed} errors.")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
