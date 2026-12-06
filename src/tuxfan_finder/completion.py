"""Generate completion scripts and install virtual environment activation hooks."""

from pathlib import Path
import stat
import sys
import tempfile


SHELLS = ("bash", "zsh", "fish")
COMMANDS = ("set-view", "test-view", "completion")
VIEW_OPTIONS = ("--view", "--alphabetical", "--include-parent", "--no-include-parent")
SET_VIEW_OPTIONS = ("--dryrun", "--relaunch-finder", "--no-relaunch-finder")
HELP_OPTIONS = ("-h", "--help")
DIRECTORIES = ":directories"

SCRIPTS = {
    "bash": r'''_tuxfan_finder_complete() {
    local line current="${COMP_WORDS[COMP_CWORD]}" directories=0
    COMPREPLY=()
    while IFS= read -r line; do
        if [[ $line == :directories ]]; then
            directories=1
        elif [[ -n $line ]]; then
            COMPREPLY+=("$line")
        fi
    done <<< "$(finder completion --_candidates "${COMP_WORDS[@]:0:COMP_CWORD+1}")"
    if (( directories )); then
        while IFS= read -r line; do
            [[ -n $line ]] && COMPREPLY+=("$line")
        done <<< "$(compgen -d -- "$current")"
    fi
    return 0
}
complete -o filenames -F _tuxfan_finder_complete finder finder-set-view''',
    "zsh": r'''_tuxfan_finder_complete() {
    local -a candidates
    candidates=("${(@f)$(finder completion --_candidates "${words[@]:0:$CURRENT}")}")
    if [[ $candidates[1] == :directories ]]; then
        _files -/
    elif [[ -n $candidates[1] ]]; then
        compadd -a candidates
    fi
}
compdef _tuxfan_finder_complete finder finder-set-view''',
    "fish": r'''function __tuxfan_finder_complete
    set -l words (commandline -opc)
    set -l current (commandline -ct)
    set -l candidates (finder completion --_candidates $words "$current")
    if contains -- :directories $candidates
        __fish_complete_directories "$current"
    else
        printf '%s\n' $candidates
    end
end
complete -c finder -f -a '(__tuxfan_finder_complete)'
complete -c finder-set-view -f -a '(__tuxfan_finder_complete)'
''',
}

BEGIN = "# >>> tuxfan-finder completion >>>"
END = "# <<< tuxfan-finder completion <<<"
POSIX_HOOK = '''if [ -x "$VIRTUAL_ENV/bin/finder" ]; then
    if [ -n "${BASH_VERSION:-}" ]; then
        eval "$("$VIRTUAL_ENV/bin/finder" completion bash)"
    elif [ -n "${ZSH_VERSION:-}" ]; then
        if ! command -v compdef >/dev/null 2>&1; then
            autoload -Uz compinit
            compinit -D
        fi
        eval "$("$VIRTUAL_ENV/bin/finder" completion zsh)"
    fi
fi'''
FISH_HOOK = '''if status is-interactive; and test -x "$VIRTUAL_ENV/bin/finder"
    "$VIRTUAL_ENV/bin/finder" completion fish | source
end'''


def candidates(words, views):
    """Return candidates for shell tokens, with the unfinished token last."""
    if len(words) < 2:
        return ()
    executable, *arguments, prefix = words
    if Path(executable).name == "finder-set-view":
        options = (*VIEW_OPTIONS, *SET_VIEW_OPTIONS, *HELP_OPTIONS)
    else:
        if not arguments:
            return matching((*COMMANDS, *HELP_OPTIONS), prefix)
        command, *arguments = arguments
        if command == "completion":
            if arguments:
                return ()
            return matching((*SHELLS, "install", *HELP_OPTIONS), prefix)
        if command not in COMMANDS:
            return ()
        options = (*VIEW_OPTIONS, *HELP_OPTIONS)
        if command == "set-view":
            options = (*options, *SET_VIEW_OPTIONS)

    wants_view = False
    has_directory = False
    literal = False
    for word in arguments:
        if wants_view:
            # Bash can split --view=VALUE into three completion tokens.
            wants_view = word == "="
        elif word == "--" and not literal:
            literal = True
        elif word == "--view" and not literal:
            wants_view = True
        elif literal or not word.startswith("-"):
            has_directory = True

    if wants_view:
        return matching(views, "" if prefix == "=" else prefix)
    if not literal and prefix.startswith("--view="):
        return matching((f"--view={view}" for view in views), prefix)
    if not literal and prefix.startswith("-"):
        return matching(options, prefix)
    return () if has_directory else (DIRECTORIES,)


def matching(values, prefix):
    return tuple(value for value in values if value.startswith(prefix))


def with_hook(text, hook):
    if BEGIN not in text and END not in text:
        text = text.rstrip("\n")
        return f"{text}\n\n{BEGIN}\n{hook}\n{END}\n"
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(BEGIN) > text.index(END):
        raise ValueError("invalid completion hook markers")
    start, end = text.index(BEGIN), text.index(END)
    return f"{text[:start]}{BEGIN}\n{hook}\n{text[end:]}"


def save_activation(path, original, updated):
    mode = stat.S_IMODE(path.stat().st_mode)
    number = 0
    while True:
        suffix = ".bak" if number == 0 else f".bak.{number}"
        backup = path.with_name(path.name + suffix)
        try:
            with backup.open("xb") as output:
                output.write(original)
        except FileExistsError:
            number += 1
        else:
            break
    backup.chmod(mode)

    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        staged = Path(output.name)
        try:
            output.write(updated)
            output.close()
            staged.chmod(mode)
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)
    return backup


def install():
    if sys.prefix == sys.base_prefix:
        raise ValueError("Completion installation requires a Python virtual environment.")
    directory = Path(sys.prefix) / "bin"
    pending = []
    for filename, hook in (("activate", POSIX_HOOK), ("activate.fish", FISH_HOOK)):
        path = directory / filename
        if not path.is_file():
            continue
        original = path.read_bytes()
        try:
            updated = with_hook(original.decode("utf-8"), hook).encode("utf-8")
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error
        pending.append((path, original, updated))
    if not pending:
        raise ValueError(f"No supported activation scripts found in {directory}.")
    for path, original, updated in pending:
        if original == updated:
            print(f"Completion already configured: {path}")
        else:
            backup = save_activation(path, original, updated)
            print(f"Configured completion in {path} (backup: {backup})")
    print("Reactivate the environment to load completion.")
    return 0
