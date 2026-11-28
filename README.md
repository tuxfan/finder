# tuxfan-finder

`tuxfan-finder` is a macOS command-line tool that previews and applies folder view settings recursively. It updates existing Finder `.DS_Store` files.

## Install

On macOS with Python 3.9 or later, install the published package in a virtual environment.

```bash
python3 -m venv --prompt finder ~/.venv/finder
source ~/.venv/finder/bin/activate
python -m pip install tuxfan-finder
```

From a checkout, run `python -m pip install .` inside the environment.

## Local builds with CMake

With CMake 3.24 or later and Python 3.9 or later, run these commands from the repository root:

```bash
cmake -S . -B .cmake-build
cmake --build .cmake-build
source .venv/bin/activate
finder --help
```

The default build creates or reuses the repository's `.venv` and installs the package in editable mode. Set `-DFINDER_VENV_DIR=/path/to/venv` at configure time to use another environment, or `-DPython3_EXECUTABLE=/path/to/python3` to choose the interpreter used to create it.

Run a target with `cmake --build .cmake-build --target <target>`.

| Target | Purpose |
| --- | --- |
| `venv` | Create the virtual environment with the `finder` prompt if needed. |
| `install-editable` | Install the checkout in editable mode and configure shell completion. This is the default build. |
| `update-deps` | Install or upgrade the Python build and validation tools. |
| `pip-check` | Check the installed package's dependencies. |
| `verify` | Check dependencies and smoke-test both Finder subcommands. |
| `package` | Build the wheel and source distribution under `.cmake-build/dist/<version>/`. Run `update-deps` first. |
| `dist-check` | Validate the existing artifacts with Twine after running `package`. |
| `clean-all` | Remove the project-local virtual environment, distributions, and generated Python files while keeping the CMake configuration and external virtual environments. |

## Use

```bash
finder test-view ~/Documents --view list --alphabetical
finder set-view ~/Documents --view list --alphabetical
finder set-view ~/Desktop --view icon
```

- `test-view` previews changes without writing files or relaunching Finder.
- `set-view` applies changes and saves the first original of each changed store as `.DS_Store.finder-view.bak`.
- `--view` accepts `list` (the default), `icon`, `column`, and `gallery`.
- `--alphabetical` sets Name (A–Z) and disables grouping in List view.
- `--no-include-parent` skips the target folder's record in its parent's existing store.
- `--no-relaunch-finder` keeps Finder running while `set-view` writes. By default, `set-view` quits Finder before writing and reopens it afterward to clear its cache. This can close Finder windows, and macOS may ask for permission to control Finder.

The tool skips paths with insufficient permissions. Finder preferences such as **Keep folders on top** can affect the displayed order across Finder windows. Run `finder --help` or `finder set-view --help` for command details.

### Shell completion

`finder completion bash`, `finder completion zsh`, and `finder completion fish` print scripts for those shells. Running `finder completion` prints the Bash script. To enable Bash completion in the current session, run:

```bash
source <(finder completion bash)
```

To load completion automatically whenever you activate the virtual environment where Finder is installed, run `finder completion install` and reactivate the environment. The installer updates `bin/activate` and `bin/activate.fish` when present and backs up the originals. The default CMake build runs this step automatically.

Completion suggests subcommands, directory paths, options, and values for `--view`. It also supports the `finder-set-view` command.

## Build and publish

From the repository root, install the build and upload tools in a virtual environment, then build and validate the source distribution and wheel.

```bash
python -m pip install build twine
python -m build
python -m twine check --strict dist/*
```

To publish version 0.1.0 with a PyPI account, upload the two artifacts and use a PyPI API token when Twine prompts for a password.

```bash
python -m twine upload --username __token__ \
  dist/tuxfan_finder-0.1.0-py3-none-any.whl \
  dist/tuxfan_finder-0.1.0.tar.gz
```
