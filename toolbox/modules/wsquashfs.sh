#!/bin/bash

WSQ_WINDOWS_DIR="/userdata/roms/windows"
WSQ_TEMPLATES_DIR="$WT_HOME/templates"
WSQ_STATE_DIR="$WT_HOME/state"
WSQ_STATE_FILE="$WSQ_STATE_DIR/wsquashfs-builder.json"
WSQ_HELPER="$WT_ROOT/helpers/wsquashfs_builder.py"
WSQ_SAVE_ROOT="/userdata/saves/windows"
WSQ_CONF="/userdata/system/batocera.conf"
source "$WT_ROOT/modules/wsquashfs-update.sh"
source "$WT_ROOT/modules/wsquashfs-dotnet.sh"

wsq_list_templates() {
    [ -d "$WSQ_TEMPLATES_DIR" ] || return 0
    find "$WSQ_TEMPLATES_DIR" -maxdepth 1 -type f \
        \( -iname '*.prefix' -o -iname '*.wsquashfs' \) -print 2>/dev/null | sort -f
}

wsq_source_folder_visible() {
    local name="$1"
    case "$name" in .*) return 1 ;; esac
    # Exact folder names, ignoring case: do not hide games such as
    # "Video Game.wine" merely because their name contains a media keyword.
    case "${name,,}" in
        media|medias|médias|image|images|video|videos|vidéos|manual|manuals|\
        music|musiques|marquee|marquees|thumbnail|thumbnails|\
        screenshot|screenshots|fanart|fanarts|boxart|boxarts|\
        boxback|boxbacks|wheel|wheels|mix|mixes|titleshot|titleshots|\
        cover|covers|snap|snaps|downloaded_images|downloaded_videos)
            return 1 ;;
    esac
    return 0
}

wsq_select_source_game() {
    local -a items=()
    local rows="" path matched idx=1 choice

    [ -d "$WSQ_WINDOWS_DIR" ] || {
        msgbox "$(i18n wsq_create_title)" "$(i18n wsq_windows_missing "$WSQ_WINDOWS_DIR")"
        return 1
    }

    while IFS=$'\t' read -r path matched; do
        [ -d "$path" ] || continue
        wsq_source_folder_visible "${path##*/}" || continue

        items+=("$idx" "${path#"$WSQ_WINDOWS_DIR"/}")
        rows+="$path"$'\n'
        idx=$((idx+1))
    done < <(python3 "$WSQ_UPDATE_HELPER" listing "$WSQ_WINDOWS_DIR" sources)

    if [ "${#items[@]}" -eq 0 ]; then
        msgbox "$(i18n wsq_create_title)" "$(i18n wsq_no_source_games "$WSQ_WINDOWS_DIR")"
        return 1
    fi

    choice="$(WT_MENU_LIST=1 menu_select "$(i18n wsq_create_title)" "$(i18n wsq_credit)\n\n$(i18n wsq_create_purpose)\n\n$(i18n wsq_version_warning)\n\n$(i18n wsq_source_prompt)" "${items[@]}")" || return 1
    sed -n "${choice}p" <<< "$rows"
}

WSQ_PREFIX_CATALOG_URL="https://raw.githubusercontent.com/Thomson67/batocera-wine-runners/main/prefixes.json"
WSQ_SELECTED_TEMPLATE=""

wsq_default_template_metadata() {
    local catalog_tmp
    catalog_tmp="$(mktemp /tmp/uwt-prefix-catalog.XXXXXX)" || return 1

    if ! download_file "$WSQ_PREFIX_CATALOG_URL" "$catalog_tmp" >/dev/null 2>&1; then
        rm -f -- "$catalog_tmp"
        return 2
    fi

    python3 - "$catalog_tmp" <<'PY'
import json
import os
import sys

path=sys.argv[1]
try:
    with open(path, encoding="utf-8") as f:
        data=json.load(f)
except Exception:
    raise SystemExit(2)

entries=[x for x in data.get("prefixes", []) if x.get("default") is True]
if len(entries) != 1:
    raise SystemExit(3)

x=entries[0]
required=("name","version","file","size_bytes","download_url","sha256")
if any(k not in x for k in required):
    raise SystemExit(4)

filename=str(x["file"])
if not filename or filename != os.path.basename(filename):
    raise SystemExit(5)

sha=str(x["sha256"]).lower()
if len(sha) != 64:
    raise SystemExit(6)
try:
    int(sha, 16)
except ValueError:
    raise SystemExit(6)

try:
    size=int(x["size_bytes"])
except Exception:
    raise SystemExit(7)
if size <= 0:
    raise SystemExit(7)

for value in (x["name"], x["version"], filename, size, x["download_url"], sha):
    print(value)
PY
    local rc=$?
    rm -f -- "$catalog_tmp"
    return "$rc"
}

wsq_template_terminal_notice() {
    local body="$1"

    # wsq_select_template is called inside command substitution:
    #   template="$(wsq_select_template)"
    # Never write interactive UI to stdout here, otherwise it is captured as
    # part of the selected template path and the terminal appears blank.
    if [ -r /dev/tty ] && [ -w /dev/tty ]; then
        wt_clear_tty
        {
            printf '==== %s ====\n\n' "$(i18n wsq_templates_download_title)"
            printf '%b\n\n' "$body"
            printf '%s' "$(i18n press_enter)"
        } > /dev/tty
        read -r _ < /dev/tty
        wt_clear_tty
    else
        printf '==== %s ====\n\n%b\n\n%s' \
            "$(i18n wsq_templates_download_title)" "$body" "$(i18n press_enter)" >&2
        read -r _
    fi
}

wsq_install_default_template() {
    local -a meta=()
    local name version filename size url sha size_human free_bytes free_human dest tmp actual_size actual_sha

    while IFS= read -r line; do
        meta+=("$line")
    done < <(wsq_default_template_metadata)

    [ "${#meta[@]}" -eq 6 ] || {
        wsq_template_terminal_notice "$(i18n wsq_template_catalog_failed)"
        return 1
    }

    name="${meta[0]}"
    version="${meta[1]}"
    filename="${meta[2]}"
    size="${meta[3]}"
    url="${meta[4]}"
    sha="${meta[5]}"
    size_human="$(human_bytes "$size")"

    free_bytes="$(df -Pk "$WT_HOME" 2>/dev/null | awk 'NR==2 {print $4 * 1024}' | cut -d. -f1)"
    case "$free_bytes" in ''|*[!0-9]*) free_bytes=0 ;; esac
    free_human="$(human_bytes "$free_bytes")"

    local download_choice
    download_choice="$(menu_select "$(i18n wsq_templates_download_title)" \
        "$(i18n wsq_templates_download_prompt "$name" "$version" "$size_human" "$WSQ_TEMPLATES_DIR" "$free_human")" \
        "1" "$(i18n yes)" \
        "0" "$(i18n no)")" || return 1
    [ "$download_choice" = "1" ] || return 1

    if [ "$free_bytes" -gt 0 ] && [ "$free_bytes" -lt "$size" ]; then
        wsq_template_terminal_notice "$(i18n wsq_template_no_space "$size_human" "$free_human")"
        return 1
    fi

    mkdir -p "$WSQ_TEMPLATES_DIR" || {
        wsq_template_terminal_notice "$(i18n wsq_template_dir_failed "$WSQ_TEMPLATES_DIR")"
        return 1
    }

    dest="$WSQ_TEMPLATES_DIR/$filename"
    tmp="$dest.download-$$"
    rm -f -- "$tmp"

    if [ -w /dev/tty ]; then
        wt_clear_tty
        {
            printf '==== %s ====\n\n' "$(i18n wsq_templates_download_title)"
            printf '%b\n\n' "$(i18n wsq_template_downloading "$name" "$size_human")"
        } > /dev/tty
    fi

    if ! download_file "$url" "$tmp" 2>/dev/tty; then
        rm -f -- "$tmp"
        wsq_template_terminal_notice "$(i18n wsq_template_download_failed)"
        return 1
    fi

    actual_size="$(wc -c < "$tmp" 2>/dev/null | tr -d '[:space:]')"
    if [ "$actual_size" != "$size" ]; then
        rm -f -- "$tmp"
        wsq_template_terminal_notice "$(i18n wsq_template_size_failed "$size" "$actual_size")"
        return 1
    fi

    actual_sha="$(sha256sum "$tmp" 2>/dev/null | awk '{print $1}')"
    if [ "$actual_sha" != "$sha" ]; then
        rm -f -- "$tmp"
        wsq_template_terminal_notice "$(i18n wsq_template_checksum_failed)"
        return 1
    fi

    if ! mv -f -- "$tmp" "$dest"; then
        rm -f -- "$tmp"
        wsq_template_terminal_notice "$(i18n wsq_template_install_failed)"
        return 1
    fi

    wt_log "WSquashFS: default prefix template installed: $dest ($size_human, version $version)"
    return 0
}

wsq_select_template() {
    local -a items=()
    local rows="" path idx=1 choice

    WSQ_SELECTED_TEMPLATE=""

    while IFS= read -r path; do
        [ -n "$path" ] || continue
        items+=("$idx" "$(basename "$path")")
        rows+="$path"$'\n'
        idx=$((idx+1))
    done < <(wsq_list_templates)

    if [ "${#items[@]}" -eq 0 ]; then
        wsq_install_default_template || return 1

        items=()
        rows=""
        idx=1
        while IFS= read -r path; do
            [ -n "$path" ] || continue
            items+=("$idx" "$(basename "$path")")
            rows+="$path"$'\n'
            idx=$((idx+1))
        done < <(wsq_list_templates)

        [ "${#items[@]}" -gt 0 ] || {
            wsq_template_terminal_notice "$(i18n wsq_templates_none "$WSQ_TEMPLATES_DIR")"
            return 1
        }
    fi

    choice="$(WT_MENU_LIST=1 menu_select "$(i18n wsq_templates_title)" "$(i18n wsq_templates_prompt)" "${items[@]}")" || return 1
    WSQ_SELECTED_TEMPLATE="$(sed -n "${choice}p" <<< "$rows")"
    [ -n "$WSQ_SELECTED_TEMPLATE" ]
}

wsq_clean_name() {
    local name="$1"
    python3 "$WSQ_HELPER" clean-name "$name"
}

wsq_prepare_prefix() {
    local source="$1" template="$2" game_name="$3" target="$4"
    local tmp parent copy=0 source_record physical physical_parent
    source_record="$(rom_link pin "$source")" || return 1
    physical="$(rom_link check "$source" "$source_record")" || return 1
    if rom_link linked "$source" --root "$WSQ_WINDOWS_DIR"; then
        copy=1
    else
        [ "$?" = 1 ] || return 1
    fi
    parent="$(dirname "$target")"
    physical_parent="$(readlink -f -- "$parent")" || return 1
    [[ "$physical_parent/" != "$physical/"* ]] || return 1
    tmp="$parent/.uwt-prefix-$$"

    [ ! -e "$target" ] && [ ! -L "$target" ] || return 2
    [ ! -e "$tmp" ] && [ ! -L "$tmp" ] || return 2

    # A Toolbox terminal can inherit a lower file limit than an SSH shell.
    # Keep the raised limit local to extraction and bound parallel open files.
    if ! (
        ulimit -Sn "$(ulimit -Hn)" 2>/dev/null || true
        printf 'Prefix extraction open files: soft=%s hard=%s\n' \
            "$(ulimit -Sn)" "$(ulimit -Hn)"
        unsquashfs -processors 1 -f -q -no-xattrs -d "$tmp" "$template"
    ); then
        rm -rf -- "$tmp"
        return 3
    fi

    [ -d "$tmp/drive_c" ] && [ ! -L "$tmp/drive_c" ] &&
        [ ! -L "$tmp/drive_c/users" ] && [ ! -L "$tmp/drive_c/game" ] || {
        rm -rf -- "$tmp"
        return 4
    }

    if ! rom_link check "$source" "$source_record" >/dev/null; then
        rm -rf -- "$tmp"
        return 6
    fi
    if [ "$copy" = 1 ]; then
        # A linked source can live on another disk or serve several games.
        if ! mkdir -p -- "$tmp/drive_c/game" ||
           ! cp -a -- "$physical/." "$tmp/drive_c/game/" ||
           ! rom_link check "$source" "$source_record" >/dev/null; then
            rm -rf -- "$tmp"
            return 6
        fi
    fi

    if ! mv -nT -- "$tmp" "$target" || [ -d "$tmp" ]; then
        rm -rf -- "$tmp"
        return 5
    fi

    mkdir -p "$target/drive_c/game" "$target/drive_c/users/steamuser"

    if [ "$copy" = 0 ]; then
        local item base
        shopt -s dotglob nullglob
        for item in "$source"/*; do
            base="$(basename "$item")"
            [ "$item" = "$target" ] && continue
            if ! mv -- "$item" "$target/drive_c/game/"; then
                # All game items already moved came from this source directory and
                # drive_c/game was created empty above. Roll them back using
                # same-filesystem renames so a partial preparation does not split
                # a very large game between two locations.
                local rollback
                for rollback in "$target/drive_c/game"/*; do
                    mv -- "$rollback" "$source/" 2>/dev/null || true
                done
                shopt -u dotglob nullglob
                rm -rf -- "$target"
                return 6
            fi
        done
        shopt -u dotglob nullglob

        rmdir "$source" 2>/dev/null || true
    fi

    if [ -e "$target/drive_c/users/root" ] || [ -L "$target/drive_c/users/root" ]; then
        if [ -L "$target/drive_c/users/root" ]; then
            rm -f -- "$target/drive_c/users/root"
        elif [ -d "$target/drive_c/users/root" ]; then
            rm -rf -- "$target/drive_c/users/root"
        else
            rm -f -- "$target/drive_c/users/root"
        fi
    fi
    ln -s steamuser "$target/drive_c/users/root"
}

wsq_select_executable() {
    local prefix="$1" game_dir="${2:-drive_c}" mode="${3:-all}"
    local -a items=() paths=()
    local score rel idx=1 choice selected
    while IFS=$'\t' read -r score rel; do
        [ -n "$rel" ] || continue
        items+=("$idx" "[$score] $rel")
        paths+=("$rel")
        idx=$((idx+1))
    done < <(python3 "$WSQ_HELPER" exes "$prefix" --game-dir "$game_dir")

    if [ "$mode" = all ] && command -v yad >/dev/null 2>&1; then
        items+=(browse "$(i18n wsq_executable_browse)")
    fi
    if [ "${#items[@]}" -eq 0 ]; then
        msgbox "$(i18n wsq_create_title)" "$(i18n wsq_no_executable "$game_dir")"
        return 1
    fi

    while true; do
        choice="$(WT_MENU_LIST=1 menu_select "$(i18n wsq_executable_title)" "$(i18n wsq_executable_prompt)" "${items[@]}" back "$(i18n back)")" || return 1
        case "$choice" in
            browse) selected="$(wsq_browse_executable "$prefix" "$game_dir")" || continue ;;
            ''|*[!0-9]*) return 1 ;;
            *) [ "$choice" -ge 1 ] && [ "$choice" -lt "$idx" ] || return 1
               selected="${paths[$((10#$choice-1))]}" ;;
        esac
        printf '%s\n' "$selected"
        return 0
    done
}

wsq_browse_executable() {
    local prefix="$1" directory="$2" selected relative
    local title
    title="$(i18n wsq_executable_browse)"
    [ -d "$prefix/$directory" ] || directory=drive_c
    [ -d "$prefix/$directory" ] || directory=.
    selected="$(DISPLAY="${DISPLAY:-:0}" LANGUAGE="$WT_LANGUAGE" yad --file \
        --title="$title" --filename="$prefix/$directory/" \
        --file-filter='EXE / BAT / CMD | *.[eE][xX][eE] *.[bB][aA][tT] *.[cC][mM][dD]' \
        --width=1000 --height=700)" || return 1
    relative="$(python3 "$WSQ_UPDATE_HELPER" validate-executable "$prefix" "$selected" 2>> "${WT_SESSION_LOG:-/dev/null}")" || {
        msgbox "$title" "$(i18n wsq_executable_invalid "$selected")"
        return 1
    }
    printf '%s\n' "$relative"
}

wsq_write_autorun() {
    local prefix="$1" exe_rel="$2" savedir="${3:-}" savefiles="${4:-}"
    local exe_dir exe_name tmp
    exe_dir="$(dirname "$exe_rel")"
    exe_name="$(basename "$exe_rel")"
    [ "$exe_dir" = "." ] && exe_dir=""

    tmp="$(mktemp "$prefix/.uwt-autorun.XXXXXXXX")" || return 1
    {
        [ -n "$savedir" ] && printf 'SAVEDIR=%s/\n' "${savedir%/}"
        [ -n "$savefiles" ] && printf 'SAVEFILES=%s\n' "$savefiles"
        printf 'DIR=%s\n' "$exe_dir"
        printf 'CMD="%s"\n' "$exe_name"
    } > "$tmp"
    # Preserve ENV settings when final save configuration rewrites autorun.
    if [ -f "$prefix/autorun.cmd" ]; then
        python3 "$WT_ROOT/helpers/autorun_env.py" copy "$prefix/autorun.cmd" "$tmp" || { rm -f -- "$tmp"; return 1; }
    fi
    mv -fT -- "$tmp" "$prefix/autorun.cmd"
}

wsq_runner_root() {
    local selected="$1"
    if [ "$selected" = __SYSTEM__ ]; then
        selected="$(python3 "$WT_ROOT/helpers/winetricks_games.py" runner "$prefix" --conf "$WSQ_CONF")" || return 1
    fi
    case "$selected" in
        __SYSTEM__|lutris) selected=wine-tkg ;;
        proton) selected=wine-proton ;;
    esac
    case "$selected" in
        wine-tkg|wine-proton) printf '%s/%s' "${BATOCERA_SYSTEM_WINE:-/usr/wine}" "$selected" ;;
        *) printf '%s/%s' "${BATOCERA_CUSTOM_WINE:-/userdata/system/wine/custom}" "$selected" ;;
    esac
}

wsq_runner_usable() {
    local root="$1"
    [ -x "$root/bin/wine" ] || [ -x "$root/lib/wine/i386-unix/wine" ]
}

wsq_runner_candidates() {
    local path name
    printf 'system\t__SYSTEM__\n'
    for name in wine-tkg wine-proton; do
        path="${BATOCERA_SYSTEM_WINE:-/usr/wine}/$name"
        if [ -d "$path" ] && wsq_runner_usable "$path"; then
            printf 'builtin\t%s\n' "$name"
        fi
    done
    if [ -d "${BATOCERA_CUSTOM_WINE:-/userdata/system/wine/custom}" ]; then
        while IFS= read -r path; do
            [ -d "$path" ] || continue
            name="$(basename "$path")"
            case "$name" in wine-tkg|wine-proton) continue ;; esac
            case "$name" in
                *-UMU|*-umu) printf 'umu\t%s\n' "$name" ;;
            esac
        done < <(find "${BATOCERA_CUSTOM_WINE:-/userdata/system/wine/custom}" -mindepth 1 -maxdepth 1 -type d -print 2>/dev/null | sort -f)
    fi
    if [ -d "${BATOCERA_CUSTOM_WINE:-/userdata/system/wine/custom}" ]; then
        while IFS= read -r path; do
            [ -d "$path" ] || continue
            name="$(basename "$path")"
            case "$name" in
                wine-tkg|wine-proton|*-UMU|*-umu) continue ;;
            esac
            printf 'custom\t%s\n' "$name"
        done < <(find "${BATOCERA_CUSTOM_WINE:-/userdata/system/wine/custom}" -mindepth 1 -maxdepth 1 -type d -print 2>/dev/null | sort -f)
    fi
}

wsq_select_runner() {
    local -a items=()
    local rows="" kind name idx=1 choice label
    while IFS=$'\t' read -r kind name; do
        [ -n "$name" ] || continue
        if [ "$name" = "__SYSTEM__" ]; then
            label="$(i18n wsq_runner_system)"
        elif [ "$kind" = builtin ]; then
            label="$name  [Batocera]"
        elif [ "$kind" = "umu" ]; then
            label="$name  [UMU]"
        else
            label="$name"
        fi
        items+=("$idx" "$label")
        rows+="$name"$'\n'
        idx=$((idx+1))
    done < <(wsq_runner_candidates)

    choice="$(WT_MENU_LIST=1 menu_select "$(i18n wsq_runner_title)" "$(i18n wsq_runner_prompt)" "${items[@]}")" || return 1
    sed -n "${choice}p" <<< "$rows"
}

wsq_set_runner_config() {
    local rom_name="$1" runner="$2"
    python3 - "$WSQ_CONF" "$rom_name" "$runner" <<'PY'
import os
import sys

conf, rom_name, runner = sys.argv[1:4]
os.makedirs(os.path.dirname(conf), exist_ok=True)
if not os.path.exists(conf):
    open(conf, "a", encoding="utf-8").close()

safe_name=rom_name.replace("=", "").replace("#", "")
canonical_prefix = f'windows["{safe_name}"].wine-runner='

with open(conf, "r", encoding="utf-8", errors="surrogateescape") as f:
    lines=f.readlines()

def keep_line(line):
    stripped=line.lstrip()
    return not stripped.startswith(canonical_prefix)

lines=[line for line in lines if keep_line(line)]

if runner != "__SYSTEM__":
    if lines and not lines[-1].endswith("\n"):
        lines[-1]+="\n"
    if lines and lines[-1].strip():
        lines.append("\n")
    lines.append(canonical_prefix + runner + "\n")

tmp=conf+".uwt-wsq"
with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as f:
    f.writelines(lines)
os.replace(tmp, conf)
PY
}

wsq_finalize_runner_config() {
    local final_rom="${1##*/}" runner="$2"
    wsq_set_runner_config "$final_rom" "$runner" || return 1
    if [ -n "${3:-}" ]; then
        python3 "$WT_ROOT/helpers/wsquashfs_options.py" copy "$WSQ_CONF" "$(basename "$3")" "$final_rom"
    fi
}

wsq_save_state() {
    local prefix="$1" game_name="$2" snapshot="$3" exe_rel="$4" runner="$5"
    mkdir -p "$WSQ_STATE_DIR"
    python3 - "$WSQ_STATE_FILE" "$prefix" "$game_name" "$snapshot" "$exe_rel" "$runner" "$WT_ROOT/helpers" <<'PY'
import json, os, sys
sys.path.insert(0, sys.argv[7])
from rom_links import binding, check
path, prefix, game, snapshot, exe, runner = sys.argv[1:7]
data = {}
try:
    with open(path, encoding="utf-8") as f:
        old = json.load(f)
    if old.get("prefix") == prefix and (old.get("mode") == "update" or old.get("snapshot") == snapshot):
        data = old
except (OSError, ValueError):
    pass
if data.get("rom_binding"):
    check(json.loads(data["rom_binding"]), prefix)
elif os.path.realpath(prefix) != os.path.abspath(prefix):
    data["rom_binding"] = json.dumps(binding(prefix))
data.update({
        "mode": data.get("mode", "create"),
        "phase": data.get("phase", "testing"),
        "prefix": prefix,
        "game_name": game,
        "snapshot": snapshot,
        "exe_rel": exe,
        "runner": runner,
    })
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
PY
}

wsq_state_value() {
    local key="$1"
    python3 - "$WSQ_STATE_FILE" "$key" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    data=json.load(f)
print(data.get(sys.argv[2], ""))
PY
}

wsq_refresh_emulationstation_games() {
    local url="http://127.0.0.1:1234/reloadgames"

    if command -v curl >/dev/null 2>&1; then
        curl -fsS --max-time 5 "$url" >/dev/null 2>&1 && return 0
    elif command -v wget >/dev/null 2>&1; then
        wget -q -T 5 -O /dev/null "$url" >/dev/null 2>&1 && return 0
    fi

    wt_log "WSquashFS: unable to request EmulationStation gamelist reload via $url"
    return 1
}

wsq_restart_emulationstation_deferred() {
    mkdir -p "$WSQ_STATE_DIR"
    : > "$WSQ_STATE_DIR/restart-es.request"
    return 0
}

wsq_request_game_launch() {
    local rom="$1" preserve_links="${2:-}" bundle request
    if [ "$preserve_links" != True ]; then
        python3 "$WSQ_UPDATE_HELPER" profiles "$rom" >> "${WT_SESSION_LOG:-/dev/null}" 2>&1 || return 1
    fi
    bundle="$(wsq_dxvk_test_override)" || return 1
    mkdir -p "$WSQ_STATE_DIR" || return 1
    request="$(mktemp "$WSQ_STATE_DIR/.wsq-launch.XXXXXX")" || return 1
    rm -f -- "$WSQ_STATE_DIR/wsq-launch-result"
    if ! { printf '%s\n' "$rom" && { [ -z "$bundle" ] || printf '%s\n' "$bundle"; }; } > "$request" ||
       ! mv -f -- "$request" "$WSQ_STATE_DIR/launch-game.request"; then
        rm -f -- "$request"
        return 1
    fi
}

wsq_create_new() {
    wsq_pending_guard || return
    local source template raw_name game_name target exe_rel runner snapshot rom_name prepare_log pin real
    command -v unsquashfs >/dev/null 2>&1 || {
        msgbox "$(i18n wsq_create_title)" "$(i18n squash_tools_missing)"
        return
    }

    local WT_MENU_CANCEL_LABEL="$(i18n back)"
    while true; do
        source="$(wsq_select_source_game)" || return
        [ -d "$source" ] || {
            msgbox "$(i18n wsq_create_title)" "$(i18n wsq_source_invalid "$source")"
            return
        }

        # Compare identities without losing the Batocera path of a linked root.
        if [ "$source" -ef "$WSQ_WINDOWS_DIR" ]; then
            msgbox "$(i18n wsq_create_title)" "$(i18n wsq_source_root_forbidden "$source")"
            return
        fi

        pin="$(rom_link pin "$source")" || return 1
        if [[ "${source,,}" == *.wine ]]; then
            target="$source"
            if [ -L "$source" ]; then
                real="$(rom_link wine "$source" "$pin")" || {
                    msgbox "$(i18n wsq_create_title)" "$(i18n wsq_wine_invalid "$source")"
                    return 1
                }
                yesno_default_no "$(i18n wsq_create_title)" "$(i18n rom_link_edit "$source" "$real")" || continue
                rom_link check "$source" "$pin" >/dev/null || return 1
            fi
            raw_name="$(basename "$source")"
            raw_name="${raw_name%.*}"
            game_name="$(wsq_clean_name "$raw_name")"
            [ -n "$game_name" ] || game_name="$raw_name"

            [ -d "$target/drive_c" ] || {
                msgbox "$(i18n wsq_create_title)" "$(i18n wsq_wine_invalid "$target")"
                return
            }
        else
            if ! python3 "$WT_ROOT/helpers/windows_games.py" "$source" source; then
                msgbox "$(i18n wsq_create_title)" "$(i18n wsq_source_contains_games "$source")"
                return
            fi

            local prepared=0 source_prompt=wsq_move_confirm
            if rom_link linked "$source" --root "$WSQ_WINDOWS_DIR"; then
                source_prompt=rom_link_copy
            else
                [ "$?" = 1 ] || return 1
            fi
            while true; do
                wsq_select_template || break
                template="$WSQ_SELECTED_TEMPLATE"
                raw_name="$(basename "$source")"
                [[ "${raw_name,,}" != *.pc ]] || raw_name="${raw_name%.*}"
                game_name="$(wsq_clean_name "$raw_name")"
                [ -n "$game_name" ] || game_name="$raw_name"
                target="$(dirname "$source")/$game_name.wine"

                [ ! -e "$target" ] && [ ! -L "$target" ] || {
                    msgbox "$(i18n wsq_create_title)" "$(i18n wsq_target_exists "$target")"
                    return
                }

                yesno_default_no "$(i18n wsq_create_title)" \
                    "$(i18n "$source_prompt" "$source" "$template" "$target")" || continue

                rom_link check "$source" "$pin" >/dev/null || return 1
                prepare_log="${WT_SESSION_LOG:-$WSQ_STATE_DIR/wsquashfs-prepare.log}"
                mkdir -p "$(dirname "$prepare_log")" || return
                printf '\n[%s] Prefix preparation started\n' "$(date '+%Y-%m-%d %H:%M:%S')" >> "$prepare_log" || return
                if ! wsq_prepare_prefix "$source" "$template" "$game_name" "$target" >> "$prepare_log" 2>&1; then
                    msgbox "$(i18n wsq_create_title)" "$(i18n wsq_prepare_failed "$target" "$prepare_log" "$(wsq_update_log_detail "$prepare_log")")"
                    return
                fi
                pin="$(rom_link pin "$target")" || return 1
                prepared=1
                break
            done
            [ "$prepared" -eq 1 ] || continue
        fi

        while true; do
            exe_rel="$(wsq_select_executable "$target")" || break
            runner="$(wsq_select_runner)" || continue
            break 2
        done
    done
    rom_link check "$target" "$pin" >/dev/null || return 1
    wsq_write_autorun "$target" "$exe_rel" || return 1

    rom_name="$(basename "$target")"
    wsq_set_runner_config "$rom_name" "$runner" || {
        msgbox "$(i18n wsq_create_title)" "$(i18n wsq_runner_config_failed)"
        return
    }

    mkdir -p "$WSQ_STATE_DIR"
    snapshot="$WSQ_STATE_DIR/wsquashfs-before-$$.json"
    if ! python3 "$WSQ_HELPER" snapshot "$target" "$snapshot"; then
        msgbox "$(i18n wsq_create_title)" "$(i18n wsq_snapshot_failed)"
        return
    fi

    wsq_save_state "$target" "$game_name" "$snapshot" "$exe_rel" "$runner" || return

    msgbox "$(i18n wsq_create_title)" \
        "$(i18n wsq_test_ready "$target" "$rom_name")"

    wsq_request_game_launch "$target" || true
    wsq_restart_emulationstation_deferred || true
    exit 0
}

wsq_recover_invalid_pending() {
    local choice
    choice="$(menu_select "$(i18n wsq_resume_title)" "$(i18n wsq_pending_invalid)" \
        cancel "$(i18n cancel)" back "$(i18n back)")" || return 1
    [ "$choice" = cancel ] || return 1
    # Discard only toolbox state, never the archive, saves or working files.
    rm -f -- "$WSQ_STATE_FILE" "$WSQ_STATE_DIR/wsq-launch-result" \
        "$WSQ_STATE_DIR/launch-game.request" "$WSQ_STATE_DIR/resume-wsq.request" \
        "$WSQ_STATE_DIR/restart-es.request"
}

wsq_restore_linked_save_rules() {
    [ "$(wsq_state_value mode)" = update ] || return 0
    local metadata log
    metadata="$(wsq_state_value metadata)"; log="$(wsq_state_value update_log)"
    [ -s "$metadata" ] || return 0
    [ "$(python3 "$WSQ_UPDATE_HELPER" value "$metadata" preserve_save_links)" = True ] || return 0
    python3 "$WSQ_UPDATE_HELPER" restore-save-rules "$metadata" >> "$log" 2>&1 || {
        msgbox "$(i18n wsq_update_title)" "$(i18n wsq_update_failed "$prefix" "$log" "$(wsq_update_log_detail "$log")")"
        return 1
    }
}

wsq_abandon_pending() {
    local prefix="$1"
    wsq_restore_linked_save_rules || return 1
    rm -f -- "$WSQ_STATE_FILE" "$WSQ_STATE_DIR/wsq-launch-result" \
        "$WSQ_STATE_DIR/launch-game.request" "$WSQ_STATE_DIR/resume-wsq.request" \
        "$WSQ_STATE_DIR/restart-es.request"
    msgbox "$(i18n wsq_resume_title)" "$(i18n wsq_pending_abandoned "$prefix")"
}

wsq_cancel_pending() {
    wsq_restore_linked_save_rules || return 1
    rm -f -- "$snapshot" "$WSQ_STATE_FILE" "$WSQ_STATE_DIR/wsq-launch-result"
    msgbox "$(i18n wsq_resume_title)" "$(i18n wsq_prefix_kept "$prefix")"
}

wsq_retry_pending() {
    local metadata="" log="" prepared="" preserve_links=""
    if [ "$(wsq_state_value mode)" = update ]; then
        metadata="$(wsq_state_value metadata)"; log="$(wsq_state_value update_log)"
        preserve_links="$(python3 "$WSQ_UPDATE_HELPER" value "$metadata" preserve_save_links 2>> "$log")" || return 1
    fi
    if [ -n "$metadata" ] &&
       { [ "$preserve_links" = True ] || [ "$(wsq_state_value save_review_ready)" = 1 ] ||
         [ "$(wsq_state_value phase)" = ready ]; }; then
        prepared="${prefix##*/}"
        prepared="$WSQ_SAVE_ROOT/${prepared%.*}.validated"
        python3 "$WSQ_UPDATE_HELPER" retest "$metadata" --prepared-save "$prepared" >> "$log" 2>&1 || {
            msgbox "$(i18n wsq_update_title)" "$(i18n wsq_update_failed "$prefix" "$log" "$(wsq_update_log_detail "$log")")"
            return 1
        }
        wsq_update_state phase testing save_review_ready 0 save_ready_kind "" || return 1
    fi
    if ! wsq_request_game_launch "$prefix" "$preserve_links" || ! wsq_restart_emulationstation_deferred; then
        wsq_restore_linked_save_rules
        return 1
    fi
    exit 0
}

wsq_display_path() {
    # Presentation only: the real path is never modified.
    python3 - "$1" <<'PY'
import sys, textwrap
print(textwrap.fill(sys.argv[1], width=72, break_long_words=True,
                    break_on_hyphens=False, replace_whitespace=False))
PY
}

wsq_path_label() {
    # dialog menu rows cannot wrap; keep a readable suffix, then show the full
    # wrapped path in the candidate review and save confirmation prompts.
    python3 - "$1" <<'PY'
import sys
path = sys.argv[1]
print(path if len(path) <= 58 else "…/" + path[-55:])
PY
}

wsq_inspect_folder() {
    local folder="$1" listing rc
    listing="$(mktemp /tmp/uwt-save-inspect.XXXXXX)" || return 1
    printf '%b\n\n' "$(i18n wsq_inspect_header)" > "$listing"
    printf '%s\n\n' "$prefix/$folder" >> "$listing"
    if ! python3 "$WSQ_HELPER" inspect "$prefix" "$folder" --save-root "$WSQ_SAVE_ROOT" >> "$listing" 2>&1; then
        rm -f -- "$listing"
        msgbox "$(i18n wsq_inspect_title)" "$(i18n wsq_browser_invalid)"
        return 1
    fi
    if have_dialog; then
        wt_clear_tty
        dialog --clear --no-shadow --exit-label "$(i18n back)"             --title "$(i18n wsq_inspect_title)" --textbox "$listing" 24 100
        rc=$?
        wt_clear_tty
    else
        cat "$listing"
        read -r -p "$(i18n press_enter)" _
        rc=$?
    fi
    rm -f -- "$listing"
    return "$rc"
}

wsq_inspect_save_destination() {
    local dest="$1" base real prefix
    base="$(readlink -f -- "$WSQ_SAVE_ROOT")" || return 1
    real="$(readlink -f -- "$dest")" || return 1
    # Only inspect a dedicated save location, never the shared root or an escape.
    [ -d "$dest" ] && [[ "$real" = "$base/"* ]] || {
        msgbox "$(i18n wsq_inspect_title)" "$(i18n wsq_browser_invalid)"
        return 1
    }
    prefix="$real"
    wsq_inspect_folder .
}

wsq_review_save_candidate() {
    local candidate="$1" choice
    while true; do
        choice="$(menu_select "$(i18n wsq_save_title)" \
            "$(i18n wsq_candidate_prompt "$(wsq_display_path "$prefix/$candidate")")" \
            "select" "$(i18n wsq_browser_select)" \
            "inspect" "$(i18n wsq_inspect_title)" \
            "browse" "$(i18n wsq_browser_title)" \
            "terminal" "$(i18n wsq_browser_terminal)" \
            "back" "$(i18n back)")" || return 1
        case "$choice" in
            select)
                WSQ_SELECTED_SAVE="$candidate"
                WSQ_SAVE_KIND="directory"
                return 0 ;;
            inspect) wsq_inspect_folder "$candidate" || true ;;
            browse) wsq_browse_save && return 0 ;;
            terminal) wsq_browse_save terminal && return 0 ;;
            back) return 1 ;;
        esac
    done
}

wsq_browse_save() {
    if [ "${1:-}" = terminal ] || ! command -v yad >/dev/null 2>&1; then
        wsq_browse_save_terminal
        return $?
    fi
    local selected validated rc screen_width="" screen_height="" resolution
    local browser_width=1000 browser_height=700
    # Prefer the active Wayland output; fall back to X11 screen geometry.
    if command -v wlr-randr >/dev/null 2>&1; then
        resolution="$(wlr-randr 2>/dev/null | awk '/current/ && match($0, /[0-9]+x[0-9]+/) { print substr($0, RSTART, RLENGTH); exit }')"
    fi
    if [ -z "${resolution:-}" ] && command -v xdpyinfo >/dev/null 2>&1; then
        resolution="$(xdpyinfo 2>/dev/null | awk '/dimensions:/ {print $2; exit}')"
    fi
    if [[ "${resolution:-}" =~ ^([0-9]+)x([0-9]+)$ ]]; then
        screen_width="${BASH_REMATCH[1]}"
        screen_height="${BASH_REMATCH[2]}"
        ((screen_width > 100)) && ((browser_width > screen_width - 80)) && browser_width=$((screen_width - 80))
        ((screen_height > 100)) && ((browser_height > screen_height - 80)) && browser_height=$((screen_height - 80))
    fi
    while true; do
        selected="$(DISPLAY="${DISPLAY:-:0}" LANGUAGE="$WT_LANGUAGE" yad \
            --file --directory --filename="$prefix/" \
            --title="$(i18n wsq_browser_title)" --width="$browser_width" --height="$browser_height")"
        rc=$?
        case "$rc" in
            0) ;;
            1|252) return 1 ;;
            *)
                wt_log "WSquashFS: YAD folder selection failed (rc=$rc); using terminal browser"
                msgbox "$(i18n wsq_browser_title)" "$(i18n wsq_browser_graphical_failed)"
                wsq_browse_save_terminal
                return $? ;;
        esac
        validated="$(python3 "$WSQ_HELPER" validate-save "$prefix" "$selected" "$exe_rel" --save-root "$WSQ_SAVE_ROOT" 2>/dev/null)" || {
            msgbox "$(i18n wsq_browser_title)" "$(i18n wsq_browser_invalid)"
            continue
        }
        WSQ_SELECTED_SAVE="$validated"
        WSQ_SAVE_KIND=directory
        return 0
    done
}

wsq_browse_save_terminal() {
    local current="." path choice validated
    local -a dirs=() items=()
    while true; do
        dirs=()
        items=("select" "$(i18n wsq_browser_select)"
               "inspect" "$(i18n wsq_inspect_title)")
        [ "$current" = "." ] || items+=("up" "$(i18n wsq_browser_up)")
        while IFS= read -r path; do
            dirs+=("$path")
            items+=("${#dirs[@]}" "$(basename "$path")/")
        done < <(python3 "$WSQ_HELPER" directories "$prefix" "$current" --save-root "$WSQ_SAVE_ROOT" 2>/dev/null)
        choice="$(WT_MENU_LIST=1 menu_select "$(i18n wsq_browser_title)" \
            "$(i18n wsq_browser_prompt "$(wsq_display_path "$current")")" "${items[@]}")" || return 1
        case "$choice" in
            inspect) wsq_inspect_folder "$current" || true ;;
            select)
                validated="$(python3 "$WSQ_HELPER" validate-save "$prefix" "$current" "$exe_rel" --save-root "$WSQ_SAVE_ROOT" 2>/dev/null)" || {
                    msgbox "$(i18n wsq_browser_title)" "$(i18n wsq_browser_invalid)"
                    continue
                }
                WSQ_SELECTED_SAVE="$validated"
                WSQ_SAVE_KIND="directory"
                return 0 ;;
            up)
                current="$(dirname "$current")" ;;
            *)
                case "$choice" in ''|*[!0-9]*) continue ;; esac
                [ "$choice" -ge 1 ] && [ "$choice" -le "${#dirs[@]}" ] || continue
                current="${dirs[$((choice-1))]}" ;;
        esac
    done
}

wsq_registry_save() {
    local key score choice preview
    local -a items=() keys=()
    while IFS=$'\t' read -r score key; do
        [ -n "$key" ] || continue
        keys+=("$key")
        items+=("${#keys[@]}" "[$score] $key")
    done < <(python3 "$WSQ_HELPER" registry "$prefix" "$snapshot" 2>/dev/null)
    if [ "${#keys[@]}" -eq 0 ]; then
        msgbox "$(i18n wsq_registry_title)" "$(i18n wsq_registry_none)"
        return 1
    fi
    choice="$(menu_select "$(i18n wsq_registry_title)" \
        "$(i18n wsq_registry_prompt)" "${items[@]}")" || return 1
    case "$choice" in ''|*[!0-9]*) return 1 ;; esac
    [ "$choice" -ge 1 ] && [ "$choice" -le "${#keys[@]}" ] || return 1
    preview="$(python3 "$WSQ_HELPER" registry-view "$prefix" "${keys[$((choice-1))]}" 2>/dev/null)" || return 1
    msgbox "$(i18n wsq_registry_title)" "$preview" || return 1
    yesno_default_no "$(i18n wsq_registry_title)" \
        "$(i18n wsq_registry_confirm "${keys[$((choice-1))]}")" || return 1
    WSQ_SAVE_KIND="registry"
    WSQ_SELECTED_SAVE="."
}

wsq_select_savefiles() {
    local rel size changed folder choice selected n name mode existing found
    local -a folders=() items=() names=() chosen=()
    choice="$(menu_select "$(i18n wsq_files_title)" "$(i18n wsq_files_intro)" \
        changed "$(i18n wsq_files_changed)" all "$(i18n wsq_files_all)")" || return 1
    case "$choice" in changed|all) mode="$choice" ;; *) return 1 ;; esac
    while IFS=$'\t' read -r rel size changed; do
        [ -n "$rel" ] || continue
        [ "$mode" = all ] || [ "$changed" = 1 ] || continue
        folder="$(dirname "$rel")"
        found=0
        for existing in "${folders[@]}"; do
            [ "$existing" != "$folder" ] || found=1
        done
        [ "$found" -eq 0 ] || continue
        folders+=("$folder")
        items+=("${#folders[@]}" "$(wsq_display_path "$folder")")
    done < <(python3 "$WT_ROOT/helpers/wsquashfs_savefiles.py" list "$prefix" "$snapshot")
    if [ "${#folders[@]}" -eq 0 ]; then
        msgbox "$(i18n wsq_files_title)" "$(i18n wsq_files_none)"
        return 1
    fi
    choice="$(WT_MENU_LIST=1 menu_select "$(i18n wsq_files_title)" "$(i18n wsq_files_folder)" "${items[@]}")" || return 1
    case "$choice" in ''|*[!0-9]*) return 1 ;; esac
    [ "$choice" -ge 1 ] && [ "$choice" -le "${#folders[@]}" ] || return 1
    folder="${folders[$((choice-1))]}"
    items=()
    while IFS=$'\t' read -r rel size changed; do
        [ "$(dirname "$rel")" = "$folder" ] || continue
        [ "$mode" = all ] || [ "$changed" = 1 ] || continue
        name="$(basename "$rel")"
        names+=("$name")
        items+=("${#names[@]}" "$name ($size B)" off)
    done < <(python3 "$WT_ROOT/helpers/wsquashfs_savefiles.py" list "$prefix" "$snapshot")
    [ "${#names[@]}" -gt 0 ] || return 1
    selected="$(checklist_select "$(i18n wsq_files_title)" "$(i18n wsq_files_select)" "${items[@]}")" || return 1
    while IFS= read -r n; do
        case "$n" in ''|*[!0-9]*) continue ;; esac
        [ "$n" -ge 1 ] && [ "$n" -le "${#names[@]}" ] || return 1
        chosen+=("${names[$((n-1))]}")
    done <<< "$selected"
    [ "${#chosen[@]}" -gt 0 ] || return 1
    WSQ_SELECTED_SAVE="$folder"
    WSQ_SELECTED_SAVEFILES="$(IFS=';'; printf '%s' "${chosen[*]}")"
    WSQ_SAVE_KIND=files
}

wsq_copy_savefiles() {
    local staging rc
    local -a names=()
    IFS=';' read -r -a names <<< "$WSQ_SELECTED_SAVEFILES"
    staging="$(mktemp -d "$WSQ_STATE_DIR/savefiles.XXXXXX")" || return 1
    python3 "$WT_ROOT/helpers/wsquashfs_savefiles.py" stage "$prefix" "$snapshot" \
        --folder "$save_rel" --save-root "$WSQ_SAVE_ROOT" --staged "$staging" "${names[@]}" >> "${WT_SESSION_LOG:-/dev/null}" 2>&1
    rc=$?
    if [ "$rc" -eq 0 ]; then
        WSQ_LAST_SAVE_BACKUP=""
        wsq_save_destination_prepare "$WSQ_SAVE_ROOT/$game_name"
        rc=$?
        if [ "$rc" -eq 11 ]; then
            local name
            for name in "${names[@]}"; do
                [ -f "$WSQ_SAVE_ROOT/$game_name/$name" ] || { rm -rf -- "$staging"; return 9; }
            done
            python3 "$WT_ROOT/helpers/wsquashfs_savefiles.py" remove "$prefix" "$snapshot" \
                --folder "$save_rel" --save-root "$WSQ_SAVE_ROOT" "${names[@]}" >> "${WT_SESSION_LOG:-/dev/null}" 2>&1
            rc=$?
            rm -rf -- "$staging"
            return "$rc"
        elif [ "$rc" -eq 0 ]; then
            cp -a -- "$staging/." "$WSQ_SAVE_ROOT/$game_name/"
            rc=$?
            if [ "$rc" -eq 0 ]; then
                python3 "$WT_ROOT/helpers/wsquashfs_savefiles.py" remove "$prefix" "$snapshot" \
                    --folder "$save_rel" --save-root "$WSQ_SAVE_ROOT" "${names[@]}" >> "${WT_SESSION_LOG:-/dev/null}" 2>&1
                rc=$?
            fi
        fi
    fi
    rm -rf -- "$staging"
    return "$rc"
}

wsq_select_save_candidate() {
    local prefix="$1" snapshot="$2"
    local WT_MENU_CANCEL_LABEL="$(i18n back)"
    WSQ_SELECTED_SAVE=""; WSQ_SELECTED_SAVEFILES=""; WSQ_SAVE_KIND=directory
    local -a primary=() secondary=() paths=() items=()
    local score count rel reason idx=0 choice validated cutoff="" view=primary prompt
    while IFS=$'\t' read -r score count rel reason; do
        [ -n "$rel" ] || continue
        [[ "$score" =~ ^[0-9]+$ ]] || continue
        validated="$(python3 "$WSQ_HELPER" validate-save "$prefix" "$rel" "$exe_rel" --save-root "$WSQ_SAVE_ROOT" 2>/dev/null)" || continue
        paths+=("$validated"); idx=$((idx+1))
        if [ "$idx" -le 6 ] || [ "$score" -ge "$cutoff" ]; then
            primary+=("$idx" "[$score] $(wsq_path_label "$validated")  ($count)")
            cutoff="$score"
        else
            secondary+=("$idx" "[$score] $(wsq_path_label "$validated")  ($count)")
        fi
    done < <(python3 "$WSQ_HELPER" diff "$prefix" "$snapshot")
    while true; do
        if [ "$view" = more ]; then
            items=("${secondary[@]}" back "$(i18n back)")
            prompt="$(i18n wsq_more_save_prompt)"
        else
            items=("${primary[@]}")
            [ "${#secondary[@]}" -eq 0 ] || items+=(more "$(i18n wsq_more_save_locations)")
            items+=(files "$(i18n wsq_files_title)" browse "$(i18n wsq_browser_title)"
                    terminal "$(i18n wsq_browser_terminal)" retry "$(i18n wsq_no_save_retry)"
                    registry "$(i18n wsq_registry_title)" back "$(i18n back)"
                    cancel "$(i18n wsq_launch_cancel)")
            if [ "${#paths[@]}" -gt 0 ]; then prompt="$(i18n wsq_detected_choices)"
            else prompt="$(i18n wsq_no_save_choices)"; fi
        fi
        choice="$(menu_select "$(i18n wsq_save_title)" "$prompt" "${items[@]}")" || choice=back
        case "$choice" in
            more) view=more ;;
            back|'') if [ "$view" = more ]; then view=primary; else return 12; fi ;;
            browse) wsq_browse_save && return 0 ;;
            terminal) wsq_browse_save terminal && return 0 ;;
            retry) wsq_retry_pending; return 1 ;;
            files) wsq_select_savefiles && return 0 ;;
            registry) wsq_registry_save && return 0 ;;
            cancel) wsq_cancel_pending; return 1 ;;
            *)
                [[ "$choice" =~ ^[0-9]+$ ]] || continue
                [ "$choice" -ge 1 ] && [ "$choice" -le "${#paths[@]}" ] || continue
                wsq_review_save_candidate "${paths[$((choice-1))]}" && return 0 ;;
        esac
    done
}

wsq_copy_registry_save() {
    local dest="$WSQ_SAVE_ROOT/$game_name"
    # Read before touching the destination: user.reg may already point there.
    local tmp
    tmp="$(mktemp "$WSQ_STATE_DIR/user-reg.XXXXXX")" || return 1
    if ! cp -L -- "$prefix/user.reg" "$tmp"; then
        rm -f -- "$tmp"
        return 1
    fi
    wsq_save_destination_prepare "$dest"
    local rc=$?
    if [ "$rc" -eq 11 ]; then
        [ -f "$dest/user.reg" ] || { rm -f -- "$tmp"; return 9; }
    elif [ "$rc" -ne 0 ]; then
        rm -f -- "$tmp"
        return "$rc"
    elif ! cp -- "$tmp" "$dest/user.reg"; then
        rm -f -- "$tmp"
        return 1
    fi
    # The archive needs a working registry, never a symlink to this machine.
    if [ -L "$prefix/user.reg" ]; then
        cp -- "$tmp" "$prefix/.uwt-user.reg-$$" &&
            mv -f -- "$prefix/.uwt-user.reg-$$" "$prefix/user.reg" || {
                rm -f -- "$tmp" "$prefix/.uwt-user.reg-$$"
                return 1
            }
    fi
    rm -f -- "$tmp"
    return 0
}

wsq_save_destination_prepare() {
    local dest="$1"
    local choice backup stamp
    local -a keep=()
    [ "${WSQ_ALLOW_KEEP_EXISTING:-0}" != 1 ] || keep=(keep "$(i18n wsq_save_conflict_keep)")

    if [ ! -e "$dest" ]; then
        mkdir -p "$dest"
        return $?
    fi

    [ -d "$dest" ] && [ ! -L "$dest" ] || return 4

    while true; do
        choice="$(menu_select "$(i18n wsq_save_conflict_title)" \
            "$(i18n wsq_save_conflict_body "$dest")" \
            "1" "$(i18n wsq_save_conflict_backup)" \
            "2" "$(i18n wsq_save_conflict_replace)" \
            "${keep[@]}" inspect "$(i18n wsq_inspect_existing_save)" "0" "$(i18n back)")" || return 10

        case "$choice" in
            inspect) wsq_inspect_save_destination "$dest" || true; continue ;;
            keep) [ "${WSQ_ALLOW_KEEP_EXISTING:-0}" = 1 ] && return 11; return 10 ;;
            1)
                stamp="$(date '+%Y%m%d-%H%M%S')"
                backup="${dest}.backup-${stamp}"
                while [ -e "$backup" ]; do
                    sleep 1
                    stamp="$(date '+%Y%m%d-%H%M%S')"
                    backup="${dest}.backup-${stamp}"
                done
                if ! mv -- "$dest" "$backup"; then
                    return 5
                fi
                mkdir -p "$dest" || {
                    mv -- "$backup" "$dest" 2>/dev/null || true
                    return 6
                }
                WSQ_LAST_SAVE_BACKUP="$backup"
                return 0
                ;;
            2)
                yesno_default_no "$(i18n wsq_save_conflict_title)" \
                    "$(i18n wsq_save_replace_confirm "$dest")" || return 10
                rm -rf -- "$dest" || return 7
                mkdir -p "$dest" || return 8
                WSQ_LAST_SAVE_BACKUP=""
                return 0
                ;;
            0|"")
                return 10
                ;;
        esac

        return 10
    done
}

wsq_move_save_data() {
    local prefix="$1" save_rel="$2" game_name="$3"
    local save_abs dest item
    save_abs="$prefix/$save_rel"
    dest="$WSQ_SAVE_ROOT/$game_name"
    WSQ_LAST_SAVE_BACKUP=""

    [ -d "$save_abs" ] || return 2

    local source_real dest_real prefix_real
    source_real="$(readlink -f -- "$save_abs")" || return 2
    dest_real="$(readlink -m -- "$dest")" || return 2
    prefix_real="$(readlink -f -- "$prefix")" || return 2
    if [ "$source_real" = "$dest_real" ]; then
        wt_log "WSquashFS: save data already at destination: $dest"
        return 0
    fi
    case "$source_real" in
        "$dest_real"/*) return 9 ;;
    esac
    case "$dest_real" in
        "$source_real"/*) return 9 ;;
    esac

    wsq_save_destination_prepare "$dest"
    local prepare_rc=$?
    if [ "$prepare_rc" -eq 11 ]; then
        # Keeping existing saves explicitly discards test data inside this prefix.
        # Never empty an external save target, or follow a save-directory symlink.
        if [ ! -L "$save_abs" ] && [[ "$source_real" = "$prefix_real/"* ]]; then
            find "$save_abs" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} + || return 9
        fi
        return 0
    fi
    [ "$prepare_rc" -eq 0 ] || return "$prepare_rc"

    shopt -s dotglob nullglob
    for item in "$save_abs"/*; do
        if [[ "$source_real" != "$prefix_real/"* ]]; then
            # A pre-existing Batocera save link must not empty its external target.
            if ! cp -a -- "$item" "$dest/"; then
                shopt -u dotglob nullglob
                return 9
            fi
        elif ! mv -- "$item" "$dest/"; then
            shopt -u dotglob nullglob
            return 9
        fi
    done
    shopt -u dotglob nullglob
}

wsq_cleanup_internal_savedir() {
    local prefix="$1" save_rel="$2"
    local save_abs prefix_real save_real parent_real

    save_rel="${save_rel%/}"
    [ -n "$save_rel" ] || return 1

    prefix_real="$(readlink -f -- "$prefix" 2>/dev/null || true)"
    [ -n "$prefix_real" ] || return 1

    save_abs="$prefix/$save_rel"

    # SAVEDIR must remain an internal path of this prefix. Never follow or
    # remove anything outside the prefix.
    parent_real="$(readlink -f -- "$(dirname "$save_abs")" 2>/dev/null || true)"
    case "$parent_real" in
        "$prefix_real"|"$prefix_real"/*) ;;
        *) return 1 ;;
    esac

    # A symlink is never allowed in the final archive. Replace it with a real,
    # empty directory so an extracted .pc/.wine remains directly runnable.
    if [ -L "$save_abs" ]; then
        rm -f -- "$save_abs" || return 1
        mkdir -p -- "$save_abs" || return 1
        return 0
    fi

    # If the path disappeared after moving the save data, recreate it as a
    # real empty directory for portability after extraction.
    if [ ! -e "$save_abs" ]; then
        mkdir -p -- "$save_abs" || return 1
        return 0
    fi

    [ -d "$save_abs" ] || return 1
    save_real="$(readlink -f -- "$save_abs" 2>/dev/null || true)"
    case "$save_real" in
        "$prefix_real"/*) ;;
        *) return 1 ;;
    esac

    # Never hide unexpected data inside the final archive. The save contents
    # must already have been moved to /userdata/saves/windows/<game>.
    if find "$save_abs" -mindepth 1 -print -quit 2>/dev/null | grep -q .; then
        return 2
    fi

    # Keep the real empty directory in the prefix. This makes an extracted
    # archive usable as .pc/.wine without requiring Batocera to recreate it.
    return 0
}

# Preserve an existing mixed-case extension beside the selected prefix.
# Do not choose arbitrarily when several variants already exist.
wsq_adjacent_archive() {
    local target="${1%.*}.wsquashfs" candidate found=""
    if [ ! -e "$target" ] && [ ! -L "$target" ]; then
        for candidate in "${1%.*}".[wW][sS][qQ][uU][aA][sS][hH][fF][sS]; do
            [ -e "$candidate" ] || [ -L "$candidate" ] || continue
            [ -z "$found" ] || return 1
            found="$candidate"
        done
    fi
    printf '%s\n' "${found:-$target}"
}

wsq_prepare_existing_archive() {
    local archive="$1"
    local choice stamp backup
    archive="$(wsq_adjacent_archive "$archive")" || return 4

    WSQ_LAST_ARCHIVE_BACKUP=""
    WSQ_ARCHIVE_BINDING=""
    WSQ_ARCHIVE_TARGET="$archive"
    WSQ_ARCHIVE_ACTION=created

    if [ ! -e "$archive" ] && [ ! -L "$archive" ]; then
        if [ "${2:-}" = choose ]; then
            choice="$(menu_select "$(i18n squash_rename_title)" "$(i18n wsq_archive_name_prompt "$archive")" \
                1 "$(i18n wsq_archive_name_keep)" 3 "$(i18n squash_create_renamed)" 0 "$(i18n cancel)")" || return 10
            case "$choice" in
                1) return 0 ;;
                3)
                    maintenance_choose_renamed_wsquashfs "$archive" || return 10
                    WSQ_ARCHIVE_TARGET="$MAINTENANCE_SELECTED_ARCHIVE"
                    WSQ_ARCHIVE_ACTION=rename
                    return 0 ;;
                *) return 10 ;;
            esac
        fi
        return 0
    fi
    [ -f "$archive" ] || return 4
    local actual="$archive" display="$archive"
    if [ -L "$archive" ]; then
        WSQ_ARCHIVE_BINDING="$(rom_link pin "$archive")" || return 4
        actual="$(rom_link check "$archive" "$WSQ_ARCHIVE_BINDING")" || return 4
        display+=$'\n'"→ $actual"
    fi

    choice="$(menu_select "$(i18n wsq_archive_conflict_title)" \
        "$(i18n wsq_archive_conflict_body "$display")" \
        "1" "$(i18n wsq_archive_conflict_backup)" \
        "2" "$(i18n wsq_archive_conflict_replace)" \
        "3" "$(i18n squash_create_renamed)" \
        "0" "$(i18n cancel)")" || return 10

    case "$choice" in
        1)
            stamp="$(date '+%Y%m%d-%H%M%S')"
            backup="${archive%.*}.backup-${stamp}.${archive##*.}"
            while [ -e "$backup" ] || [ -L "$backup" ]; do
                sleep 1
                stamp="$(date '+%Y%m%d-%H%M%S')"
                backup="${archive%.*}.backup-${stamp}.${archive##*.}"
            done
            if [ -n "$WSQ_ARCHIVE_BINDING" ]; then
                rom_link check "$archive" "$WSQ_ARCHIVE_BINDING" >/dev/null || return 4
                backup="$actual.backup-$stamp"
                ln -- "$actual" "$backup" || return 5
            else
                mv -- "$archive" "$backup" || return 5
            fi
            WSQ_ARCHIVE_ACTION=backup
            WSQ_LAST_ARCHIVE_BACKUP="$backup"
            wt_log "WSquashFS: existing archive backed up: $archive -> $backup"
            return 0
            ;;
        2)
            WSQ_ARCHIVE_ACTION=replace
            # Keep the current archive in place while mksquashfs builds and
            # validates a temporary file. maintenance_squash_wine() replaces
            # the destination only after the new archive has passed validation.
            wt_log "WSquashFS: existing archive will be atomically replaced after validation: $archive"
            return 0
            ;;
        3)
            maintenance_choose_renamed_wsquashfs "$archive" || return 10
            WSQ_ARCHIVE_TARGET="$MAINTENANCE_SELECTED_ARCHIVE"
            WSQ_ARCHIVE_BINDING=""
            WSQ_ARCHIVE_ACTION=rename
            return 0
            ;;
        0|"")
            return 10
            ;;
    esac

    return 10
}

wsq_post_build_menu() {
    local choice title="$(i18n wsq_post_title)"
    local -a items=()
    if [ "${1:-create}" = update ]; then
        title="$(i18n wsq_post_update_title)"
        items+=(update "$(i18n wsq_post_update)")
    fi
    choice="$(menu_select "$title" "$(i18n wsq_post_prompt)" "${items[@]}" \
        "1" "$(i18n wsq_post_new)" \
        "2" "$(i18n wsq_post_toolbox)" \
        "3" "$(i18n wsq_post_es)")" || return 20

    case "$choice" in
        update)
            wsq_update_new
            return 0
            ;;
        1)
            wsq_create_new
            return 0
            ;;
        2)
            return 0
            ;;
        3|"")
            return 20
            ;;
    esac
}

wsq_game_option() {
    python3 "$WT_ROOT/helpers/wsquashfs_options.py" "$1" "$WSQ_CONF" \
        "$(basename "$prefix")" "$2" "${@:3}"
}

wsq_dxvk_test_override() {
    local bundle archive
    bundle="$(wsq_state_value dxvk_test_bundle)" || return 1
    if [ -n "$bundle" ]; then
        printf '%s\n' "$bundle"
    elif [ -s "${DXVK_GAME_FILE:-}" ]; then
        archive="$(wsq_state_value archive)" || return 1
        [ -z "$archive" ] || dxvk_game_bundle "$archive"
    fi
}

wsq_change_test_dxvk_bundle() {
    local current bundle
    current="$(wsq_dxvk_test_override)" || return 1
    [ -n "$current" ] || current="$(dxvk_game_bundle "$prefix")" || return 1
    bundle="$(dxvk_choose_bundle_value test "$current")" || return 1
    wsq_update_state dxvk_test_bundle "$bundle" dxvk_archive_bundle "" || return 1
    wsq_retry_pending
}

wsq_confirm_archive_dxvk_bundle() {
    local bundle="$1" archive="$2" label="$1"
    [ -n "$bundle" ] || return 0
    [ "$bundle" != __GLOBAL__ ] || label="$(i18n wsq_dxvk_follow_global)"
    if yesno_default_no "$(i18n dxvk_per_game)" "$(i18n wsq_dxvk_keep "$(basename "$archive")" "$label")"; then
        printf '%s' "$bundle"
    else
        printf '%s' __UNCHANGED__
    fi
}

wsq_apply_archive_dxvk_bundle() {
    local archive="$1" bundle="$2"
    case "$bundle" in
        ''|__UNCHANGED__) return 0 ;;
        __GLOBAL__) bundle="" ;;
    esac
    dxvk_set_game_bundle "$archive" "$bundle" || {
        msgbox "$(i18n wsq_dxvk_test)" "$(i18n wsq_dxvk_save_failed "$archive")"
        return 1
    }
}

wsq_game_options_menu() {
    local key value label choice
    local -a items=()
    while true; do
        items=()
        for key in enable_hidraw dxvk fps_limit force_large_adress virtual_desktop; do
            value="$(wsq_game_option get "$key")" || return 1
            case "$value" in
                1) label="$(i18n enabled)" ;;
                0) label="$(i18n disabled)" ;;
                *) label="$(i18n wsq_option_inherit)" ;;
            esac
            items+=("$key" "$(i18n "wsq_option_$key") : $label")
        done
        items+=("dxvk_bundle" "$(i18n wsq_dxvk_test)")
        value="$(python3 "$WT_ROOT/helpers/autorun_env.py" get "$prefix/autorun.cmd")" || return 1
        if [ "$value" = 1 ]; then label="$(i18n enabled)"; else label="$(i18n disabled)"; fi
        items+=("umu_direct_game" "$(i18n wsq_umu_direct_title) : $label")
        value="$(python3 "$WT_ROOT/helpers/autorun_env.py" get "$prefix/autorun.cmd" --key PROTON_SONY_HIDRAW_XINPUT)" || return 1
        case "$value" in
            1) label="$(i18n enabled)" ;;
            0) label="$(i18n disabled)" ;;
            *) label="$(i18n wsq_option_inherit)" ;;
        esac
        items+=("sony_xinput" "$(i18n wsq_sony_xinput_title) : $label")
        items+=("relaunch" "$(i18n wsq_options_relaunch)" "back" "$(i18n back)")
        choice="$(menu_select "$(i18n wsq_options_title)" "$(i18n wsq_test_options_prompt)" "${items[@]}")" || return 1
        case "$choice" in
            dxvk_bundle) wsq_change_test_dxvk_bundle ;;
            umu_direct_game)
                value="$(menu_select "$(i18n wsq_umu_direct_title)" "$(i18n wsq_umu_direct_body)" "1" "$(i18n enabled)" "0" "$(i18n disabled)")" || continue
                case "$value" in 0|1) ;; *) continue ;; esac
                python3 "$WT_ROOT/helpers/autorun_env.py" set "$prefix/autorun.cmd" "$value" || return 1
                ;;
            sony_xinput)
                value="$(menu_select "$(i18n wsq_sony_xinput_title)" "$(i18n wsq_sony_xinput_body)" "1" "$(i18n enabled)" "0" "$(i18n disabled)" "inherit" "$(i18n wsq_option_inherit)")" || continue
                case "$value" in 0|1|inherit) ;; *) continue ;; esac
                python3 "$WT_ROOT/helpers/autorun_env.py" set "$prefix/autorun.cmd" "$value" --key PROTON_SONY_HIDRAW_XINPUT || return 1
                ;;
            relaunch) wsq_retry_pending; return 1 ;;
            back) return 0 ;;
            enable_hidraw|dxvk|fps_limit|force_large_adress|virtual_desktop)
                value="$(menu_select "$(i18n "wsq_option_$choice")" "$(i18n wsq_option_prompt)"                     "1" "$(i18n enabled)" "0" "$(i18n disabled)"                     "inherit" "$(i18n wsq_option_inherit)")" || continue
                case "$value" in 0|1|inherit) ;; *) continue ;; esac
                wsq_game_option set "$choice" "$value" || {
                    msgbox "$(i18n wsq_options_title)" "$(i18n wsq_runner_config_failed)"
                    return 1
                } ;;
        esac
    done
}

wsq_apply_executable_selection() {
    local selected="$1" log="${WT_SESSION_LOG:-/dev/null}" mode update_log
    [ -n "$selected" ] || return 1
    mode="$(wsq_state_value mode 2>/dev/null)" || mode=""
    if [ "$mode" = update ]; then
        update_log="$(wsq_state_value update_log 2>/dev/null)" || update_log=""
        [ -z "$update_log" ] || log="$update_log"
    fi
    python3 "$WSQ_UPDATE_HELPER" autorun "$prefix" "$selected" >> "$log" 2>&1 || {
        msgbox "$(i18n wsq_launch_title)" "$(i18n wsq_executable_apply_failed "$selected")"
        return 1
    }
    exe_rel="$selected"
    wsq_update_state exe_rel "$selected" || return 1
}

wsq_install_extra_winetricks() {
    local choice selected verb log pretty runner_label catalog_rows description
    local -x UWT_WINETRICKS_CATALOG="$WT_HOME/cache/winetricks/catalog.json"
    local context="${1:-creation}" confirm_key=wsq_winetricks_confirm failed_key=wsq_winetricks_failed
    if [ "$context" = standalone ]; then
        confirm_key=winetricks_tools_confirm
        failed_key=winetricks_tools_failed
    fi
    local -a verbs=() items=() dotnet_option=()
    if [ "$context" != standalone ]; then
        [ -d "$prefix/drive_c/windows" ] || return 1
    fi
    command -v batocera-wine >/dev/null 2>&1 || {
        msgbox "$(i18n wsq_winetricks_title)" "$(i18n wsq_winetricks_unavailable)"
        return 1
    }
    if [ "$runner" != __SYSTEM__ ] && ! wsq_runner_usable "$(wsq_runner_root "$runner")"; then
        msgbox "$(i18n wsq_winetricks_title)" "$(i18n wsq_winetricks_runner_missing "$runner")"
        return 1
    fi
    [ "$context" = standalone ] || dotnet_option=(dotnet "$(i18n dotnet_title)")
    choice="$(menu_select "$(i18n wsq_winetricks_title)" "$(i18n wsq_winetricks_intro)" \
        common "$(i18n wsq_winetricks_common)" catalogue "$(i18n wsq_winetricks_catalogue)" \
        "${dotnet_option[@]}" \
        back "$(i18n back)")" || return 1
    case "$choice" in
        common)
            for verb in vcrun2022 vcrun2019 vcrun2015 vcrun2013 vcrun2012 vcrun2010 \
                vcrun2008 vcrun2005 d3dcompiler_47 d3dcompiler_43 d3dx9 xact corefonts; do
                items+=("$verb" "$(i18n "wsq_winetricks_$verb")" off)
            done
            selected="$(checklist_select "$(i18n wsq_winetricks_title)" \
                "$(i18n wsq_winetricks_select)" "${items[@]}")" || return 1
            while IFS= read -r verb; do
                [ -z "$verb" ] || verbs+=("$verb")
            done <<< "$selected" ;;
        dotnet) wsq_dotnet_menu; return $? ;;
        catalogue)
            mkdir -p "$WSQ_STATE_DIR" || return 1
            log="$WSQ_STATE_DIR/winetricks-catalog.log"
            if have_dialog; then
                dialog --no-shadow --title "$(i18n wsq_winetricks_title)" --infobox \
                    "$(i18n wsq_winetricks_catalogue_loading)" 8 90
            else
                printf '%s\n' "$(i18n wsq_winetricks_catalogue_loading)" >&2
            fi
            if ! catalog_rows="$(python3 "$WT_ROOT/helpers/winetricks_catalog.py" \
                --home "$WT_HOME" --runner "$runner" 2> "$log")"; then
                msgbox "$(i18n wsq_winetricks_title)" \
                    "$(i18n wsq_winetricks_catalogue_failed "$log" "$(wsq_update_log_detail "$log")")"
                return 1
            fi
            while IFS=$'\t' read -r verb description; do
                [ -z "$verb" ] || items+=("$verb" "$description" off)
            done <<< "$catalog_rows"
            selected="$(checklist_select "$(i18n wsq_winetricks_catalogue)" \
                "$(i18n wsq_winetricks_catalogue_prompt)" "${items[@]}")" || return 1
            while IFS= read -r verb; do
                [ -z "$verb" ] || verbs+=("$verb")
            done <<< "$selected" ;;
        *) return 1 ;;
    esac
    [ "${#verbs[@]}" -gt 0 ] || return 1
    for verb in "${verbs[@]}"; do
        [[ "$verb" =~ ^[a-z0-9][a-z0-9_+-]*(=[a-zA-Z0-9_.+-]*)?$ ]] || {
            msgbox "$(i18n wsq_winetricks_title)" "$(i18n wsq_winetricks_invalid)"
            return 1
        }
    done
    pretty="${verbs[*]}"
    # Keep .NET replacement on the diagnosed, backed-up path even when chosen
    # from the complete catalogue.
    for verb in "${verbs[@]}"; do
        if [ "$verb" = dotnet48 ]; then
            msgbox "$(i18n dotnet_title)" "$(i18n dotnet_manual)"
            return 1
        fi
    done
    runner_label="$runner"
    [ "$runner" != __SYSTEM__ ] || runner_label="$(i18n wsq_runner_system)"
    yesno_default_no "$(i18n wsq_winetricks_title)" \
        "$(i18n "$confirm_key" "$pretty" "$(wsq_display_path "$prefix")" "$runner_label")" || return 1
    wsq_set_runner_config "${WSQ_COMPONENT_SETTINGS_ROM:-$(basename "$prefix")}" "$runner" || return 1
    mkdir -p "$WSQ_STATE_DIR"
    log="${WT_SESSION_LOG:-$WSQ_STATE_DIR/wsquashfs-winetricks.log}"
    wt_log "WSquashFS: Winetricks prefix=$prefix runner=$runner components=$pretty"
    local -a installer=(python3 "$WT_ROOT/helpers/wsquashfs_winetricks.py" "$prefix")
    if [ "$context" = standalone ] || [ -L "$prefix" ]; then
        installer=(python3 "$WT_ROOT/helpers/winetricks_target.py" --home "$WT_HOME" \
            --runner "$runner" --settings-rom-name "${WSQ_COMPONENT_SETTINGS_ROM:-}" "$prefix" tricks)
    fi
    if ! wsq_update_run "$(i18n wsq_winetricks_title)" "$(i18n wsq_winetricks_installing "$pretty")" \
        "$log" "${installer[@]}" "${verbs[@]}"; then
        msgbox "$(i18n wsq_winetricks_title)" \
            "$(i18n "$failed_key" "$log" "$(wsq_update_log_detail "$log")")"
        return 1
    fi
    return 0
}

wsq_launch_failure_menu() {
    local choice new_runner new_exe
    local -a extra=()
    if [ "$(wsq_state_value mode)" = create ]; then
        extra=(winetricks "$(i18n wsq_winetricks_title)")
    fi
    while true; do
        choice="$(menu_select "$(i18n wsq_launch_title)" "$1" \
            "runner" "$(i18n wsq_launch_runner)" \
            "executable" "$(i18n wsq_launch_executable_review)" \
            "${extra[@]}" \
            "dotnet" "$(i18n dotnet_title)" \
            "retry" "$(i18n wsq_launch_retry)" \
            "options" "$(i18n wsq_options_title)" \
            "cancel" "$(i18n wsq_launch_cancel)")" || return 1
        case "$choice" in
            winetricks)
                wsq_install_extra_winetricks || continue
                if yesno "$(i18n wsq_winetricks_title)" "$(i18n wsq_winetricks_retest)"; then
                    wsq_retry_pending
                    return 1
                fi ;;
            dotnet) wsq_dotnet_menu ;;
            runner)
                new_runner="$(wsq_select_runner)" || continue
                wsq_set_runner_config "$(basename "$prefix")" "$new_runner" || {
                    msgbox "$(i18n wsq_launch_title)" "$(i18n wsq_runner_config_failed)"
                    return 1
                }
                runner="$new_runner"
                wsq_save_state "$prefix" "$game_name" "$snapshot" "$exe_rel" "$runner" || return 1
                wsq_retry_pending
                return 1 ;;
            executable)
                new_exe="$(wsq_update_select_executable "$prefix")" || continue
                [ "$new_exe" != "$exe_rel" ] || continue
                wsq_apply_executable_selection "$new_exe" || continue
                wsq_retry_pending
                return 1 ;;
            retry) wsq_retry_pending; return 1 ;;
            options) wsq_game_options_menu || continue ;;
            cancel) wsq_cancel_pending; return 1 ;;
        esac
    done
}

wsq_review_launch() {
    local result="" choice body new_exe
    if [ -f "$WSQ_STATE_DIR/wsq-launch-result" ]; then
        IFS= read -r result < "$WSQ_STATE_DIR/wsq-launch-result" || true
    fi
    case "$result" in
        launch_failed|start_unconfirmed|es_unavailable)
            wsq_launch_failure_menu "$(i18n "wsq_launch_$result")"
            return 1 ;;
        ""|normal|short) ;;
        *) return 1 ;;
    esac

    body="$(i18n wsq_game_worked "$runner")"
    [ "$result" != short ] || body="$(i18n wsq_launch_short)"$'\n\n'"$body"
    while true; do
        choice="$(menu_select "$(i18n wsq_launch_title)" "$body" \
            "yes" "$(i18n wsq_game_yes)" \
            "no" "$(i18n wsq_game_no)" \
            "executable" "$(i18n wsq_launch_executable_review)" \
            "hidraw" "$(i18n wsq_hidraw_retry)" \
            "options" "$(i18n wsq_options_title)" \
            "cancel" "$(i18n wsq_launch_cancel)")" || return 1
        case "$choice" in
            yes)
                rm -f -- "$WSQ_STATE_DIR/wsq-launch-result"
                return 0 ;;
            no)
                wsq_launch_failure_menu "$(i18n wsq_game_failed)"
                [ -s "$WSQ_STATE_FILE" ] || return 1
                continue ;;
            executable)
                new_exe="$(wsq_update_select_executable "$prefix")" || continue
                [ "$new_exe" != "$exe_rel" ] || continue
                wsq_apply_executable_selection "$new_exe" || continue
                wsq_retry_pending
                return 1 ;;
            hidraw)
                wsq_game_option set enable_hidraw 1 || {
                    msgbox "$(i18n wsq_launch_title)" "$(i18n wsq_runner_config_failed)"
                    return 1
                }
                wsq_retry_pending
                return 1 ;;
            options) wsq_game_options_menu || continue ;;
            cancel) wsq_cancel_pending; return 1 ;;
        esac
    done
}

wsq_resume_build() {
    local prefix game_name snapshot exe_rel runner save_rel dest archive save_kind
    local WT_MENU_CANCEL_LABEL="$(i18n back)" navigation_rc
    [ -s "$WSQ_STATE_FILE" ] || {
        msgbox "$(i18n wsq_resume_title)" "$(i18n wsq_no_pending)"
        return
    }

    prefix="$(wsq_state_value prefix)"
    game_name="$(wsq_state_value game_name)"
    snapshot="$(wsq_state_value snapshot)"
    exe_rel="$(wsq_state_value exe_rel)"
    runner="$(wsq_state_value runner)"

    # A committed update can have removed its prefix just before the session
    # closed. Resume the final cleanup without rebuilding an already published ROM.
    local cleanup_only=0 committed_metadata committed_archive
    if [ "$(wsq_state_value mode)" = update ] && [ "$(wsq_state_value phase)" = committed ]; then
        committed_metadata="$(wsq_state_value metadata)"
        if [ -s "$committed_metadata" ] &&
           [ "$(python3 "$WSQ_UPDATE_HELPER" value "$committed_metadata" committed)" = True ]; then
            committed_archive="$(python3 "$WSQ_UPDATE_HELPER" value "$committed_metadata" archive)"
            if [ -f "$committed_archive" ]; then cleanup_only=1; fi
        fi
    fi
    { [ -d "$prefix" ] || [ "$cleanup_only" -eq 1 ]; } && [ -s "$snapshot" ] || {
        wsq_recover_invalid_pending
        return
    }

    local prefix_binding
    prefix_binding="$(wsq_state_value rom_binding)" || return 1
    if [ "$cleanup_only" -eq 0 ] && [ -n "$prefix_binding" ] &&
       ! rom_link check "$prefix" "$prefix_binding" >/dev/null; then
        msgbox "$(i18n wsq_resume_title)" "$(i18n rom_link_changed)"
        return 1
    fi
    if [ "$(wsq_state_value mode)" = update ]; then
        wsq_restore_linked_save_rules || return 1
        local review_update_launch=0
        while true; do
            if [ "$(wsq_state_value phase)" = testing ] || [ "$review_update_launch" -eq 1 ]; then
                review_update_launch=0
                wsq_review_launch || return 12
            fi
            wsq_resume_update
            navigation_rc=$?
            [ "$navigation_rc" -ne 13 ] || continue
            if [ "$navigation_rc" -eq 12 ] && [ -s "$WSQ_STATE_FILE" ] &&
               { [ "$(wsq_state_value phase)" = testing ] ||
                 [ "$(wsq_state_value save_review_ready)" = 1 ]; }; then
                review_update_launch=1
                continue
            fi
            return "$navigation_rc"
        done
    fi

    local WSQ_ALLOW_KEEP_EXISTING=1
    while true; do
        wsq_review_launch || return 12
        while true; do
            wsq_select_save_candidate "$prefix" "$snapshot"
            navigation_rc=$?
            if [ "$navigation_rc" -eq 12 ]; then break; fi
            [ "$navigation_rc" -eq 0 ] || return 12
            save_rel="$WSQ_SELECTED_SAVE"
            save_kind="$WSQ_SAVE_KIND"

            if [ "$save_kind" = registry ]; then
                WSQ_LAST_SAVE_BACKUP=""
                wsq_copy_registry_save
            elif [ "$save_kind" = files ]; then
                yesno_default_no "$(i18n wsq_files_title)" "$(i18n wsq_files_confirm "$save_rel" "$WSQ_SELECTED_SAVEFILES")" || continue
                wsq_copy_savefiles
            else
                yesno_default_no "$(i18n wsq_save_title)" \
                    "$(i18n wsq_save_confirm "$(wsq_display_path "$save_rel")" "$(wsq_display_path "$WSQ_SAVE_ROOT/$game_name")")" || continue
                wsq_move_save_data "$prefix" "$save_rel" "$game_name"
            fi
            local move_rc=$?
            if [ "$move_rc" -ne 0 ]; then
                if [ "$move_rc" -eq 10 ]; then
                    continue
                fi
                msgbox "$(i18n wsq_save_title)" "$(i18n wsq_save_move_failed "$WSQ_SAVE_ROOT/$game_name")"
                return
            fi

            break 2
        done
    done

    if [ "$save_kind" = directory ]; then
        wsq_cleanup_internal_savedir "$prefix" "$save_rel" || {
            msgbox "$(i18n wsq_create_title)" "$(i18n wsq_savedir_cleanup_failed "$prefix/$save_rel")"
            return
        }
    fi

    if [ "$save_kind" = registry ]; then
        wsq_write_autorun "$prefix" "$exe_rel" "." "user.reg"
    elif [ "$save_kind" = files ]; then
        wsq_write_autorun "$prefix" "$exe_rel" "$save_rel" "$WSQ_SELECTED_SAVEFILES"
    else
        wsq_write_autorun "$prefix" "$exe_rel" "$save_rel"
    fi

    if [ -n "${WSQ_LAST_SAVE_BACKUP:-}" ]; then
        msgbox "$(i18n wsq_save_title)" "$(i18n wsq_save_backup_done "$WSQ_LAST_SAVE_BACKUP")"
    fi
    local dxvk_test_bundle dxvk_archive_bundle
    dxvk_test_bundle="$(wsq_state_value dxvk_test_bundle)" || return 1
    WSQ_LAST_SAVE_BACKUP=""
    WSQ_ALLOW_KEEP_EXISTING=0
    rm -f -- "$snapshot" "$WSQ_STATE_FILE"

    local build_prompt
    if [ "$save_kind" = registry ]; then
        build_prompt="$(i18n wsq_registry_build_now)"
    elif [ "$save_kind" = files ]; then
        build_prompt="$(i18n wsq_files_build_now)"
    else
        build_prompt="$(i18n wsq_build_now)"
    fi
    while yesno "$(i18n wsq_create_title)" "$build_prompt"; do
        archive="${prefix%.*}.wsquashfs"
        wsq_prepare_existing_archive "$archive" choose
        local archive_rc=$?
        if [ "$archive_rc" -ne 0 ]; then
            case "$archive_rc" in
                10)
                    continue
                    ;;
                4)
                    msgbox "$(i18n wsq_archive_conflict_title)" "$(i18n wsq_archive_conflict_invalid "$archive")"
                    ;;
                5)
                    msgbox "$(i18n wsq_archive_conflict_title)" "$(i18n wsq_archive_backup_failed "$archive")"
                    ;;
                *)
                    msgbox "$(i18n wsq_archive_conflict_title)" "$(i18n wsq_archive_conflict_failed "$archive")"
                    ;;
            esac
            return
        fi
        archive="$WSQ_ARCHIVE_TARGET"
        local final_game_name
        final_game_name="${archive##*/}"; final_game_name="${final_game_name%.*}"
        if [ "$final_game_name" != "$game_name" ]; then
            dest="$WSQ_SAVE_ROOT/$final_game_name"
            wsq_save_destination_prepare "$dest"
            local save_rc=$?
            if [ "$save_rc" -ne 0 ]; then
                [ "$save_rc" -ne 10 ] || continue
                msgbox "$(i18n wsq_save_title)" "$(i18n wsq_save_move_failed "$dest")"
                return
            fi
            cp -a -- "$WSQ_SAVE_ROOT/$game_name/." "$dest/" || {
                msgbox "$(i18n wsq_save_title)" "$(i18n wsq_save_move_failed "$dest")"
                return
            }
            if [ -n "${WSQ_LAST_SAVE_BACKUP:-}" ]; then
                msgbox "$(i18n wsq_save_title)" "$(i18n wsq_save_backup_done "$WSQ_LAST_SAVE_BACKUP")"
            fi
        fi
        local cleanup_rc=0
        if [ "$save_kind" = directory ]; then
            wsq_cleanup_internal_savedir "$prefix" "$save_rel"
            cleanup_rc=$?
        fi
        if [ "$cleanup_rc" -ne 0 ]; then
            if [ "$cleanup_rc" -eq 2 ]; then
                msgbox "$(i18n wsq_create_title)" "$(i18n wsq_savedir_not_empty "$prefix/$save_rel")"
            else
                msgbox "$(i18n wsq_create_title)" "$(i18n wsq_savedir_cleanup_failed "$prefix/$save_rel")"
            fi
            return
        fi

        dxvk_archive_bundle="$(wsq_confirm_archive_dxvk_bundle "$dxvk_test_bundle" "$archive")"
        if [ -n "$prefix_binding" ] && ! rom_link check "$prefix" "$prefix_binding" >/dev/null; then
            msgbox "$(i18n wsq_create_title)" "$(i18n rom_link_changed)"
            return 1
        fi
        if maintenance_squash_wine "$prefix" "$archive" ask-quick; then
            wsq_finalize_runner_config "$archive" "$runner" "$prefix" || {
                msgbox "$(i18n wsq_create_title)" "$(i18n wsq_runner_finalize_failed "$archive")"
                return
            }
            wsq_apply_archive_dxvk_bundle "$archive" "$dxvk_archive_bundle" || return 1

            if [ -n "${WSQ_LAST_ARCHIVE_BACKUP:-}" ]; then
                msgbox "$(i18n wsq_archive_conflict_title)" \
                    "$(i18n wsq_archive_backup_done "$WSQ_LAST_ARCHIVE_BACKUP")"
            fi

            maintenance_offer_source_deletion "$prefix" "${WT_SESSION_LOG:-/dev/null}" 0 || return 1
            msgbox "$(i18n wsq_create_title)" "$(i18n wsq_build_done "$archive" "$WSQ_SAVE_ROOT/$final_game_name")"
            wsq_restart_emulationstation_deferred || true
            wsq_post_build_menu
            return $?
        else
            msgbox "$(i18n wsq_create_title)" "$(i18n wsq_build_failed)"
        fi
    done
    msgbox "$(i18n wsq_create_title)" "$(i18n wsq_ready_to_squash "$prefix")"
    return 12
}

wsq_final_archive_check() {
    local archive="$1" mode="$2" log="${3:-}" choice label cancel
    case "$mode" in
        quick) label="$(i18n wsq_integrity_quick)" ;;
        full) label="$(i18n wsq_integrity_full)" ;;
        *) return 1 ;;
    esac
    choice="$(menu_select "$(i18n wsq_integrity_title)" "$(i18n wsq_final_check_prompt)" \
        check "$label" skip "$(i18n wsq_final_check_skip)" cancel "$(i18n cancel)")" || return 1
    case "$choice" in
        skip)
            [ -z "$log" ] || printf '\nFinal archive integrity check skipped by user.\n' >> "$log"
            return 0 ;;
        check) ;;
        *) return 1 ;;
    esac
    mkdir -p "$WT_LOG_DIR" "$WSQ_STATE_DIR" || return 1
    if [ -z "$log" ]; then
        log="$(mktemp "$WT_LOG_DIR/wsquashfs-integrity-build-$(date +%Y%m%d-%H%M%S)-XXXXXX.log")" || return 1
        wsq_integrity_rotate_logs "$log" || true
    fi
    if [ "$mode" = quick ]; then
        wsq_update_run "$(i18n wsq_integrity_title)" "$label" "$log" unsquashfs -s "$archive"
    else
        cancel="$(mktemp "$WSQ_STATE_DIR/final-check-cancel-XXXXXX")" || return 1
        rm -f -- "$cancel"
        wsq_update_run "$(i18n wsq_integrity_title)" "$(i18n wsq_update_validate)" "$log" \
            python3 "$WT_ROOT/helpers/wsquashfs_integrity.py" full "$archive" "$log" "$cancel"
        local rc=$?
        rm -f -- "$cancel"
        return "$rc"
    fi
}

wsq_integrity_rotate_logs() {
    python3 - "$WT_LOG_DIR" "$1" "${2:-wsquashfs-integrity-*.log}" <<'PY'
from pathlib import Path
import sys

directory = Path(sys.argv[1])
current = Path(sys.argv[2])
logs = []
for path in directory.glob(sys.argv[3]):
    try:
        if path.is_file() and not path.is_symlink() and path != current:
            logs.append((path.stat().st_mtime_ns, path.name, path))
    except FileNotFoundError:
        pass
logs.sort(reverse=True)
# Reserve one of the 20 slots for the report currently being written.
for _, _, path in logs[19:]:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
PY
}

wsq_integrity_check() {
    local mode selected rows="" path id idx=1 log work cancel pid rc start elapsed choice result=""
    local -a items=()
    command -v unsquashfs >/dev/null 2>&1 || {
        msgbox "$(i18n wsq_integrity_title)" "$(i18n squash_tools_missing)"
        return
    }
    while IFS= read -r path; do
        [ -n "$path" ] || continue
        items+=("$idx" "${path#"$WSQ_WINDOWS_DIR"/}" off)
        rows+="$path"$'\n'
        idx=$((idx+1))
    done < <(python3 "$WT_ROOT/helpers/windows_games.py" "$WSQ_WINDOWS_DIR" archives)
    [ "${#items[@]}" -gt 0 ] || {
        msgbox "$(i18n wsq_integrity_title)" "$(i18n squash_no_wsquashfs)"
        return
    }
    selected="$(checklist_select "$(i18n wsq_integrity_title)" "$(i18n wsq_integrity_select)" "${items[@]}")" || return
    [ -n "$selected" ] || return
    mode="$(menu_select "$(i18n wsq_integrity_title)" "$(i18n wsq_integrity_modes)" \
        full "$(i18n wsq_integrity_full)" quick "$(i18n wsq_integrity_quick)" 0 "$(i18n cancel)")" || return
    case "$mode" in full|quick) ;; *) return ;; esac
    mkdir -p "$WT_LOG_DIR" || return
    work="$(mktemp -d /tmp/uwt-integrity.XXXXXX)" || return
    cancel="$work/cancel"
    log="$(mktemp "$WT_LOG_DIR/wsquashfs-integrity-$(date +%Y%m%d-%H%M%S)-XXXXXX.log")" || { rm -rf -- "$work"; return; }
    wsq_integrity_rotate_logs "$log" || wt_log "WSquashFS: integrity log rotation failed"
    idx=0
    while IFS= read -r id; do
        case "$id" in ''|*[!0-9]*) continue ;; esac
        path="$(sed -n "${id}p" <<< "$rows")"
        [ -n "$path" ] || continue
        idx=$((idx+1))
        start=$SECONDS
        wt_operation_run python3 "$WT_ROOT/helpers/wsquashfs_integrity.py" "$mode" "$path" "$log" "$cancel" &
        pid=$!
        while kill -0 "$pid" 2>/dev/null; do
            elapsed=$((SECONDS-start))
            if have_dialog; then
                DIALOG_TIMEOUT=42 dialog --clear --no-shadow --timeout 1 --ok-label "$(i18n cancel)" \
                    --title "$(i18n wsq_integrity_title)" \
                    --msgbox "$(i18n wsq_integrity_running "$idx" "${path#"$WSQ_WINDOWS_DIR"/}" "$elapsed")" 14 96
                rc=$?
                if [ "$rc" -ne 42 ]; then
                    touch "$cancel"
                    break
                fi
            else
                printf '%s\n' "$(i18n wsq_integrity_running "$idx" "${path#"$WSQ_WINDOWS_DIR"/}" "$elapsed")"
                sleep 1
            fi
        done
        wait "$pid"
        rc=$?
        if [ -e "$cancel" ]; then
            result+="${path#"$WSQ_WINDOWS_DIR"/} : $(i18n wsq_integrity_cancelled)"$'\n'
            break
        fi
        case "$rc" in
            0) choice="$(i18n wsq_integrity_ok)" ;;
            3) choice="$(i18n wsq_integrity_unsupported)" ;;
            *) choice="$(i18n wsq_integrity_error)" ;;
        esac
        result+="${path#"$WSQ_WINDOWS_DIR"/} : $choice"$'\n'
    done <<< "$selected"
    rm -rf -- "$work"
    printf '\n%s\n' "$result" >> "$log"
    msgbox "$(i18n wsq_integrity_title)" "$(i18n wsq_integrity_result "$result" "$log")"
    if yesno "$(i18n wsq_integrity_title)" "$(i18n wsq_integrity_view_log)"; then
        if have_dialog; then
            dialog --clear --no-shadow --exit-label "$(i18n back)" --title "$(i18n wsq_integrity_title)" --textbox "$log" 24 100
        else
            cat -- "$log"
        fi
    fi
}

wsq_v41_savedir_menu() {
    local helper="$WT_ROOT/helpers/v41_savedir_service.py" choice status log
    status="$(python3 "$helper" status 2>/dev/null)" || status=changed
    choice="$(menu_select "$(i18n wsq_v41_title)" "$(i18n wsq_v41_intro "$status")" \
        enable "$(i18n wsq_v41_install)" disable "$(i18n wsq_v41_remove)" cancel "$(i18n back)")" || return
    case "$choice" in enable|disable) ;; *) return ;; esac
    yesno_default_no "$(i18n wsq_v41_title)" "$(i18n wsq_v41_confirm)" || return
    mkdir -p "$WT_LOG_DIR" || return
    log="$(mktemp "$WT_LOG_DIR/v41-savedir-XXXXXX.log")" || return
    if python3 "$helper" "$choice" > "$log" 2>&1; then
        msgbox "$(i18n wsq_v41_title)" "$(i18n wsq_v41_done)"
    else
        msgbox "$(i18n wsq_v41_title)" "$(i18n wsq_v41_failed "$(cat "$log")" "$log")"
    fi
}

wsquashfs_menu() {
    while true; do
        local choice pending=""
        [ -s "$WSQ_STATE_FILE" ] && pending="$(i18n wsq_pending_marker)"
        choice="$(menu_select "$(i18n wsq_title)" "$(i18n wsq_intro)" \
            "1" "$(i18n wsq_create_action)" \
            "2" "$(i18n wsq_update_title)" \
            "3" "$(i18n wsq_resume_action) $pending" \
            "4" "$(i18n squash_wine)" \
            "5" "$(i18n unsquash_wine)" \
            "6" "$(i18n wsq_integrity_title)" \
            "7" "$(i18n wsq_v41_title)" \
            "0" "$(i18n back)")" || return
        case "$choice" in
            1) wsq_create_new ;;
            2) wsq_update_new ;;
            3) wsq_resume_build ;;
            4) maintenance_select_and_squash ;;
            5) maintenance_select_and_unsquash ;;
            6) wsq_integrity_check ;;
            7) wsq_v41_savedir_menu ;;
            0|"") return ;;
        esac
    done
}
