"""Nested archives retain their Batocera paths throughout the Toolbox."""
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLBOX = Path(__file__).resolve().parents[1] / 'toolbox'
sys.path.insert(0, str(TOOLBOX / 'helpers'))
import windows_games as games
import winetricks_games as winetricks
import wsquashfs_update as update
import wsquashfs_integrity as integrity


class NestedGames(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.real = self.home / 'external disk'
        self.real.mkdir()
        self.root = self.home / 'windows'
        self.root.symlink_to(self.real)
        self.group = self.root / 'À deux' / 'Course [LAN]'
        self.group.mkdir(parents=True)
        self.archive = self.group / 'Game [v2].wsquashfs'
        self.other = self.root / self.archive.name
        self.upper = self.root / 'Arcade' / 'Test.WSQUASHFS'
        self.upper.parent.mkdir()
        self.archives = {self.archive, self.other, self.upper}
        for path in self.archives:
            path.write_bytes(b'original')
        (self.group / 'loop').symlink_to(self.root)
        (self.group / 'alias.wsquashfs').symlink_to(self.archive)
        (self.group / 'Linked.wsquashfs').symlink_to(self.home / 'missing-target')
        for folder in ('.uwt-work', 'Content.pc', 'Prefix.WINE'):
            subdir = self.group / folder / 'data'
            subdir.mkdir(parents=True)
            (subdir / 'internal.wsquashfs').touch()
        (self.group / '.private.wsquashfs').touch()
        (self.group / 'bad\nname.wsquashfs').touch()

    def shell(self, body):
        code = '''
source "$WT_ROOT/modules/maintenance.sh"
source "$WT_ROOT/modules/wsquashfs.sh"
source "$WT_ROOT/modules/graphics.sh"
source "$WT_ROOT/modules/dxvk-manager.sh"
source "$WT_ROOT/modules/antimicrox.sh"
source "$WT_ROOT/modules/winetricks.sh"
WINDOWS_ROMS_DIR="$WT_HOME/windows"
WSQ_WINDOWS_DIR="$WINDOWS_ROMS_DIR"
WINDOWS_ROMS="$WINDOWS_ROMS_DIR"
BOTTLES_ROOT="$WT_HOME/bottles"
BOTTLES_CACHE="$WT_HOME/bottles.tsv"
i18n() { echo "$1"; }
msgbox() { :; }
unsquashfs() { return 1; }
mksquashfs() { return 1; }
''' + body
        result = subprocess.run(['bash', '-uc', code], text=True, capture_output=True, timeout=10,
                                env=dict(os.environ, WT_ROOT=str(TOOLBOX), WT_HOME=str(self.home),
                                         WT_LANGUAGE='fr', GAME=str(self.archive), TEST=str(self.upper)))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_nested_archives_across_selectors(self):
        for kind in ('archives', 'bases'):
            self.assertEqual({Path(p) for p, _ in update.update_listing(self.root, kind)}, self.archives)
        result = set(winetricks.prefixes(self.root))
        self.assertEqual(result, self.archives | {self.group / 'Content.pc'})
        self.assertEqual(set(map(Path, self.shell('maintenance_list_wsquashfs'))), self.archives)
        for listing in ('maintenance_list_windows_games', 'dxvk_list_games', 'mangohud_list_games'):
            with self.subTest(listing=listing):
                rows = self.shell(listing)
                self.assertEqual(set(map(Path, rows)),
                                 self.archives | {self.group / 'Content.pc', self.group / 'Prefix.WINE'})

    def test_picker_labels_include_categories_and_keep_the_original_paths(self):
        rows = self.shell(r'''
menu_select() {
    shift 2
    while [ "$#" -ge 2 ]; do
        if [ "$2" = "${GAME#"$WINDOWS_ROMS"/}" ]; then echo "$1"; return; fi
        shift 2
    done
    return 1
}
amx_choose_game
''')
        self.assertEqual(rows, [str(self.archive)])
        for action in ('wsq_integrity_check', 'maintenance_select_and_unsquash',
                       'winetricks_game_menu', 'wsq_update_new', 'maintenance_delete_windows_games'):
            with self.subTest(action=action):
                self.shell('''
menu_select() { printf '%s\\n' "$@" > "$WT_HOME/picker"; return 1; }
checklist_select() { menu_select "$@"; }
''' + action + ' || :')
                self.assertEqual((self.home / 'picker').read_text().splitlines().count(
                    str(self.archive.relative_to(self.root))), 1)
                (self.home / 'picker').unlink()

    def test_collection_is_not_an_update_source(self):
        source = self.group / 'Game'
        source.mkdir()
        (source / 'Game.exe').touch()
        self.assertFalse(games.is_collection(source))
        self.assertTrue(games.is_collection(self.group.parent))
        rows = update.update_listing(self.root, 'sources', self.archive.name, str(self.archive))
        self.assertEqual(rows[0], (str(source), True))
        self.assertNotIn(str(self.group.parent), dict(rows))
        self.assertNotIn(str(self.group), dict(rows))
        self.assertNotIn(str(self.upper.parent), dict(rows))
        with self.assertRaises(ValueError):
            update.validate_source(self.root / 'Arcade', self.group / 'Content.pc')

    def test_nested_working_prefix_and_recovery(self):
        prefix = self.group / 'Test.wine'
        (prefix / 'system.reg').parent.mkdir()
        (prefix / 'system.reg').touch()
        (prefix / 'drive_c/windows').mkdir(parents=True)
        (prefix / 'drive_c/game').mkdir()
        bak = prefix / 'drive_c/game.bak'
        bak.mkdir()
        self.assertIn(prefix, winetricks.prefixes(self.root))
        result = self.shell("""
menu_select() {
    shift 2
    while [ "$#" -ge 2 ]; do
        if [ "$2" = "À deux/Course [LAN]/Test.wine" ]; then echo "$1"; return; fi
        shift 2
    done
    return 1
}
wsq_select_source_game
""")
        self.assertEqual(result, [str(prefix)])
        self.assertIn(str(prefix), dict(update.update_listing(self.root, 'bases')))
        self.assertEqual(self.shell('wsq_find_unfinished_preparations'), [str(bak)])
        self.assertEqual(self.shell('wsq_update_prefix_target "$GAME" "$WT_HOME/other"'),
                         [str(self.archive.with_suffix('.wine'))])

    def test_extract_keeps_directory_and_handles_uppercase(self):
        self.shell('''
maintenance_run_progress() { mkdir "$6"; }
maintenance_unsquash_game "$TEST" wine
''')
        self.assertTrue(self.upper.with_suffix('.wine').is_dir())
        self.assertFalse((self.root / 'Test.wine').exists())

    def test_bottle_cache_includes_nested_archives_and_broken_links(self):
        for name in ('Test.WSQUASHFS', 'Linked.wsquashfs', 'Gone.wsquashfs'):
            (self.home / 'bottles/runner' / (name + '.wine')).mkdir(parents=True)
        records = self.shell('maintenance_bottles_cache_build && cat "$BOTTLES_CACHE"')
        self.assertEqual({r.split('\t')[2]: r.split('\t')[-1] for r in records},
                         {'Test.WSQUASHFS.wine': '0', 'Linked.wsquashfs.wine': '0', 'Gone.wsquashfs.wine': '1'})
        self.shell('WINDOWS_ROMS_DIR="$WT_HOME/missing"; ! maintenance_bottles_cache_build')

    def test_delete_is_scoped_to_the_selected_game(self):
        for bad in (self.group / 'alias.wsquashfs', self.group / 'loop' / self.other.name,
                    self.root / 'Arcade/../Arcade' / self.upper.name,
                    self.group / 'Content.pc/data/internal.wsquashfs', self.home / 'Outside.wsquashfs'):
            with self.assertRaises((ValueError, OSError)):
                games.delete_game(self.root, bad)
        self.shell('maintenance_delete_game_path_symlink_safe "$GAME"')
        self.assertFalse(self.archive.exists())
        self.assertEqual(self.other.read_bytes(), b'original')
        self.assertEqual(self.upper.read_bytes(), b'original')
        prefix = self.group / 'Prefix.WINE'
        (prefix / 'outside').symlink_to(self.root)
        games.delete_game(self.root, prefix, wine_only=True)
        self.assertFalse(prefix.exists())
        self.assertTrue(self.other.exists())

    def test_reserved_folders_and_malformed_game_directories_are_pruned(self):
        for name in ('media', '@eaDir', '#recycle', '$RECYCLE.BIN', 'lost+found',
                     'Fake.wsquashfs', 'bad\x7fname'):
            decoy = self.group / name / self.archive.name
            decoy.parent.mkdir()
            decoy.touch()
            with self.assertRaises(ValueError):
                games.delete_game(self.root, decoy)
        self.assertEqual(set(map(Path, self.shell('maintenance_list_wsquashfs'))), self.archives)
        self.assertFalse(any(p.name == 'Fake.wsquashfs' for p in games.game_paths(self.root)))

    def test_choose_matching_update_in_the_same_directory_first(self):
        for parent in (self.group, self.root):
            (parent / 'Game').mkdir()
        rows = update.update_listing(self.root, 'sources', self.archive.name, self.archive)
        self.assertEqual(rows[:2], [(str(p / 'Game'), True) for p in (self.group, self.root)])

    def test_integrity_and_editing_skip_all_links_without_inspecting_targets(self):
        target = self.home / 'Outside.wsquashfs'
        target.write_bytes(b'original')
        link = self.group / 'Linked game.wsquashfs'
        link.symlink_to(target)
        with patch.object(os, 'readlink', side_effect=AssertionError('unexpected link lookup')), \
                patch.object(Path, 'is_mount', side_effect=AssertionError('unexpected mount lookup')):
            self.assertNotIn(link, games.sorted_games(self.root))
            self.assertIn(link, games.game_paths(self.root, inventory=True))
        self.shell(r'''
checklist_select() {
    shift 2
    while [ "$#" -ge 3 ]; do printf '%s\n' "$2"; shift 3; done > "$WT_HOME/integrity-list"
    return 1
}
wsq_integrity_check || :
''')
        labels = (self.home / 'integrity-list').read_text().splitlines()
        self.assertCountEqual(labels, [str(p.relative_to(self.root)) for p in self.archives])
        self.assertNotIn(str(link), dict(update.update_listing(self.root, 'archives')))
        self.assertNotIn(link, winetricks.prefixes(self.root))
        with self.assertRaises(ValueError):
            games.delete_game(self.root, link)
        self.assertEqual(target.read_bytes(), b'original')

    def test_runtime_bottles_require_a_unique_owner_and_complete_inventory(self):
        bottles = self.home / 'bottles'
        entry = bottles / 'runner' / (self.archive.name + '.wine')
        entry.mkdir(parents=True)
        def clean(root):
            return update.cleanup_runtime_bottles(bottles, self.archive.name, windows_root=root,
                                                  folder=self.archive.parent)
        self.assertIsNone(clean(self.root))
        self.shell('python3 "$WT_ROOT/helpers/windows_games.py" "$WINDOWS_ROMS" shared --archive "$GAME"')
        self.other.unlink()
        self.assertIsNone(clean(self.home / 'missing'))
        link = self.root / self.archive.name.upper()
        link.symlink_to(self.home / 'missing-target')
        self.assertIsNone(clean(self.root))
        self.assertTrue(entry.exists())
        link.unlink()
        self.assertIsNone(update.cleanup_runtime_bottles(bottles, self.archive.name,
                                                         windows_root=self.root, folder=self.root))
        internal = bottles / 'runner' / 'Unrelated.wine' / 'drive_c' / entry.name
        internal.mkdir(parents=True)
        self.assertEqual(clean(self.root), [str(entry)])
        self.assertTrue(internal.is_dir())
        self.assertFalse(entry.exists())

    def test_extraction_never_overwrites_a_link_or_concurrent_directory(self):
        dest = self.upper.with_suffix('.wine')
        dest.symlink_to(self.home / 'missing')
        self.shell('maintenance_run_progress() { exit 90; }; maintenance_unsquash_game "$TEST" wine; [ "$?" = 2 ]')
        self.assertTrue(dest.is_symlink())
        dest.unlink()
        self.shell('''
maintenance_run_progress() { mkdir "$6" "${TEST%.*}.wine"; touch "$6/file"; }
maintenance_unsquash_game "$TEST" wine
[ "$?" = 2 ]
''')
        self.assertEqual(list(dest.iterdir()), [])
        self.assertFalse(list(dest.parent.glob('.uwt-extract.*')))

    def test_recompression_preserves_extension_case_and_checks_conflicts(self):
        result = self.shell('''
menu_select() { echo 2; }
wt_log() { :; }
wsq_prepare_existing_archive "${TEST%.*}.wsquashfs" && echo "$WSQ_ARCHIVE_TARGET"
''')
        self.assertEqual(result, [str(self.upper)])
        settings = self.shell('''
wsq_set_runner_config() { printf '%s\\n' "$1"; }
wsq_finalize_runner_config "$TEST" runner
''')
        self.assertEqual(settings, [self.upper.name])
        self.upper.with_suffix('.Wsquashfs').touch()
        self.shell('! wsq_adjacent_archive "${TEST%.*}.wine"')

    @unittest.skipUnless(shutil.which('mksquashfs') and shutil.which('unsquashfs'), 'SquashFS tools unavailable')
    def test_nested_real_archive_extract_recompress_update_and_backup(self):
        initial = self.home / 'original.wine'
        (initial / 'drive_c/game').mkdir(parents=True)
        (initial / 'drive_c/windows').mkdir()
        (initial / 'system.reg').touch()
        (initial / 'drive_c/game/old.exe').write_bytes(b'old')
        (initial / 'autorun.cmd').write_text('DIR=drive_c/game\nCMD="old.exe" --launch\n')
        self.archive.unlink()
        subprocess.run(['mksquashfs', initial, self.archive, '-noappend', '-processors', '1',
                        '-comp', 'zstd', '-no-progress'], capture_output=True, check=True)
        log, cancel = self.home / 'check.log', self.home / 'cancel'
        self.assertEqual(integrity.check(self.archive, 'quick', log, cancel), 0)
        self.shell('''
unset -f unsquashfs
maintenance_run_progress() { shift 2; "$@"; }
[ "$(maintenance_detect_wsquashfs_type "$GAME")" = wine ] && maintenance_unsquash_game "$GAME" wine
''')
        prefix = self.archive.with_suffix('.wine')
        self.assertIn(prefix, winetricks.prefixes(self.root))
        self.assertEqual((prefix / 'drive_c/game/old.exe').read_bytes(), b'old')
        source = self.group / 'Game'
        source.mkdir()
        (source / 'new.exe').write_bytes(b'updated')
        saves = self.home / 'saves'
        saves.mkdir()
        manifest = self.home / 'transaction.json'
        update.prepare(prefix, source, self.archive, saves, manifest)
        update.write_autorun(prefix, 'drive_c/game/new.exe')
        update.finish_game(manifest)
        self.shell('''
unset -f unsquashfs
mksquashfs() { command mksquashfs "$@" -processors 1; }
maintenance_logged_progress() { shift 4; "$@"; }
wt_operation_logged_command() { shift; "$@"; }
maintenance_squash_wine "${GAME%.*}.wine" "${GAME%/*}/.staged" quick "$WT_HOME/check.log"
''')
        staged = self.group / '.staged'
        self.assertEqual(integrity.check(staged, 'full', log, cancel), 0)
        backup = Path(update.commit(manifest, staged))
        self.assertEqual(backup.parent, self.group)
        for path, exe, payload in ((self.archive, 'new.exe', b'updated'), (backup, 'old.exe', b'old')):
            self.assertEqual(subprocess.check_output(['unsquashfs', '-cat', path, 'drive_c/game/' + exe]), payload)
        self.assertEqual(self.other.read_bytes(), b'original')
        self.assertFalse(self.other.with_suffix('.wine').exists())
