#!/bin/bash
# Claude Code Profile Isolation Manager
# Run different LLM providers in separate Claude Code windows without config bleed.
#
# Design:
# - Auto-discovery: scan ~/.claude/settings/*.json, create one profile per file
# - Idempotent init: safe to run multiple times
# - Shared symlinks: skills, projects, hooks, agents all point back to ~/.claude
#   (exception: plugins/ is NOT shared as a whole — content sub-items are symlinked but
#    known_marketplaces.json is per-profile; see claude-plugins-sync.py for why)
# - Isolated state: each profile has its own .claude.json
# - Safe removal: rm only deletes the isolation directory, never shared data
#
# Usage:
#   source ~/.config/claude-switch-models-setup/claude-profiles.sh
#   claude-profiles-init              # initialize or repair profiles
#   claude-profile kimi               # launch a Kimi window
#   claude-profiles-doctor            # check state, symlinks, and CLAUDE.md imports
#   claude-profile-rm kimi            # remove a profile

# Override defaults via environment variables
CLAUDE_PROFILES_DIR="${CLAUDE_PROFILES_DIR:-$HOME/.claude-profiles}"
CLAUDE_BASE_DIR="${CLAUDE_BASE_DIR:-$HOME/.claude}"

# Resolve this script's own directory so the helper python (claude-plugins-sync.py)
# is found right next to it — self-contained whether sourced from the skill repo or
# from an installed copy (e.g. ~/.config/claude-switch-models-setup). Override with
# CLAUDE_PROFILES_CONFIG_DIR if you keep the helper somewhere else.
if [ -n "${ZSH_VERSION:-}" ]; then
    # zsh can echo `local name=value` assignments when TYPESET_SILENT is off.
    # This file is usually sourced from ~/.zshrc, so keep helper output clean.
    setopt TYPESET_SILENT 2>/dev/null || true
    _CP_SELF="$(eval 'print -r -- ${(%):-%x}')"
else
    _CP_SELF="${BASH_SOURCE[0]:-$0}"
fi
CLAUDE_PROFILES_CONFIG_DIR="${CLAUDE_PROFILES_CONFIG_DIR:-$(cd "$(dirname "$_CP_SELF")" >/dev/null 2>&1 && pwd)}"

# Internal constants
CLAUDE_JSON=".claude.json"
SETTINGS_DIR="settings"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_profile_dir() {
    local profile="$1"
    echo "$CLAUDE_PROFILES_DIR/$profile"
}

_settings_file() {
    local profile="$1"
    echo "$CLAUDE_BASE_DIR/$SETTINGS_DIR/$profile.json"
}

_is_profile_name_valid() {
    local profile="$1"
    [[ "$profile" =~ ^[a-zA-Z0-9_-]+$ ]]
}

# Keep each profile's local constraints while importing the default profile's
# user instructions. Claude Code 2.1.347 stopped loading ~/.claude instructions
# implicitly whenever CLAUDE_CONFIG_DIR selects one of these isolated profiles.
_profile_instructions() {
    local action="$1"
    local profile="$2"
    local profile_dir="$3"
    local main_instructions="$CLAUDE_BASE_DIR/CLAUDE.md"

    [ -f "$main_instructions" ] || return 0
    if ! command -v python3 >/dev/null 2>&1; then
        echo "[WARN] $profile: python3 is required to verify CLAUDE.md imports" >&2
        return 1
    fi

    python3 - "$action" "$profile" "$main_instructions" "$profile_dir/CLAUDE.md" "$HOME/.claude/CLAUDE.md" <<'PY'
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

action, profile, main_arg, target_arg, default_main_arg = sys.argv[1:]
main = Path(main_arg)
target = Path(target_arg)


def escape_import_path(path):
    # Claude's import grammar ends an unescaped path at its first space.
    return path.replace(" ", "\\ ")


import_line = "@~/.claude/CLAUDE.md" if main_arg == default_main_arg else "@" + escape_import_path(main_arg)
allowed = {import_line, "@" + escape_import_path(main_arg)}
allowed_bytes = {line.encode("utf-8") for line in allowed}


def warn(message):
    print(f"[WARN] {profile}: {message}", file=sys.stderr)


def mask_non_newlines(line):
    return bytes(char if char in (10, 13) else 32 for char in line)


def without_fenced_code(content):
    result = []
    fence = None
    for line in content.splitlines(keepends=True):
        if fence is not None:
            char, length = fence
            closing = re.match(
                rb"^ {0,3}" + re.escape(bytes([char])) + b"{" + str(length).encode() + rb",}[ \t]*(?:\r?\n)?$",
                line,
            )
            result.append(mask_non_newlines(line))
            if closing:
                fence = None
            continue

        opening = re.match(rb"^ {0,3}(`{3,}|~{3,})([^\r\n]*)", line)
        if opening:
            marker = opening.group(1)
            # Backtick fences cannot have a backtick in their info string.
            if marker[0] != 96 or b"`" not in opening.group(2):
                fence = (marker[0], len(marker))
                result.append(mask_non_newlines(line))
                continue
        result.append(line)
    return b"".join(result)


def without_code_spans(content):
    masked = bytearray(content)
    index = 0
    while index < len(content):
        if content[index] != 96:
            index += 1
            continue
        opening_end = index + 1
        while opening_end < len(content) and content[opening_end] == 96:
            opening_end += 1
        width = opening_end - index
        search = opening_end
        closing_end = None
        while search < len(content):
            if content[search] != 96:
                search += 1
                continue
            run_end = search + 1
            while run_end < len(content) and content[run_end] == 96:
                run_end += 1
            if run_end - search == width:
                closing_end = run_end
                break
            search = run_end
        if closing_end is None:
            index = opening_end
            continue
        for position in range(index, closing_end):
            if masked[position] not in (10, 13):
                masked[position] = 32
        index = closing_end
    return bytes(masked)


def has_import():
    if not target.is_file():
        return False
    content = target.read_bytes()
    active = without_code_spans(without_fenced_code(content))
    return any(line.strip() in allowed_bytes for line in active.splitlines())


try:
    # A link or hardlink to the main file already loads it directly. Never add
    # an import to that main file itself: it would become a self-import.
    if target.exists() and target.samefile(main):
        raise SystemExit(0)

    # Do not write through a profile-local symlink. An external file can stay
    # when it already imports the main instructions; otherwise leave it intact
    # and require an explicit owner decision.
    if target.is_symlink():
        if has_import():
            raise SystemExit(0)
        warn(f"refusing to modify symlinked CLAUDE.md; add {import_line} to its target explicitly")
        raise SystemExit(1)

    if target.exists() and not target.is_file():
        warn("refusing to replace CLAUDE.md because it is not a regular file; inspect and move it aside explicitly, then run claude-profiles-init")
        raise SystemExit(1)

    if has_import():
        raise SystemExit(0)

    if action == "check":
        print(f"[{profile}] ERROR: CLAUDE.md must import {import_line}; run: claude-profiles-init")
        raise SystemExit(1)

    original = target.read_bytes() if target.exists() else b""
    mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o600
    payload = import_line.encode("utf-8") + (b"\n" if not original else b"\n\n" + original)
    fd, temporary = tempfile.mkstemp(prefix=".CLAUDE.md.", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise
    print(f"[INIT] {profile}: ensured CLAUDE.md imports {import_line}")
except OSError as error:
    warn(f"could not verify CLAUDE.md: {error}")
    raise SystemExit(1)
PY
}

# ---------------------------------------------------------------------------
# Initialize all profiles (idempotent)
# ---------------------------------------------------------------------------

_sync_profile_plugins() {
    local source_syncer="$CLAUDE_PROFILES_CONFIG_DIR/sync-local-skill-sources.py"
    local syncer="$CLAUDE_PROFILES_CONFIG_DIR/claude-plugins-sync.py"
    local binding="$CLAUDE_BASE_DIR/.daymade-managed-sources"
    if { [ -e "$binding" ] || [ -L "$binding" ]; } && [ -z "${DAYMADE_MANAGED_SOURCE_FILE+x}" ]; then
        echo "ERROR: managed profile sync requires its declaration environment binding." >&2
        return 2
    fi
    if [ "${DAYMADE_MANAGED_SOURCE_FILE+x}" ]; then
        if ! command -v python3 >/dev/null 2>&1 || [ ! -f "$syncer" ] || [ ! -f "$source_syncer" ]; then
            echo "ERROR: managed profile sync requires Python and both paired sync helpers." >&2
            return 2
        fi
        DAYMADE_MANAGED_SOURCE_FILE="$DAYMADE_MANAGED_SOURCE_FILE" \
            CLAUDE_BASE_DIR="$CLAUDE_BASE_DIR" CLAUDE_PROFILES_DIR="$CLAUDE_PROFILES_DIR" \
            python3 "$source_syncer" --apply --quiet --claude-dir "$CLAUDE_BASE_DIR" --sync-profiles "$@"
        return $?
    fi
    if command -v python3 >/dev/null 2>&1 && { [ -f "$syncer" ] || [ -L "$syncer" ]; }; then
        if [ -f "$source_syncer" ] || [ -L "$source_syncer" ]; then
            CLAUDE_BASE_DIR="$CLAUDE_BASE_DIR" CLAUDE_PROFILES_DIR="$CLAUDE_PROFILES_DIR" \
                python3 "$source_syncer" --apply --quiet --claude-dir "$CLAUDE_BASE_DIR" --sync-profiles "$@"
        else
            CLAUDE_BASE_DIR="$CLAUDE_BASE_DIR" CLAUDE_PROFILES_DIR="$CLAUDE_PROFILES_DIR" \
                python3 "$syncer" "$@"
        fi
        return $?
    fi
    if [ "${1:-}" = --init-profiles ]; then
        echo "ERROR: Profile initialization requires python3 and $syncer to hold the sync guard." >&2
        return 2
    fi
    if command -v python3 >/dev/null 2>&1 && [ -f "$source_syncer" ]; then
        python3 "$source_syncer" --apply --quiet >/dev/null || return $?
    fi
    echo "[WARN] plugin sync SKIPPED: python3 or claude-plugins-sync.py missing ($syncer) — marketplaces may report 'corrupted installLocation'." >&2
}

claude-profiles-init() {
    local mode=ensure
    while [ $# -gt 0 ]; do
        case "$1" in
            --repair) mode=repair ;;
            -h|--help)
                echo "Usage: claude-profiles-init [--repair]"
                echo "  (no flag)  ensure state, shared links, and CLAUDE.md imports; report shared real-dir drift without touching it"
                echo "  --repair   also archive shared real-dir drift (.pre-symlink-bak-<ts>) and replace with symlinks"
                return 0
                ;;
            *) echo "claude-profiles-init: unknown argument: $1" >&2; return 1 ;;
        esac
        shift
    done

    _sync_profile_plugins --init-profiles "$mode"
}

_initialize_profile_state() (
    local repair=false
    [ "$1" = repair ] && repair=true
    local syncer="$CLAUDE_PROFILES_CONFIG_DIR/claude-plugins-sync.py"
    # Load the verifier without running the profile helper's standalone writer.
    python3 - "$syncer" "$2" "$PPID" <<'PY' || return 2
import runpy
import sys

try:
    helper = runpy.run_path(sys.argv[1])
    helper["verify_init_lock"](int(sys.argv[2]), int(sys.argv[3]))
    allowed = helper["preflight_profile_layout"](None)
except (OSError, ValueError, KeyError) as error:
    print(f"ERROR: cannot verify the profile initialization lock: {error}", file=sys.stderr)
    raise SystemExit(2)
raise SystemExit(0 if allowed else 2)
PY

    # Keep write helpers private to the guarded initialization subprocess.
    _profile_init_error() {
        printf 'ERROR: profile initialization: %s\n' "$*" >&2
        return 2
    }

    _profile_init_history() {
        python3 - "$syncer" "$@" <<'PY'
from pathlib import Path
import runpy
import sys

script, action, *targets = sys.argv[1:]
try:
    helper = runpy.run_path(script)
    if action == "profiles":
        helper["preflight_init_write_targets"](targets)
    else:
        history = helper["init_history_targets"]()
        for target in targets:
            helper["init_write_target"](Path(target), history, subtree=action == "move")
except (OSError, ValueError, RuntimeError, KeyError) as error:
    print(f"ERROR: profile initialization: {error}", file=sys.stderr)
    raise SystemExit(2)
PY
    }

    _profile_init_config() {
        python3 - "$syncer" "$@" <<'PY'
import json
import os
from pathlib import Path
import runpy
import stat
import sys
import tempfile

script, action, filename, command = sys.argv[1:]
path = Path(filename)


def binding(destination):
    try:
        info = destination.stat()
    except FileNotFoundError:
        return None
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


try:
    destination = path
    if action == "write":
        helper = runpy.run_path(script)
        verify_target = helper["init_write_target"]
        history_targets = helper["init_history_targets"]
        destination = verify_target(path, history_targets(), config=True)
        original = binding(destination)
    exists = os.path.lexists(path)
    if exists:
        if not destination.is_file():
            raise ValueError("expected a readable regular JSON file")
        with destination.open(encoding="utf-8") as stream:
            data = json.load(stream)
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
    else:
        data = {}
    if action == "read":
        status = data.get("statusLine")
        if isinstance(status, dict) and status.get("command"):
            print(status["command"])
    elif command:
        status = data.setdefault("statusLine", {})
        if not isinstance(status, dict):
            raise ValueError("statusLine must be an object")
        wanted = {**status, "command": command, "type": "command"}
        wanted.setdefault("padding", 0)
        if wanted != status:
            if exists and not os.access(destination, os.W_OK):
                raise ValueError("statusLine configuration is not writable")
            if action == "write":
                data["statusLine"] = wanted
                mode = stat.S_IMODE(destination.stat().st_mode) if exists else 0o600
                fd, temporary = tempfile.mkstemp(prefix=".settings.json.", dir=destination.parent)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as stream:
                        json.dump(data, stream, indent=2, ensure_ascii=False)
                        stream.write("\n")
                    os.chmod(temporary, mode)
                    if (verify_target(path, history_targets(), config=True) != destination
                            or binding(destination) != original):
                        raise ValueError("statusLine configuration changed before replacement")
                    os.replace(temporary, destination)
                finally:
                    if os.path.lexists(temporary):
                        os.unlink(temporary)
except (OSError, ValueError, RuntimeError, KeyError) as error:
    print(f"ERROR: profile initialization: {path}: {error}", file=sys.stderr)
    raise SystemExit(2)
PY
    }

    _profile_init_shared_dir() {
        local action="$1" source="$2" target="$3" repair="$4" stamp="$5"
        if [ -L "$target" ]; then
            [ -d "$target" ] || _profile_init_error "expected a directory at $target"
            return $?
        fi
        local archive=""
        if [ -e "$target" ]; then
            if [ "$repair" = false ] && [ -d "$target" ]; then
                if [ "$action" = apply ]; then
                    echo "[WARN] $target is a real dir, not a symlink (run: claude-profiles-init --repair)" >&2
                fi
                return 0
            fi
            if [ "$repair" = false ] || { [ ! -d "$target" ] && [ ! -f "$target" ]; }; then
                _profile_init_error "expected a directory at $target"
                return 2
            fi
            archive="$target.pre-symlink-bak-$stamp"
            if [ -e "$archive" ] || [ -L "$archive" ]; then
                _profile_init_error "repair archive already exists at $archive"
                return 2
            fi
        fi
        if [ -n "$archive" ]; then
            _profile_init_history move "$target" "$archive" || return 2
        else
            _profile_init_history path "$target" || return 2
        fi
        [ "$action" = apply ] || return 0
        if [ ! -d "$source" ]; then
            _profile_init_error "expected a shared directory at $source"
            return 2
        fi
        if [ -n "$archive" ] && ! mv "$target" "$archive"; then
            _profile_init_error "could not archive $target"
            return 2
        fi
        if ! python3 -c 'import os, sys; os.symlink(sys.argv[1], sys.argv[2])' "$source" "$target"; then
            if [ -n "$archive" ]; then
                if [ ! -e "$target" ] && [ ! -L "$target" ] && mv "$archive" "$target"; then
                    _profile_init_error "could not link $target; restored its original entry"
                else
                    _profile_init_error "could not link $target; original entry remains at $archive"
                fi
            else
                _profile_init_error "could not link $target to $source"
            fi
            return 2
        fi
        if [ -n "$archive" ]; then
            echo "[INIT] REPAIRED $target (archived at $archive)"
        else
            echo "[INIT] symlinked $target"
        fi
    }

    local settings_root="$CLAUDE_BASE_DIR/$SETTINGS_DIR"
    local path
    for path in "$CLAUDE_PROFILES_DIR" "$settings_root" "$CLAUDE_BASE_DIR/plugins"; do
        if { [ -e "$path" ] || [ -L "$path" ]; } && { [ ! -d "$path" ] || [ ! -x "$path" ]; }; then
            _profile_init_error "expected an accessible directory at $path"
            return 2
        fi
    done
    local statusline_cmd stamp=""
    statusline_cmd=$(_profile_init_config read "$CLAUDE_BASE_DIR/settings.json" "") || return 2
    if [ -z "$statusline_cmd" ] && [ -x "$HOME/.claude/statusline.sh" ]; then
        statusline_cmd="$HOME/.claude/statusline.sh"
    fi
    if [ "$repair" = true ]; then
        stamp=$(date +%Y%m%d-%H%M%S) || { _profile_init_error "could not name repair archives"; return 2; }
    fi
    local -a profiles=() shared_dirs=()
    local settings_file profile profile_dir subdir_path subname
    for settings_file in "$settings_root"/*.json; do
        [ -f "$settings_file" ] || continue
        profile="${settings_file##*/}"
        profile="${profile%.json}"
        [ "$profile" != default ] || continue
        if ! _is_profile_name_valid "$profile"; then
            echo "[SKIP] Invalid profile name: $profile"
            continue
        fi
        profiles+=("$profile")
    done
    for subdir_path in "$CLAUDE_BASE_DIR"/*; do
        [ -d "$subdir_path" ] || continue
        # The profile sync owns plugins and its per-profile registry.
        [ "${subdir_path##*/}" != plugins ] || continue
        shared_dirs+=("$subdir_path")
    done

    # Validate every selected profile before modifying any of them.
    _profile_init_history profiles "${profiles[@]}" || return 2
    for profile in "${profiles[@]}"; do
        profile_dir="$CLAUDE_PROFILES_DIR/$profile"
        if { [ -e "$profile_dir" ] || [ -L "$profile_dir" ]; } && { [ ! -d "$profile_dir" ] || [ ! -x "$profile_dir" ]; }; then
            _profile_init_error "expected an accessible directory at $profile_dir"
            return 2
        fi
        _profile_init_config check "$profile_dir/$CLAUDE_JSON" "" || return 2
        _profile_init_config check "$profile_dir/settings.json" "$statusline_cmd" || return 2
        for subdir_path in "${shared_dirs[@]}"; do
            subname="${subdir_path##*/}"
            _profile_init_shared_dir check "$subdir_path" "$profile_dir/$subname" "$repair" "$stamp" || return 2
        done
    done

    # Profile convergence also visits existing profiles without a provider preset.
    for profile_dir in "$CLAUDE_PROFILES_DIR"/*/; do
        [ -d "$profile_dir" ] || continue
        path="${profile_dir%/}/plugins"
        if [ -e "$path" ] && [ ! -d "$path" ]; then
            _profile_init_error "expected a plugin directory at $path"
            return 2
        fi
    done

    if [ ! -d "$CLAUDE_PROFILES_DIR" ]; then
        _profile_init_history path "$CLAUDE_PROFILES_DIR" || return 2
    fi
    mkdir -p "$CLAUDE_PROFILES_DIR" || { _profile_init_error "could not create $CLAUDE_PROFILES_DIR"; return 2; }
    local count=0 skipped=0 instruction_issues=0
    for profile in "${profiles[@]}"; do
        profile_dir="$CLAUDE_PROFILES_DIR/$profile"
        if [ ! -d "$profile_dir" ]; then
            _profile_init_history path "$profile_dir" || return 2
        fi
        mkdir -p "$profile_dir" || { _profile_init_error "could not create $profile_dir"; return 2; }

        # Create empty .claude.json if missing. Claude Code reads this file from
        # CLAUDE_CONFIG_DIR; legacy claude.json files are left in place but are not
        # sufficient for modern Claude Code launches.
        if [ ! -f "$profile_dir/$CLAUDE_JSON" ]; then
            _profile_init_history path "$profile_dir/$CLAUDE_JSON" || return 2
            if ! (set -C; printf '{}\n' > "$profile_dir/$CLAUDE_JSON"); then
                _profile_init_error "could not create $profile_dir/$CLAUDE_JSON"
                return 2
            fi
            echo "[INIT] $profile: created $CLAUDE_JSON"
            count=$((count + 1))
        fi

        if [ -n "$statusline_cmd" ]; then
            _profile_init_config write "$profile_dir/settings.json" "$statusline_cmd" || return 2
        fi
    done

    # Complete required configuration writes before touching existing shared paths.
    for profile in "${profiles[@]}"; do
        profile_dir="$CLAUDE_PROFILES_DIR/$profile"
        for subdir_path in "${shared_dirs[@]}"; do
            subname="${subdir_path##*/}"
            _profile_init_shared_dir apply "$subdir_path" "$profile_dir/$subname" "$repair" "$stamp" || return 2
        done

        # Prune obsolete profile links that point back into ~/.claude after the base
        # item has been removed. This keeps doctor useful when Claude Code creates and
        # later removes optional runtime directories such as image-cache/.
        for stale_link in "$profile_dir"/*; do
            [ -L "$stale_link" ] || continue
            [ ! -e "$stale_link" ] || continue

            local stale_target
            stale_target=$(readlink "$stale_link") || { _profile_init_error "could not inspect $stale_link"; return 2; }
            case "$stale_target" in
                "$CLAUDE_BASE_DIR"/*)
                    _profile_init_history path "$stale_link" || return 2
                    rm "$stale_link" || { _profile_init_error "could not prune $stale_link"; return 2; }
                    echo "[INIT] $profile: pruned stale symlink $(basename "$stale_link")"
                    ;;
            esac
        done

        if [ ! -L "$profile_dir/CLAUDE.md" ]; then
            _profile_init_history path "$profile_dir/CLAUDE.md" || return 2
        fi
        if ! _profile_instructions ensure "$profile" "$profile_dir"; then
            instruction_issues=$((instruction_issues + 1))
        fi

        skipped=$((skipped + 1))
    done

    echo ""
    echo "Initialized/verified $skipped profile(s), created $count new .claude.json."
    echo "Profiles directory: $CLAUDE_PROFILES_DIR"
    # Completion codes for initialize_profiles_locked in claude-plugins-sync.py.
    if [ "$instruction_issues" -gt 0 ]; then
        echo "Found $instruction_issues CLAUDE.md import issue(s); resolve the warnings above and re-run claude-profiles-init." >&2
        return 11
    fi
    return 10
)

# ---------------------------------------------------------------------------
# Launch a profile
# ---------------------------------------------------------------------------

# claude-profile-native-command-api: 1
claude-profile-with-command() {
    local native_command="${1:-}"
    case "$native_command" in
        /*) [ -f "$native_command" ] && [ -x "$native_command" ] || return 126 ;;
        *) echo 'native profile command must be an absolute executable' >&2; return 64 ;;
    esac
    shift
    _claude-profile-launch "$native_command" "$@"
}

claude-profile() {
    _claude-profile-launch '' "$@"
}

_claude-profile-launch() {
    local native_command="$1"
    shift
    local profile="${1:-}"
    shift || true

    if [ -z "$profile" ]; then
        echo "Usage: claude-profile <profile> [extra-args...]" >&2
        echo "Available profiles:" >&2
        claude-profiles-ls >&2
        return 1
    fi

    local profile_dir
    profile_dir=$(_profile_dir "$profile")

    if [ ! -d "$profile_dir" ]; then
        echo "Error: Profile '$profile' not found." >&2
        echo "Run: claude-profiles-init" >&2
        return 1
    fi

    local settings_file
    settings_file=$(_settings_file "$profile")

    if [ ! -f "$settings_file" ]; then
        echo "Error: Settings file not found: $settings_file" >&2
        return 1
    fi

    echo "[LAUNCH] Profile: $profile"
    echo "[LAUNCH] Config dir: $profile_dir"
    echo "[LAUNCH] Settings: $settings_file"
    echo ""

    # Sync THIS profile's plugin marketplace metadata (root-cause fix; replaces the old
    # fix-marketplace-paths.py, which CAUSED the corruption by rewriting the shared file).
    # --profile limits work + concurrent writes to the profile being launched; stdout is
    # quiet on this hot path, but errors stay on stderr (not /dev/null) so failures show.
    _sync_profile_plugins --profile "$profile" >/dev/null || return $?

    if [ -n "$native_command" ]; then
        CLAUDE_CONFIG_DIR="$profile_dir" "$native_command" --settings "$settings_file" "$@"
    else
        CLAUDE_CONFIG_DIR="$profile_dir" claude --settings "$settings_file" "$@"
    fi
}

# ---------------------------------------------------------------------------
# List profiles
# ---------------------------------------------------------------------------

claude-profiles-ls() {
    if [ ! -d "$CLAUDE_PROFILES_DIR" ]; then
        echo "No profiles initialized yet."
        return 0
    fi

    for profile_dir in "$CLAUDE_PROFILES_DIR"/*/; do
        [ -d "$profile_dir" ] || continue

        local profile
        profile=$(basename "$profile_dir")

        local profile_status="ok"
        if [ ! -f "$profile_dir/$CLAUDE_JSON" ]; then
            profile_status="MISSING_CLAUDE_JSON"
        fi

        printf "  %-20s %s\n" "$profile" "$profile_status"
    done
}

# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

claude-profiles-doctor() {
    if [ ! -d "$CLAUDE_PROFILES_DIR" ]; then
        echo "No profiles directory found. Run: claude-profiles-init"
        return 1
    fi

    local issues=0

    for profile_dir in "$CLAUDE_PROFILES_DIR"/*/; do
        [ -d "$profile_dir" ] || continue

        local profile
        profile=$(basename "$profile_dir")
        local profile_issues=0

        # Orphan profile: the claude-profiles/ directory exists but there is no
        # settings/<profile>.json to drive it. init only processes profiles with
        # a settings file, so this profile's symlinks are never maintained and
        # `claude-profile <name>` will fail to launch (settings not found).
        # Skip the rest — symlink/drift checks are moot when init won't maintain
        # the profile at all.
        if [ ! -f "$CLAUDE_BASE_DIR/$SETTINGS_DIR/$profile.json" ]; then
            echo "[$profile] WARN: orphan profile — no $SETTINGS_DIR/$profile.json; claude-profile $profile fails. Run: claude-profile-rm $profile (or recreate settings)"
            issues=$((issues + 1))
            continue
        fi

        if [ ! -f "$profile_dir/$CLAUDE_JSON" ]; then
            echo "[$profile] ERROR: Missing $CLAUDE_JSON"
            profile_issues=$((profile_issues + 1))
        fi

        if ! _profile_instructions check "$profile" "$profile_dir"; then
            profile_issues=$((profile_issues + 1))
        fi

        for link in "$profile_dir"/*; do
            [ -L "$link" ] || continue
            if [ ! -e "$link" ]; then
                local link_target
                link_target=$(readlink "$link" 2>/dev/null || true)
                case "$link_target" in
                    "$CLAUDE_BASE_DIR"/*)
                        echo "[$profile] ERROR: Broken base-owned shared symlink: $link -> $link_target; run: claude-profiles-init to prune the stale link"
                        ;;
                    *)
                        if [ -n "$link_target" ]; then
                            echo "[$profile] ERROR: Broken external symlink: $link -> $link_target; claude-profiles-init preserves it; restore the target or remove the link explicitly after inspection"
                        else
                            echo "[$profile] ERROR: Broken symlink with an unreadable target: $link; claude-profiles-init cannot classify it; inspect and resolve it explicitly"
                        fi
                        ;;
                esac
                profile_issues=$((profile_issues + 1))
            fi
        done

        # Drift detection: every shared content subdir (skills/projects/hooks/
        # agents/commands/...) MUST be a symlink back into ~/.claude. A real
        # directory here means the profile predates the symlink-convergence
        # design (or was created by hand) and is silently drifting — its
        # skills/projects/hooks/agents diverge from the main ~/.claude copy,
        # undetectable by the broken-symlink check above.
        # plugins/ is the one legitimate real dir (per-profile known_marketplaces.json
        # lives inside it; its content sub-items are themselves symlinked).
        for item in "$profile_dir"/*; do
            [ -d "$item" ] || continue
            [ -L "$item" ] && continue
            local dname
            dname=$(basename "$item")
            case "$dname" in
                # CLAUDE.md is a per-profile regular file, not shared-directory
                # drift. _profile_instructions owns its targeted manual-recovery
                # warning; --repair must not suggest replacing it.
                CLAUDE.md|plugins|plugins.pre-sync-*|*.pre-symlink-bak-*)
                    continue
                    ;;
            esac
            # Only flag as drift when the main ~/.claude actually has this dir to
            # symlink back to. A real dir with NO main counterpart is profile-local
            # data this profile alone produced (a skill workspace, a usage report),
            # not drift — init cannot repair it (no source) and must not touch it.
            [ -e "$CLAUDE_BASE_DIR/$dname" ] || continue
            echo "[$profile] WARN: $dname is a real directory (expected symlink to $CLAUDE_BASE_DIR/$dname) — drift; run: claude-profiles-init --repair"
            profile_issues=$((profile_issues + 1))
        done

        for item in "$profile_dir"/*; do
            [ -e "$item" ] || continue
            local name
            name=$(basename "$item")
            if [ -f "$item" ]; then
                # Expected real files: per-profile state + Claude Code runtime +
                # backups written by this skill's own sync scripts.
                case "$name" in
                    "$CLAUDE_JSON"|claude.json|settings.json|CLAUDE.md|history.jsonl|daemon.log|daemon.lock|daemon.status.json|stats-cache.json|gh-pr-status-cache.json|mcp-needs-auth-cache.json|.last-cleanup|.last-update-result.json|.claude.claude.json.bak-*|settings.json.bak*|settings.json.sync-backup)
                        continue
                        ;;
                esac
                echo "[$profile] WARN: Unexpected real file: $name"
            fi
        done

        if [ $profile_issues -eq 0 ]; then
            echo "[$profile] OK"
        else
            issues=$((issues + profile_issues))
        fi
    done

    echo ""
    if [ $issues -eq 0 ]; then
        echo "All profiles healthy."
    else
        echo "Found $issues issue(s). Run claude-profiles-init for routine state/import drift and base-owned stale shared links; follow targeted warnings above for other issues; use --repair only for shared real-directory drift."
        return 1
    fi
}

# ---------------------------------------------------------------------------
# Safe removal
# ---------------------------------------------------------------------------

claude-profile-rm() {
    local profile="${1:-}"

    if [ -z "$profile" ]; then
        echo "Usage: claude-profile-rm <profile>" >&2
        return 1
    fi

    local profile_dir
    profile_dir=$(_profile_dir "$profile")

    if [ ! -d "$profile_dir" ]; then
        echo "Error: Profile '$profile' not found."
        return 1
    fi

    local has_real_files=false
    for item in "$profile_dir"/*; do
        [ -e "$item" ] || continue
        local name
        name=$(basename "$item")

        if [ "$name" = "$CLAUDE_JSON" ] || [ "$name" = "claude.json" ]; then
            continue
        fi

        if [ -L "$item" ]; then
            continue
        fi

        # Real files/dirs the per-profile structure legitimately creates:
        #   plugins/      — content symlinks + independent known_marketplaces.json (rebuildable)
        #   settings.json — per-profile statusLine, written by init
        #   CLAUDE.md     — global import plus optional profile-local constraints
        if [ "$name" = "plugins" ] || [ "$name" = "settings.json" ] || [ "$name" = "CLAUDE.md" ]; then
            continue
        fi
        # pre-sync backups hold a profile's salvaged old real plugins dir — allowed, but
        # surfaced so the user knows this safety copy is removed together with the profile.
        if [[ "$name" == plugins.pre-sync-* ]]; then
            echo "NOTE: will also delete salvaged backup: $name"
            continue
        fi

        has_real_files=true
        echo "WARN: Unexpected real file found: $name"
    done

    if [ "$has_real_files" = true ]; then
        echo ""
        echo "ABORT: Profile directory contains unexpected real files."
        echo "Manual inspection required: $profile_dir"
        return 1
    fi

    echo "Profile directory contents:"
    ls -la "$profile_dir"
    echo ""
    read -rp "Confirm deletion of '$profile' isolation directory? [y/N] " confirm

    if [[ ! "$confirm" =~ ^[Yy]$ ]]; then
        echo "Cancelled."
        return 1
    fi

    rm -rf "$profile_dir"
    echo "Removed profile isolation directory: $profile"
}

# ---------------------------------------------------------------------------
# Help
# ---------------------------------------------------------------------------

claude-profiles-help() {
    cat <<'EOF'
Claude Code Profile Isolation Manager

Commands:
  claude-profiles-init [--repair]   Initialize/verify profiles; --repair fixes shared-dir drift
  claude-profile <name>            Launch a profile
  claude-profiles-ls                List profiles
  claude-profiles-doctor            Check state, symlinks, and CLAUDE.md imports
  claude-profile-rm <name>         Remove a profile's isolation directory
  claude-profiles-help              Show this help

Environment:
  CLAUDE_PROFILES_DIR         Profile isolation root (default: ~/.claude-profiles)
  CLAUDE_BASE_DIR             Main Claude config dir (default: ~/.claude)
  CLAUDE_PROFILES_CONFIG_DIR  Where claude-plugins-sync.py lives
                              (default: ~/.config/claude-switch-models-setup)
  DAYMADE_SKILL_SOURCE_REPOS  Optional colon-separated local source repos

Shell aliases (add to ~/.zshrc or ~/.bashrc):
  alias csk='claude-profile kimi'              # Kimi K3 (1M context)
  alias csd='claude-profile deepseek'
  alias csg='claude-profile glm'
  alias css='claude-profile stepfun'
Per-plan/billing variants of one provider are separate profiles, e.g.:
  alias cssplan='claude-profile step-plan'     # StepFun subscription plan endpoint
  alias cssp='claude-profile step-pay'         # StepFun pay-as-you-go
EOF
}
