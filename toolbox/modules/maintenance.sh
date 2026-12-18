#!/bin/bash

source "$(dirname "${BASH_SOURCE[0]}")/../lib/operations.sh"
source "$(dirname "${BASH_SOURCE[0]}")/toolbox-backup.sh"

BOTTLES_ROOT="/userdata/system/wine-bottles/windows"
WINDOWS_ROMS_DIR="/userdata/roms/windows"
WT_LOG_DIR="/userdata/system/logs/ultimate-wine-toolbox"
BOTTLES_CACHE="/tmp/wt-bottles-cache.tsv"

maintenance_dir_kib() {
    local path="$1"
    du -sk -- "$path" 2>/dev/null | awk '{print $1+0}'
}

maintenance_kib_human() {
    local kib="${1:-0}"
    human_bytes "$((kib * 1024))"
}

maintenance_bottles_cache_invalidate() {
    rm -f "$BOTTLES_CACHE" 2>/dev/null || true
}

maintenance_bottles_cache_build() {
    local tmp
    tmp="$(mktemp /tmp/wt-bottles-scan.XXXXXX)" || return 1

    if ! python3 - "$WT_ROOT/helpers" "$BOTTLES_ROOT" "$WINDOWS_ROMS_DIR" > "$tmp" <<'PY'
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, sys.argv[1])
from maintenance_environment import bottle_inventory
from windows_games import game_paths

root = Path(sys.argv[2])
roms = Path(sys.argv[3])
errors = []
game_names = {p.name.casefold() for p in game_paths(roms, inventory=True, errors=errors)}
if errors:
    # Never label bottles as orphaned on the basis of an incomplete scan.
    raise SystemExit(1)

records = bottle_inventory(root)

def bottle_has_game(kind: str, name: str) -> bool:
    # Batocera 43+ appends ".wine" to the complete ROM filename.
    # Example:
    #   ROM    : Out of Sight.pc
    #   Bottle : Out of Sight.pc.wine
    #
    # The ROM extension is significant and must not be normalized away.
    if kind == "v43" and name.lower().endswith(".wine"):
        rom_name = name[:-5]
    else:
        rom_name = name

    return rom_name.casefold() in game_names

# One du process per batch instead of one process per bottle.
sizes = {}
paths = [r[3] for r in records]
for pos in range(0, len(paths), 200):
    batch = paths[pos:pos + 200]
    if not batch:
        continue
    try:
        proc = subprocess.run(
            ["du", "-sk", "--", *batch],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
        )
    except OSError:
        continue

    for line in proc.stdout.splitlines():
        try:
            size, path = line.split("\t", 1)
            sizes[path] = int(size)
        except (ValueError, TypeError):
            continue

for kind, runner, name, path in records:
    orphan = "0" if bottle_has_game(kind, name) else "1"
    print("\t".join((kind, runner, name, path, str(sizes.get(path, 0)), orphan)))
PY
    then
        rm -f -- "$tmp"
        return 1
    fi
    mv -f "$tmp" "$BOTTLES_CACHE"
}

maintenance_bottle_records() {
    [ -s "$BOTTLES_CACHE" ] || maintenance_bottles_cache_build || return 1
    cat "$BOTTLES_CACHE"
}

maintenance_bottle_count() {
    maintenance_bottle_records | awk 'END{print NR+0}'
}

maintenance_bottle_total_kib() {
    maintenance_bottle_records | awk -F '\t' '{s+=$5} END{print s+0}'
}

maintenance_orphan_count() {
    maintenance_bottle_records | awk -F '\t' '$6==1 {n++} END{print n+0}'
}

maintenance_orphan_total_kib() {
    maintenance_bottle_records | awk -F '\t' '$6==1 {s+=$5} END{print s+0}'
}

maintenance_bottles_overview() {
    local count total
    count="$(maintenance_bottle_count)"
    total="$(maintenance_bottle_total_kib)"
    msgbox "$(i18n bottles_title)" "$(i18n bottles_overview "$count" "$(maintenance_kib_human "$total")" "$BOTTLES_ROOT")"
}

maintenance_delete_selected_bottles() {
    local mode="${1:-all}"
    local -a items=()
    local rows="" kind runner name path kib orphan label idx=1 count=0
    local selected="" id line selected_paths="" selected_names="" total=0 failures=0

    while IFS=$'\t' read -r kind runner name path kib orphan; do
        [ -n "$path" ] || continue

        if [ "$mode" = "orphans" ] && [ "$orphan" != "1" ]; then
            continue
        fi

        if [ "$kind" = "v43" ]; then
            label="$(i18n bottles_item_v43 "$name" "$runner" "$(maintenance_kib_human "$kib")")"
        else
            label="$(i18n bottles_item_legacy "$name" "$(maintenance_kib_human "$kib")")"
        fi

        items+=("$idx" "$label" "off")
        rows+="$path"$'\t'"$name"$'\t'"$kib"$'\n'
        idx=$((idx+1))
        count=$((count+1))
    done < <(maintenance_bottle_records)

    if [ "$count" -eq 0 ]; then
        if [ "$mode" = "orphans" ]; then
            msgbox "$(i18n bottles_orphans)" "$(i18n bottles_no_orphans)"
        else
            msgbox "$(i18n bottles_title)" "$(i18n bottles_none)"
        fi
        return
    fi

    if [ "$mode" = "orphans" ]; then
        selected="$(checklist_select "$(i18n bottles_orphans)" "$(i18n bottles_orphans_prompt)" "${items[@]}")" || return
    else
        yesno "$(i18n bottles_warning_title)" "$(i18n bottles_warning)" || return
        selected="$(checklist_select "$(i18n bottles_delete_selected)" "$(i18n bottles_select_prompt)" "${items[@]}")" || return
    fi

    [ -n "$selected" ] || return

    while IFS= read -r id; do
        [ -n "$id" ] || continue
        line="$(sed -n "${id}p" <<< "$rows")"
        IFS=$'\t' read -r path name kib <<< "$line"
        [ -n "$path" ] || continue
        selected_paths+="$path"$'\n'
        selected_names+="• $name"$'\n'
        total=$((total + kib))
    done <<< "$selected"

    [ -n "$selected_paths" ] || return

    yesno "$(i18n bottles_confirm_title)" "$(i18n bottles_confirm_delete "$selected_names" "$(maintenance_kib_human "$total")")" || return

    while IFS= read -r path; do
        [ -n "$path" ] || continue
        case "$path" in
            "$BOTTLES_ROOT"/*)
                [ "$path" != "$BOTTLES_ROOT" ] || { failures=$((failures+1)); continue; }
                rm -rf -- "$path" || failures=$((failures+1))
                ;;
            *) failures=$((failures+1)) ;;
        esac
    done <<< "$selected_paths"

    maintenance_bottles_cache_invalidate

    if [ "$failures" -eq 0 ]; then
        msgbox "$(i18n bottles_title)" "$(i18n bottles_delete_done "$(maintenance_kib_human "$total")")"
    else
        msgbox "$(i18n bottles_title)" "$(i18n bottles_delete_partial)"
    fi
}

maintenance_delete_all_bottles() {
    local count total kind runner name path kib orphan failures=0

    count="$(maintenance_bottle_count)"
    total="$(maintenance_bottle_total_kib)"

    [ "$count" -gt 0 ] || {
        msgbox "$(i18n bottles_title)" "$(i18n bottles_none)"
        return
    }

    yesno "$(i18n bottles_warning_title)" "$(i18n bottles_warning)" || return
    yesno "$(i18n bottles_delete_all)" "$(i18n bottles_delete_all_confirm "$count" "$(maintenance_kib_human "$total")")" || return

    while IFS=$'\t' read -r kind runner name path kib orphan; do
        [ -n "$path" ] || continue
        case "$path" in
            "$BOTTLES_ROOT"/*)
                [ "$path" != "$BOTTLES_ROOT" ] || { failures=$((failures+1)); continue; }
                rm -rf -- "$path" || failures=$((failures+1))
                ;;
            *) failures=$((failures+1)) ;;
        esac
    done < <(maintenance_bottle_records)

    maintenance_bottles_cache_invalidate

    if [ "$failures" -eq 0 ]; then
        msgbox "$(i18n bottles_title)" "$(i18n bottles_delete_all_done "$(maintenance_kib_human "$total")")"
    else
        msgbox "$(i18n bottles_title)" "$(i18n bottles_delete_partial)"
    fi
}

maintenance_delete_all_orphans() {
    local count total kind runner name path kib orphan failures=0

    count="$(maintenance_orphan_count)"
    total="$(maintenance_orphan_total_kib)"

    [ "$count" -gt 0 ] || {
        msgbox "$(i18n bottles_orphans)" "$(i18n bottles_no_orphans)"
        return
    }

    yesno "$(i18n bottles_warning_title)" "$(i18n bottles_warning)" || return
    yesno "$(i18n bottles_orphans_delete_all)" "$(i18n bottles_orphans_delete_all_confirm "$count" "$(maintenance_kib_human "$total")")" || return

    while IFS=$'\t' read -r kind runner name path kib orphan; do
        [ "$orphan" = "1" ] || continue
        [ -n "$path" ] || continue
        case "$path" in
            "$BOTTLES_ROOT"/*)
                [ "$path" != "$BOTTLES_ROOT" ] || { failures=$((failures+1)); continue; }
                rm -rf -- "$path" || failures=$((failures+1))
                ;;
            *) failures=$((failures+1)) ;;
        esac
    done < <(maintenance_bottle_records)

    maintenance_bottles_cache_invalidate

    if [ "$failures" -eq 0 ]; then
        msgbox "$(i18n bottles_orphans)" "$(i18n bottles_orphans_delete_all_done "$(maintenance_kib_human "$total")")"
    else
        msgbox "$(i18n bottles_orphans)" "$(i18n bottles_delete_partial)"
    fi
}

maintenance_orphans_menu() {
    while true; do
        local count total choice
        count="$(maintenance_orphan_count)"
        total="$(maintenance_orphan_total_kib)"

        [ "$count" -gt 0 ] || {
            msgbox "$(i18n bottles_orphans)" "$(i18n bottles_no_orphans)"
            return
        }

        choice="$(menu_select "$(i18n bottles_orphans)" \
            "$(i18n bottles_orphans_intro "$count" "$(maintenance_kib_human "$total")")" \
            "1" "$(i18n bottles_orphans_select)" \
            "2" "$(i18n bottles_orphans_delete_all)" \
            "0" "$(i18n back)")" || return

        case "$choice" in
            1) maintenance_delete_selected_bottles orphans ;;
            2) maintenance_delete_all_orphans ;;
            0|"") return ;;
        esac
    done
}

maintenance_bottles_menu() {
    maintenance_bottles_cache_invalidate
    maintenance_bottles_cache_build || {
        msgbox "$(i18n bottles_title)" "$(i18n bottles_scan_failed)"
        return
    }

    while true; do
        local count total choice
        count="$(maintenance_bottle_count)"
        total="$(maintenance_bottle_total_kib)"

        choice="$(menu_select "$(i18n bottles_title)" \
            "$(i18n bottles_intro "$count" "$(maintenance_kib_human "$total")")" \
            "1" "$(i18n bottles_overview_action)" \
            "2" "$(i18n bottles_delete_selected)" \
            "3" "$(i18n bottles_orphans)" \
            "4" "$(i18n bottles_delete_all)" \
            "0" "$(i18n back)")" || return

        case "$choice" in
            1) maintenance_bottles_overview ;;
            2) maintenance_delete_selected_bottles all ;;
            3) maintenance_orphans_menu ;;
            4) maintenance_delete_all_bottles ;;
            0|"") return ;;
        esac
    done
}

maintenance_path_kib() {
    local path="$1"
    if [ -d "$path" ]; then
        maintenance_dir_kib "$path"
    elif [ -f "$path" ]; then
        du -k -- "$path" 2>/dev/null | awk '{print $1+0}'
    else
        printf '0'
    fi
}

maintenance_logs_kib() {
    maintenance_path_kib "$WT_LOG_DIR"
}

maintenance_cache_kib() {
    local total=0 x
    for x in "$WT_HOME/cache" "$WT_HOME/dxvk/cache"; do
        total=$((total + $(maintenance_path_kib "$x")))
    done
    printf '%s' "$total"
}

maintenance_tmp_kib() {
    local total=0 path kib
    shopt -s nullglob
    for path in /tmp/wt-*; do
        [ -e "$path" ] || continue
        kib="$(maintenance_path_kib "$path")"
        total=$((total + kib))
    done
    shopt -u nullglob
    printf '%s' "$total"
}

maintenance_clean_logs() {
    local before current=""
    before="$(maintenance_logs_kib)"

    mkdir -p "$WT_LOG_DIR"
    [ -n "${WT_SESSION_LOG:-}" ] && current="$(readlink -f "$WT_SESSION_LOG" 2>/dev/null || printf '%s' "$WT_SESSION_LOG")"

    while IFS= read -r file; do
        [ -n "$file" ] || continue
        if [ -n "$current" ] && [ "$(readlink -f "$file" 2>/dev/null || printf '%s' "$file")" = "$current" ]; then
            continue
        fi
        rm -f -- "$file" 2>/dev/null || true
    done < <(find "$WT_LOG_DIR" -maxdepth 1 -type f -name '*.log' -print 2>/dev/null)

    if [ -n "${WT_SESSION_LOG:-}" ] && [ -e "$WT_SESSION_LOG" ]; then
        ln -sfn "$(basename "$WT_SESSION_LOG")" "$WT_LOG_DIR/latest.log" 2>/dev/null || true
    else
        rm -f "$WT_LOG_DIR/latest.log" 2>/dev/null || true
    fi

    msgbox "$(i18n cleanup_title)" "$(i18n cleanup_logs_done "$(maintenance_kib_human "$before")")"
}

maintenance_clean_cache_tmp() {
    local cache tmp total path
    cache="$(maintenance_cache_kib)"
    tmp="$(maintenance_tmp_kib)"
    total=$((cache + tmp))

    rm -rf -- "$WT_HOME/cache" "$WT_HOME/dxvk/cache" 2>/dev/null || true
    mkdir -p "$WT_HOME/dxvk/cache"

    shopt -s nullglob
    for path in /tmp/wt-*; do
        rm -rf -- "$path" 2>/dev/null || true
    done
    shopt -u nullglob

    maintenance_bottles_cache_invalidate

    msgbox "$(i18n cleanup_title)" "$(i18n cleanup_temp_done "$(maintenance_kib_human "$total")")"
}

maintenance_cleanup_menu() {
    while true; do
        local logs cache tmp choice
        logs="$(maintenance_logs_kib)"
        cache="$(maintenance_cache_kib)"
        tmp="$(maintenance_tmp_kib)"

        choice="$(menu_select "$(i18n cleanup_title)" \
            "$(i18n cleanup_intro "$(maintenance_kib_human "$logs")" "$(maintenance_kib_human "$cache")" "$(maintenance_kib_human "$tmp")")" \
            "1" "$(i18n cleanup_logs)" \
            "2" "$(i18n cleanup_temp)" \
            "3" "$(i18n cleanup_all)" \
            "0" "$(i18n back)")" || return

        case "$choice" in
            1)
                yesno "$(i18n cleanup_title)" "$(i18n cleanup_logs_confirm)" && maintenance_clean_logs
                ;;
            2)
                yesno "$(i18n cleanup_title)" "$(i18n cleanup_temp_confirm)" && maintenance_clean_cache_tmp
                ;;
            3)
                yesno "$(i18n cleanup_title)" "$(i18n cleanup_all_confirm)" || continue
                maintenance_clean_logs
                maintenance_clean_cache_tmp
                ;;
            0|"") return ;;
        esac
    done
}

maintenance_show_report() {
    local title="$1" file="$2"

    if have_dialog; then
        wt_clear_tty
        dialog --clear --no-shadow --title "$title" --textbox "$file" 28 110
        local rc=$?
        wt_clear_tty
        return $rc
    fi

    clear
    printf '==== %s ====\n\n' "$title"
    cat "$file"
    printf '\n'
    read -r -p "$(i18n press_enter)" _
}

maintenance_find_runner_binary() {
    local root="$1" name="$2" path

    for path in \
        "$root/bin/$name" \
        "$root/files/bin/$name" \
        "$root/usr/bin/$name"; do
        [ -x "$path" ] && { printf '%s' "$path"; return 0; }
    done

    find "$root" -maxdepth 5 \( -type f -o -type l \) -name "$name" -executable -print -quit 2>/dev/null
}

maintenance_verify_runners() {
    local report runner name wine wineserver broken ok=0 bad=0 total=0
    report="$(mktemp /tmp/wt-runner-check.XXXXXX)" || return

    {
        printf '%s\n' "$(i18n runner_check_header "$BATOCERA_CUSTOM_WINE")"
        printf '\n'
    } > "$report"

    if [ ! -d "$BATOCERA_CUSTOM_WINE" ]; then
        printf '%s\n' "$(i18n runner_check_none)" >> "$report"
        maintenance_show_report "$(i18n runner_check_title)" "$report"
        rm -f "$report"
        return
    fi

    while IFS= read -r runner; do
        [ -d "$runner" ] || continue
        name="$(basename "$runner")"
        total=$((total+1))

        wine="$(maintenance_find_runner_binary "$runner" wine)"
        wineserver="$(maintenance_find_runner_binary "$runner" wineserver)"
        broken="$(find "$runner" -xtype l -print 2>/dev/null | wc -l)"

        if [ -n "$wine" ] && [ -n "$wineserver" ] && [ "$broken" -eq 0 ]; then
            printf '[OK] %s\n' "$name" >> "$report"
            ok=$((ok+1))
        else
            printf '[%s] %s\n' "$(i18n runner_check_problem)" "$name" >> "$report"
            bad=$((bad+1))
        fi
    done < <(find "$BATOCERA_CUSTOM_WINE" -mindepth 1 -maxdepth 1 -type d -print 2>/dev/null | sort -f)

    if [ "$total" -eq 0 ]; then
        printf '%s\n' "$(i18n runner_check_none)" >> "$report"
    else
        printf '\n%s\n' "$(i18n runner_check_summary "$total" "$ok" "$bad")" >> "$report"
    fi

    maintenance_show_report "$(i18n runner_check_title)" "$report"
    rm -f "$report"
}

maintenance_verify_dxvk() {
    local report bundle name arch dll issues bundle_total=0 bundle_ok=0 bundle_bad=0
    local global_state active_target invalid_games=0 invalid_bundles=0 game_bundle game_path
    local required_dlls="d3d9.dll d3d10core.dll d3d11.dll dxgi.dll d3d12.dll d3d12core.dll"

    report="$(mktemp /tmp/wt-dxvk-check.XXXXXX)" || return

    {
        printf '%s\n\n' "$(i18n dxvk_check_header "$DXVK_BUNDLE_DIR")"

        if [ -s "$DXVK_GLOBAL_FILE" ]; then
            global_state="$(head -n1 "$DXVK_GLOBAL_FILE" | tr -d '\r\n')"
        else
            global_state="$(i18n dxvk_check_no_global_state)"
        fi
        printf '%s : %s\n' "$(i18n dxvk_check_global_state)" "$global_state"

        if [ -L "$BATOCERA_DXVK_PATH" ]; then
            active_target="$(readlink -f "$BATOCERA_DXVK_PATH" 2>/dev/null || true)"
            if [ -n "$active_target" ]; then
                printf '%s : %s\n' "$(i18n dxvk_check_active_link)" "$active_target"
            else
                printf '%s : %s\n' "$(i18n dxvk_check_active_link)" "$(i18n dxvk_check_broken)"
            fi
        elif [ -e "$BATOCERA_DXVK_PATH" ]; then
            printf '%s : %s\n' "$(i18n dxvk_check_active_link)" "$(i18n dxvk_external_custom)"
        else
            printf '%s : %s\n' "$(i18n dxvk_check_active_link)" "$(i18n dxvk_batocera_default)"
        fi
        printf '\n'
    } > "$report"

    if [ -d "$DXVK_BUNDLE_DIR" ]; then
        while IFS= read -r bundle; do
            [ -d "$bundle" ] || continue
            name="$(basename "$bundle")"
            bundle_total=$((bundle_total+1))
            issues=""

            [ -s "$bundle/bundle.conf" ] || issues+="bundle.conf "
            for arch in x64 x32; do
                [ -d "$bundle/$arch" ] || { issues+="$arch/ "; continue; }
                for dll in $required_dlls; do
                    [ -s "$bundle/$arch/$dll" ] || issues+="$arch/$dll "
                done
            done

            if [ -z "$issues" ]; then
                printf '[OK] %s\n' "$name" >> "$report"
                bundle_ok=$((bundle_ok+1))
            else
                printf '[%s] %s\n' "$(i18n dxvk_check_problem)" "$name" >> "$report"
                printf '  %s : %s\n' "$(i18n dxvk_check_missing)" "$issues" >> "$report"
                bundle_bad=$((bundle_bad+1))
            fi
        done < <(find "$DXVK_BUNDLE_DIR" -mindepth 1 -maxdepth 1 -type d -print 2>/dev/null | sort -f)
    fi

    if [ "$bundle_total" -eq 0 ]; then
        printf '%s\n' "$(i18n dxvk_check_none)" >> "$report"
    fi

    printf '\n%s\n' "$(i18n dxvk_check_assignments)" >> "$report"
    if [ -s "$DXVK_GAME_FILE" ]; then
        while IFS=$'\t' read -r game_bundle game_path; do
            [ -n "$game_bundle" ] && [ -n "$game_path" ] || continue
            if [ ! -d "$DXVK_BUNDLE_DIR/$game_bundle" ]; then
                printf '[%s] %s -> %s (%s)\n' "$(i18n dxvk_check_problem)" "$(basename "$game_path")" "$game_bundle" "$(i18n dxvk_check_bundle_missing)" >> "$report"
                invalid_bundles=$((invalid_bundles+1))
            elif [ ! -e "$game_path" ]; then
                printf '[%s] %s -> %s (%s)\n' "$(i18n dxvk_check_problem)" "$(basename "$game_path")" "$game_bundle" "$(i18n dxvk_check_game_missing)" >> "$report"
                invalid_games=$((invalid_games+1))
            else
                printf '[OK] %s -> %s\n' "$(basename "$game_path")" "$game_bundle" >> "$report"
            fi
        done < "$DXVK_GAME_FILE"
    else
        printf '%s\n' "$(i18n dxvk_check_no_assignments)" >> "$report"
    fi

    printf '\n%s\n' "$(i18n dxvk_check_summary "$bundle_total" "$bundle_ok" "$bundle_bad" "$invalid_bundles" "$invalid_games")" >> "$report"

    maintenance_show_report "$(i18n dxvk_check_title)" "$report"
    rm -f "$report"
}

maintenance_list_wine_dirs() {
    [ -d "$WINDOWS_ROMS_DIR" ] || return 0
    python3 "$WT_ROOT/helpers/windows_games.py" "$WINDOWS_ROMS_DIR" wine
}

maintenance_list_wsquashfs() {
    [ -d "$WINDOWS_ROMS_DIR" ] || return 0
    python3 "$WT_ROOT/helpers/windows_games.py" "$WINDOWS_ROMS_DIR" archives
}

maintenance_next_wsquashfs_name() {
    local dest="$1" base n=1 candidate
    base="${dest%.*}"

    while true; do
        candidate="$base ($n).wsquashfs"
        [ ! -e "$candidate" ] && [ ! -L "$candidate" ] && { printf '%s' "$candidate"; return 0; }
        n=$((n+1))
    done
}

maintenance_choose_renamed_wsquashfs() {
    local original_dest="$1" default_dest default_name entered candidate parent
    parent="$(dirname "$original_dest")"
    default_dest="$(maintenance_next_wsquashfs_name "$original_dest")"
    default_name="$(basename "$default_dest")"

    while true; do
        entered="$(input_text "$(i18n squash_rename_title)" "$(i18n squash_rename_prompt)" "$default_name")" || return 1

        [ -n "$entered" ] || {
            msgbox "$(i18n squash_rename_title)" "$(i18n squash_rename_invalid)"
            continue
        }

        case "$entered" in
            "."|".."|*/*)
                msgbox "$(i18n squash_rename_title)" "$(i18n squash_rename_invalid)"
                continue
                ;;
        esac

        case "${entered,,}" in
            *.wsquashfs) ;;
            *) entered="$entered.wsquashfs" ;;
        esac

        candidate="$parent/$entered"

        if [ -e "$candidate" ] || [ -L "$candidate" ]; then
            msgbox "$(i18n squash_rename_title)" "$(i18n squash_rename_exists "$(basename "$candidate")")"
            default_name="$(basename "$(maintenance_next_wsquashfs_name "$candidate")")"
            continue
        fi

        MAINTENANCE_SELECTED_ARCHIVE="$candidate"
        return 0
    done
}

maintenance_run_progress() {
    local title="$1" body="$2"
    local UWT_OPERATION_OWNER="${UWT_SESSION_OWNER:-}"
    [ -n "$UWT_OPERATION_OWNER" ] || read -r UWT_OPERATION_OWNER _ < /proc/self/stat
    shift 2

    if have_dialog; then
        wt_clear_tty

        if [ -n "${WT_SESSION_LOG:-}" ]; then
            wt_operation_run "$@" 2>>"$WT_SESSION_LOG" | dialog --clear --no-shadow \
                --title "$title" --gauge "$body" 10 92 0
        else
            wt_operation_run "$@" 2>/dev/null | dialog --clear --no-shadow \
                --title "$title" --gauge "$body" 10 92 0
        fi

        local cmd_rc="${PIPESTATUS[0]}"
        wt_clear_tty
        return "$cmd_rc"
    fi

    clear
    printf '==== %s ====\n\n%b\n\n' "$title" "$body"
    wt_operation_run "$@"
}

maintenance_logged_progress() {
    local title="$1" body="$2" log="$3" phase="$4" rc=0 start=$SECONDS
    shift 4
    {
        printf '\n[%s] %s started\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$phase"
        printf 'Command:'; printf ' %q' "$@"; printf '\n'
    } >> "$log" || return 1
    maintenance_run_progress "$title" "$body" wt_operation_logged_command "$log" "$@" || rc=$?
    printf '\n%s exit=%s elapsed_seconds=%s\n' "$phase" "$rc" "$((SECONDS-start))" >> "$log" || return 1
    return "$rc"
}

maintenance_squash_wine() {
    local anchor="$1" dest="$2" validation="${3:-quick}" log="${4:-}" tmp source record
    local output="$2" destination_record="" operation_log="${4:-${WT_SESSION_LOG:-/dev/null}}"
    WT_SQUASH_SOURCE=""
    WT_SQUASH_OUTPUT=""
    [ -d "$anchor" ] && [ -n "$dest" ] || return 1
    record="$(rom_link pin "$anchor")" || return 1
    source="$(rom_link wine "$anchor" "$record")" || return 1
    if [ -L "$dest" ] || { [ "$dest" = "${WSQ_ARCHIVE_TARGET:-}" ] && [ -n "${WSQ_ARCHIVE_BINDING:-}" ]; }; then
        [ "$dest" = "${WSQ_ARCHIVE_TARGET:-}" ] && [ -n "${WSQ_ARCHIVE_BINDING:-}" ] || return 1
        destination_record="$WSQ_ARCHIVE_BINDING"
        dest="$(rom_link check "$output" "$destination_record")" || return 1
    fi
    # Never create the archive inside the prefix to be compressed or removed.
    local parent
    parent="$(readlink -f -- "$(dirname -- "$dest")")" || return 1
    [[ "$parent/" != "$source/"* ]] || return 1
    tmp="$dest.tmp-$$"
    [ ! -e "$tmp" ] && [ ! -L "$tmp" ] || return 1

    if ! maintenance_logged_progress "$(i18n squash_progress_title)" \
        "$(i18n squash_storage_body)" "$operation_log" Storage \
        python3 "$WT_ROOT/helpers/archive_storage.py" "$source" "$tmp"; then
        return 1
    fi

    if ! maintenance_logged_progress \
        "$(i18n squash_progress_title)" \
        "$(i18n squash_progress_body "${anchor#"$WINDOWS_ROMS_DIR"/}")" "$operation_log" Compression \
        mksquashfs "$source" "$tmp" -noappend -comp zstd -percentage; then
        rm -f -- "$tmp" 2>/dev/null || true
        return 1
    fi

    local validation_rc=0
    case "$validation" in
        ask-quick|ask-full)
            wsq_final_archive_check "$tmp" "${validation#ask-}" "$log" || validation_rc=$? ;;
        quick) wt_operation_logged_command "$operation_log" unsquashfs -s "$tmp" >/dev/null || validation_rc=$? ;;
        *) validation_rc=1 ;;
    esac
    if [ "$validation_rc" -ne 0 ]; then
        rm -f -- "$tmp" 2>/dev/null || true
        return 1
    fi

    if ! rom_link check "$anchor" "$record" >/dev/null ||
        { [ -n "$destination_record" ] && ! rom_link check "$output" "$destination_record" >/dev/null; }; then
        rm -f -- "$tmp"
        return 1
    fi
    if ! maintenance_logged_progress "$(i18n squash_progress_title)" \
        "$(i18n squash_finalizing_body "${dest#"$WINDOWS_ROMS_DIR"/}")" "$operation_log" Publication \
        python3 "$WT_ROOT/helpers/archive_publish.py" "$tmp" "$dest"; then
        # Retain the completed output if the filesystem refuses atomic rename.
        return 1
    fi

    WT_SQUASH_SOURCE="$record"
    WT_SQUASH_OUTPUT="$(rom_link pin "$output")" || return 1
    return 0
}

maintenance_delete_wine_dir_symlink_safe() {
    wt_operation_run python3 - "$WT_ROOT/helpers" "$WINDOWS_ROMS_DIR" "$1" <<'PYTHON'
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from windows_games import delete_game

delete_game(Path(sys.argv[2]), Path(sys.argv[3]), wine_only=True)
print(f"source_cleanup_done={sys.argv[3]}", flush=True)
PYTHON
}

maintenance_offer_source_deletion() {
    local source="$1" log="${2:-${WT_SESSION_LOG:-/dev/null}}" announce="${3:-1}"
    local label="${source#"$WINDOWS_ROMS_DIR"/}"
    [ -e "$source" ] || [ -L "$source" ] || return 0

    local record="${WT_SQUASH_SOURCE:-}" archive="${WT_SQUASH_OUTPUT:-}" real choice action=local
    local -a cleanup=(maintenance_delete_wine_dir_symlink_safe "$source")
    local helper="$WT_ROOT/helpers/rom_links.py"
    if [ -n "$record" ]; then
        real="$(rom_link check "$source" "$record")" || {
            msgbox "$(i18n squash_delete_source_title)" "$(i18n rom_link_changed)"
            return 1
        }
    fi
    if [ -L "$source" ]; then
        # A resumed session without the original identity must never guess a target.
        [ -n "$record" ] && [ -n "$archive" ] || return 0
        choice="$(menu_select "$(i18n squash_delete_source_title)" \
            "$(i18n rom_link_prompt "$source" "$real")" \
            keep "$(i18n rom_link_keep)" unlink "$(i18n rom_link_unlink)" \
            both "$(i18n rom_link_both)")" || return 0
        case "$choice" in
            unlink) action=unlink ;;
            both)
                yesno_default_no "$(i18n squash_delete_source_title)" \
                    "$(i18n rom_link_confirm "$real" "$source")" || return 0
                action=both ;;
            *) return 0 ;;
        esac
        cleanup=(python3 "$helper" "$action" "$source" "$record" --root "$WINDOWS_ROMS_DIR" --archive "$archive")
    else
        if [ -n "$record" ] && rom_link linked "$source" --root "$WINDOWS_ROMS_DIR"; then
            label+=$'\n'"$real"
            cleanup=(python3 "$helper" local "$source" "$record" --root "$WINDOWS_ROMS_DIR")
        fi
        yesno_default_no "$(i18n squash_delete_source_title)" \
            "$(i18n squash_delete_source_confirm "$label")" || return 0
    fi
    if { [ -n "$record" ] && ! rom_link check "$source" "$record" >/dev/null; } ||
       { [ -n "$archive" ] && ! rom_link check - "$archive" >/dev/null; }; then
        msgbox "$(i18n squash_delete_source_title)" "$(i18n rom_link_changed)"
        return 1
    fi

    if maintenance_logged_progress "$(i18n squash_delete_source_title)" \
        "$(i18n squash_delete_source_progress "$label")" "$log" SourceCleanup \
        "${cleanup[@]}"; then
        if [ "$announce" != 0 ]; then
            msgbox "$(i18n squash_delete_source_title)" "$(i18n squash_delete_source_done "$label")"
        fi
    else
        local detail="$(i18n squash_delete_source_failed "$label")"
        [ "$log" = /dev/null ] || detail+="\n\n$log"
        msgbox "$(i18n squash_delete_source_title)" "$detail"
        return 1
    fi
    return 0
}

maintenance_detect_wsquashfs_type() {
    local source="$1" listing detected

    [ -f "$source" ] || return 1
    listing="$(mktemp /tmp/wt-wsq-list.XXXXXX)" || return 1

    if ! unsquashfs -l "$source" > "$listing" 2>/dev/null; then
        rm -f "$listing"
        return 1
    fi

    detected="$(python3 - "$listing" <<'PY'
import sys

paths = set()

with open(sys.argv[1], encoding="utf-8", errors="replace") as fh:
    for raw in fh:
        line = raw.rstrip("\r\n")
        marker = "squashfs-root"
        pos = line.find(marker)
        if pos < 0:
            continue

        path = line[pos + len(marker):]
        if path.startswith("/"):
            path = path[1:]
        path = path.rstrip("/")
        if path:
            paths.add(path)

def exists(name):
    return name in paths

def has_prefix(name):
    return any(p == name or p.startswith(name + "/") for p in paths)

# A real Wine prefix has priority, even if autorun.cmd is also present.
prefix_markers = (
    has_prefix("dosdevices"),
    exists("system.reg"),
    exists("user.reg"),
    exists("userdef.reg"),
)

if has_prefix("drive_c") and any(prefix_markers):
    print("wine")
elif exists("autorun.cmd"):
    print("pc")
else:
    print("unknown")
PY
)"

    rm -f "$listing"
    printf '%s' "$detected"
}

maintenance_unsquash_game() {
    local source="$1" out_ext="$2" dest work tmp rc=0
    [ -f "$source" ] || return 1
    case "$out_ext" in wine|pc) ;; *) return 1 ;; esac

    dest="${source%.*}.$out_ext"
    [ ! -e "$dest" ] && [ ! -L "$dest" ] || return 2
    # Keep partial prefixes hidden from every picker. Only remove our own work.
    work="$(mktemp -d "${dest%/*}/.uwt-extract.XXXXXXXX")" || return 1
    tmp="$work/tree"
    if ! maintenance_run_progress \
        "$(i18n unsquash_progress_title)" \
        "$(i18n unsquash_progress_body "${source#"$WINDOWS_ROMS_DIR"/}")" \
        unsquashfs -percentage -d "$tmp" "$source" || [ ! -d "$tmp" ] || [ -L "$tmp" ]; then
        rc=1
    elif ! mv -nT -- "$tmp" "$dest"; then
        rc=1
    elif [ -d "$tmp" ]; then
        rc=2
    fi
    rm -rf -- "$work"
    return "$rc"
}

maintenance_select_and_squash() {
    local -a items=()
    local rows="" path selected id idx=1 created=0 replaced=0 renamed=0 skipped=0 failed=0
    local dest choice target success=0 cleanup_failed=0
    local operation_log="${WT_SESSION_LOG:-/dev/null}"

    command -v mksquashfs >/dev/null 2>&1 && command -v unsquashfs >/dev/null 2>&1 || {
        msgbox "$(i18n squash_title)" "$(i18n squash_tools_missing)"
        return
    }

    while IFS= read -r path; do
        [ -n "$path" ] || continue
        items+=("$idx" "${path#"$WINDOWS_ROMS_DIR"/}" "off")
        rows+="$path"$'\n'
        idx=$((idx+1))
    done < <(maintenance_list_wine_dirs)

    [ "${#items[@]}" -gt 0 ] || {
        msgbox "$(i18n squash_title)" "$(i18n squash_no_wine)"
        return
    }

    selected="$(checklist_select "$(i18n squash_wine)" "$(i18n squash_select_wine)" "${items[@]}")" || return
    [ -n "$selected" ] || return

    yesno "$(i18n squash_title)" "$(i18n squash_confirm)" || return

    while IFS= read -r id; do
        [ -n "$id" ] || continue
        path="$(sed -n "${id}p" <<< "$rows")"
        [ -n "$path" ] || continue

        dest="${path%.*}.wsquashfs"
        target="$dest"
        success=0

        wsq_prepare_existing_archive "$dest"
        local archive_rc=$?
        if [ "$archive_rc" -ne 0 ]; then
            if [ "$archive_rc" -eq 10 ]; then
                skipped=$((skipped+1))
            else
                failed=$((failed+1))
                msgbox "$(i18n squash_title)" "$(i18n wsq_archive_conflict_failed "$dest")"
            fi
            continue
        fi
        target="$WSQ_ARCHIVE_TARGET"
        if maintenance_squash_wine "$path" "$target" quick "$operation_log"; then
            case "$WSQ_ARCHIVE_ACTION" in
                rename) renamed=$((renamed+1)) ;;
                replace|backup) replaced=$((replaced+1)) ;;
                *) created=$((created+1)) ;;
            esac
            success=1
            if [ -n "$WSQ_LAST_ARCHIVE_BACKUP" ]; then
                msgbox "$(i18n squash_title)" "$(i18n wsq_archive_backup_done "$WSQ_LAST_ARCHIVE_BACKUP")"
            fi
        else
            failed=$((failed+1))
            msgbox "$(i18n squash_title)" \
                "$(i18n wsq_update_failed "$path" "$operation_log" "$(wsq_update_log_detail "$operation_log")")"
        fi

        if [ "$success" -eq 1 ]; then
            maintenance_offer_source_deletion "$path" "$operation_log" 0 || cleanup_failed=$((cleanup_failed+1))
        fi
    done <<< "$selected"

    msgbox "$(i18n squash_title)" "$(i18n squash_result "$created" "$replaced" "$renamed" "$skipped" "$failed" "$cleanup_failed")"
}

maintenance_select_and_unsquash() {
    local -a items=()
    local rows="" path selected id idx=1 ok=0 failed=0 skipped=0 rc detected

    command -v unsquashfs >/dev/null 2>&1 || {
        msgbox "$(i18n squash_title)" "$(i18n squash_tools_missing)"
        return
    }

    while IFS= read -r path; do
        [ -n "$path" ] || continue
        items+=("$idx" "${path#"$WINDOWS_ROMS_DIR"/}" "off")
        rows+="$path"$'\n'
        idx=$((idx+1))
    done < <(maintenance_list_wsquashfs)

    [ "${#items[@]}" -gt 0 ] || {
        msgbox "$(i18n squash_title)" "$(i18n squash_no_wsquashfs)"
        return
    }

    selected="$(checklist_select "$(i18n unsquash_wine)" "$(i18n squash_select_wsquashfs_auto)" "${items[@]}")" || return
    [ -n "$selected" ] || return

    yesno "$(i18n squash_title)" "$(i18n unsquash_confirm_auto)" || return

    while IFS= read -r id; do
        [ -n "$id" ] || continue
        path="$(sed -n "${id}p" <<< "$rows")"
        [ -n "$path" ] || continue

        detected="$(maintenance_detect_wsquashfs_type "$path")"
        case "$detected" in
            wine|pc)
                maintenance_unsquash_game "$path" "$detected"
                rc=$?
                case "$rc" in
                    0) ok=$((ok+1)) ;;
                    2) skipped=$((skipped+1)) ;;
                    *) failed=$((failed+1)) ;;
                esac
                ;;
            *)
                msgbox "$(i18n squash_title)" "$(i18n unsquash_unknown_type "${path#"$WINDOWS_ROMS_DIR"/}")"
                failed=$((failed+1))
                ;;
        esac
    done <<< "$selected"

    msgbox "$(i18n squash_title)" "$(i18n unsquash_result "$ok" "$skipped" "$failed")"
}

maintenance_squash_menu() {
    while true; do
        local choice
        choice="$(menu_select "$(i18n squash_title)" "$(i18n squash_intro)" \
            "1" "$(i18n squash_wine)" \
            "2" "$(i18n unsquash_wine)" \
            "0" "$(i18n back)")" || return

        case "$choice" in
            1) maintenance_select_and_squash ;;
            2) maintenance_select_and_unsquash ;;
            0|"") return ;;
        esac
    done
}

maintenance_list_windows_games() {
    [ -d "$WINDOWS_ROMS_DIR" ] || return 0

    python3 "$WT_ROOT/helpers/windows_games.py" "$WINDOWS_ROMS_DIR" games
}

maintenance_delete_game_path_symlink_safe() {
    python3 - "$WT_ROOT/helpers" "$WINDOWS_ROMS_DIR" "$1" <<'PYTHON'
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from windows_games import delete_game

delete_game(Path(sys.argv[2]), Path(sys.argv[3]))
PYTHON
}

maintenance_delete_windows_games() {
    local -a items=()
    local rows="" path selected id idx=1 count=0 selected_paths="" selected_names=""
    local failures=0 deleted=0 record real mode
    local -a bindings=() actions=()

    while IFS= read -r path; do
        [ -n "$path" ] || continue
        items+=("$idx" "${path#"$WINDOWS_ROMS_DIR"/}" "off")
        rows+="$path"$'\n'
        idx=$((idx+1))
        count=$((count+1))
    done < <(maintenance_list_windows_games)

    [ "$count" -gt 0 ] || {
        msgbox "$(i18n games_delete_title)" "$(i18n games_delete_none)"
        return
    }

    selected="$(checklist_select "$(i18n games_delete_title)" "$(i18n games_delete_prompt)" "${items[@]}")" || return
    [ -n "$selected" ] || return

    while IFS= read -r id; do
        [ -n "$id" ] || continue
        path="$(sed -n "${id}p" <<< "$rows")"
        [ -n "$path" ] || continue
        record="$(rom_link pin "$path")" || return 1
        real="$(rom_link check "$path" "$record")" || return 1
        bindings+=("$record")
        if [ -L "$path" ]; then
            actions+=(unlink)
            selected_names+="• ${path#"$WINDOWS_ROMS_DIR"/} — $(i18n rom_link_unlink)"$'\n'
        else
            actions+=(local)
            selected_names+="• ${path#"$WINDOWS_ROMS_DIR"/}"$'\n'
            if rom_link linked "$path" --root "$WINDOWS_ROMS_DIR"; then
                selected_names+="  $real"$'\n'
            fi
        fi
        selected_paths+="$path"$'\n'
    done <<< "$selected"

    [ -n "$selected_paths" ] || return

    yesno_default_no "$(i18n games_delete_confirm_title)" \
        "$(i18n games_delete_confirm "$selected_names")" || return

    idx=0
    while IFS= read -r path; do
        [ -n "$path" ] || continue
        mode="${actions[idx]}"
        record="${bindings[idx]}"
        idx=$((idx+1))
        if rom_link "$mode" "$path" "$record" --root "$WINDOWS_ROMS_DIR"; then
            deleted=$((deleted+1))
        else
            failures=$((failures+1))
        fi
    done <<< "$selected_paths"

    maintenance_bottles_cache_invalidate

    if [ "$failures" -eq 0 ]; then
        msgbox "$(i18n games_delete_title)" "$(i18n games_delete_done "$deleted")"
    else
        msgbox "$(i18n games_delete_title)" "$(i18n games_delete_partial "$deleted" "$failures")"
    fi
}

maintenance_uninstall_toolbox() {
    local uninstall_script="$WT_HOME/uninstall.sh"

    [ -x "$uninstall_script" ] || [ -f "$uninstall_script" ] || {
        msgbox "$(i18n toolbox_uninstall_title)" "$(i18n toolbox_uninstall_missing)"
        return
    }

    yesno_default_no "$(i18n toolbox_uninstall_title)" "$(i18n toolbox_uninstall_warning)" || return
    yesno_default_no "$(i18n toolbox_uninstall_title)" "$(i18n toolbox_uninstall_confirm)" || return

    if bash "$uninstall_script"; then
        msgbox "$(i18n toolbox_uninstall_title)" "$(i18n toolbox_uninstall_done)"
        exit 0
    fi

    msgbox "$(i18n toolbox_uninstall_title)" "$(i18n toolbox_uninstall_failed)"
}

maintenance_summary() {
    local report free_bytes roms_free_bytes free_human roms_free_human
    report="$(mktemp /tmp/wt-environment.XXXXXX)" || return
    free_bytes="$(free_bytes_userdata)"
    roms_free_bytes="$(free_bytes_roms)"
    free_human="$(i18n unknown)"
    roms_free_human="$free_human"
    [ -z "$free_bytes" ] || free_human="$(human_bytes "$free_bytes")"
    [ -z "$roms_free_bytes" ] || roms_free_human="$(human_bytes "$roms_free_bytes")"
    {
        printf '%s\n' "$(i18n maintenance_environment_header "$(batocera_version)" "$(wt_version)" \
            "$free_human" "$roms_free_human" "$(umu_toolbox_status)" "$(mangohud_global_state)" "$(dxvk_status)")"
        python3 "$WT_ROOT/helpers/maintenance_environment.py" /userdata/system "$WT_HOME" \
            "$WINDOWS_ROMS_DIR" "$BATOCERA_CUSTOM_WINE" "$BATOCERA_SYSTEM_WINE" "$WT_LANGUAGE" ||
            printf '%s\n' "$(i18n maintenance_environment_unavailable)"
    } > "$report"
    maintenance_show_report "$(i18n maintenance_summary_title)" "$report"
    rm -f -- "$report"
}

maintenance_menu() {
    while true; do
        local choice
        choice="$(menu_select "$(i18n maintenance_title)" "$(i18n maintenance_intro)" \
            "1" "$(i18n maintenance_summary_title)" \
            "2" "$(i18n bottles_title)" \
            "3" "$(i18n runner_check_title)" \
            "4" "$(i18n dxvk_check_title)" \
            "5" "$(i18n games_delete_title)" \
            "6" "$(i18n batocera_conf_title)" \
            "7" "$(i18n cleanup_title)" \
            "10" "$(maintenance_backup_label)" \
            "8" "$(i18n toolbox_uninstall_title)" \
            "9" "$(i18n runner_normalize_title)" \
            "0" "$(i18n back)")" || return

        case "$choice" in
            1) maintenance_summary ;;
            2) maintenance_bottles_menu ;;
            3) maintenance_verify_runners ;;
            4) maintenance_verify_dxvk ;;
            5) maintenance_delete_windows_games ;;
            6) batocera_conf_menu ;;
            7) maintenance_cleanup_menu ;;
            8) maintenance_uninstall_toolbox ;;
            9) runner_offer_normalization ;;
            10) maintenance_backup_menu ;;
            0|"") return ;;
        esac
    done
}
