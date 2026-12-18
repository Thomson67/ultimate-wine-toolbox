"""ROM aliases must retain their Batocera names through real archive operations."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

WT = Path(__file__).resolve().parents[1] / 'toolbox'
sys.path.insert(0, str(WT / 'helpers'))
import reshade_manager as reshade
import rom_links
import windows_games as games
import winetricks_archive
import winetricks_games as tricks
import winetricks_target
import wsquashfs_update as update

SQUASH = shutil.which('mksquashfs') and shutil.which('unsquashfs')


def prefix(path):
    (path / 'drive_c/windows').mkdir(parents=True)
    (path / 'drive_c/game').mkdir()
    (path / 'drive_c/game/play.exe').write_bytes(b'old game')
    (path / 'system.reg').write_text('registry')
    return path


class WindowsLinks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / 'windows'
        (self.home / 'disk').mkdir()
        self.root.symlink_to('disk')
        self.folder = self.root / 'À deux'
        self.folder.mkdir()
        self.game = self.folder / 'Max Payne[L].wine'
        self.real = prefix(self.home / 'Prefix without extension')
        self.game.symlink_to(os.path.relpath(self.real, self.folder))
        self.archive = self.game.with_suffix('.wsquashfs')

    def shell(self, body, **kwargs):
        proc = subprocess.run(['bash', '-c', r'''
source "$WT_ROOT/lib/common.sh"
WT_HOME="$LAB"
source "$WT_ROOT/lang/fr.sh"
source "$WT_ROOT/modules/maintenance.sh"
source "$WT_ROOT/modules/wsquashfs.sh"
WT_LANGUAGE=fr
WT_SESSION_LOG="$WT_HOME/session.log"
WINDOWS_ROMS_DIR="$WT_HOME/windows"
WSQ_WINDOWS_DIR="$WINDOWS_ROMS_DIR"
clear() { :; }
have_dialog() { return 1; }
msgbox() { printf '%s\n' "$*" >>"$WT_HOME/messages"; }
mksquashfs() { command mksquashfs "$@" -processors 1; }
''' + body], env=dict(os.environ, WT_ROOT=str(WT), LAB=str(self.home),
                       GAME=str(self.game), **kwargs), text=True, capture_output=True,
                       cwd=self.home, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_logical_names_across_root_category_and_leaf_links(self):
        nas = self.home / 'NAS'
        nas.mkdir()
        group = self.root / 'Arcade'
        group.symlink_to(nas)
        (group / 'loop').symlink_to(group)
        (group / 'parent').symlink_to(self.root)
        (group / 'cycle').symlink_to('cycle')
        (group / 'bad.pc').symlink_to('/')
        (group / 'bad.wsquashfs').symlink_to(self.real)
        offline = group / 'offline.wine'
        offline.symlink_to('missing')
        source = self.home / 'content'
        source.mkdir()
        pc = group / 'Game.pc'
        pc.symlink_to(source)
        (source / 'internal.wine').mkdir()
        target = self.home / 'external file'
        target.touch()
        wsq = group / 'Game.WSQUASHFS'
        wtgz = group / 'Game.wtgz'
        for link in (wsq, wtgz):
            link.symlink_to(target)
        self.assertEqual(set(games.game_paths(self.root)), {self.game, pc, wsq, wtgz})
        self.assertIn(offline, games.game_paths(self.root, inventory=True))
        self.assertEqual(set(tricks.prefixes(self.root)), {self.game, pc, wsq})
        self.assertEqual(set(dict(update.update_listing(self.root, 'bases'))), {str(self.game), str(wsq)})
        self.assertNotIn(str(group / 'loop'), dict(update.update_listing(self.root, 'sources')))
        for rom in (self.game, pc, wsq):
            reshade.valid_rom(rom)
        conf = self.home / 'batocera.conf'
        conf.write_text(f'windows["{self.game.name}"].wine-runner=selected\n')
        self.assertEqual(tricks.configured_runner(self.game, conf), 'selected')

    def test_winetricks_uses_real_prefix_but_logical_settings_without_autorun(self):
        def install(path, arguments, **options):
            self.assertEqual(path, self.real)
            self.assertEqual(os.environ['UWT_COMPONENT_ROM_NAME'], self.game.name)
            self.assertEqual(arguments, ['corefonts'])
            return 0
        args = ['winetricks_target.py', '--home', str(self.home), str(self.game), 'tricks', 'corefonts']
        with patch.object(sys, 'argv', args), patch.object(winetricks_target, 'ensure_idle'), \
                patch.object(winetricks_target.tricks, 'install', side_effect=install) as action:
            self.assertEqual(winetricks_target.main(), 0)
            action.assert_called_once()

    def test_manual_removal_unlinks_without_following_external_saves(self):
        self.shell(r'''
checklist_select() { echo 1; }
yesno_default_no() { return 0; }
maintenance_bottles_cache_invalidate() { :; }
maintenance_delete_windows_games
''')
        self.assertFalse(self.game.is_symlink())
        self.assertTrue((self.real / 'system.reg').is_file())

    def test_resume_rejects_retargeting_before_work(self):
        self.shell(r'''
mkdir -p "$WSQ_STATE_DIR"
echo '{}' > "$WT_HOME/snapshot"
wsq_save_state "$GAME" Game "$WT_HOME/snapshot" drive_c/game/play.exe runner || exit 1
mkdir "$WT_HOME/other"
ln -sfn "$WT_HOME/other" "$GAME"
wsq_recover_invalid_pending() { exit 91; }
wsq_review_game() { exit 92; }
! wsq_resume_build
''')
        self.assertIn('Opération annulée', (self.home / 'messages').read_text())
        self.assertEqual(list((self.home / 'other').iterdir()), [])

    def test_refuse_shared_prefix_and_changed_archive(self):
        self.archive.write_bytes(b'checked')
        pin, output = map(rom_links.binding, (self.game, self.archive))
        other = self.root / 'Shared.wine'
        other.symlink_to(self.real)
        with self.assertRaisesRegex(ValueError, 'Another game'):
            rom_links.remove(self.root, self.game, pin, 'both', output)
        other.unlink()
        self.archive.write_bytes(b'damaged')
        with self.assertRaises(ValueError):
            rom_links.remove(self.root, self.game, pin, 'both', output)
        self.assertTrue(self.game.is_dir())

    def test_copy_linked_game_when_preparing_a_prefix(self):
        source = self.home / 'game data'
        source.mkdir()
        (source / 'run.exe').write_bytes(b'payload')
        (source / '.hidden').touch()
        (source / 'saves').symlink_to(self.home / 'other')
        (self.root / 'Linked.pc').symlink_to(source)
        self.shell(r'''
unsquashfs() {
    while [ "$1" != -d ]; do shift; done
    mkdir -p "$2/drive_c/users/steamuser"
}
wsq_prepare_prefix "$WSQ_WINDOWS_DIR/Linked.pc" template Linked "$WSQ_WINDOWS_DIR/Linked.wine"
''')
        for folder in (source, self.root / 'Linked.wine/drive_c/game'):
            self.assertEqual((folder / 'run.exe').read_bytes(), b'payload')
            self.assertTrue((folder / '.hidden').is_file())
            self.assertTrue((folder / 'saves').is_symlink())

    def prepare_update(self):
        original = self.home / 'actual archive'
        original.write_bytes(b'original')
        self.archive.symlink_to(original)
        (self.real / 'autorun.cmd').write_text('DIR=drive_c/game\nCMD="play.exe"\n')
        source = self.root / 'Replacement'
        new = self.home / 'update'
        new.mkdir()
        (new / 'play.exe').write_bytes(b'new game')
        source.symlink_to(new)
        saves = self.home / 'saves'
        saves.mkdir()
        manifest = self.home / 'transaction.json'
        update.prepare(self.game, source, self.archive, saves, manifest, reuse_prefix=True,
                       windows_root=self.root)
        self.assertEqual((source / 'play.exe').read_bytes(), b'new game')
        self.assertFalse((source / 'play.exe').samefile(self.game / 'drive_c/game/play.exe'))
        update.finish_game(manifest)
        staged = self.home / 'staged'
        staged.write_bytes(b'new archive')
        return original, manifest, staged

    def test_update_keeps_links_and_replaces_only_the_real_archive(self):
        original, manifest, staged = self.prepare_update()
        backup = Path(update.commit(manifest, staged))
        self.assertTrue(self.game.is_symlink())
        self.assertTrue(self.archive.is_symlink())
        self.assertEqual(original.read_bytes(), b'new archive')
        self.assertEqual(backup.read_bytes(), b'original')

    def test_update_rejects_retargeting(self):
        original, manifest, staged = self.prepare_update()
        other = self.home / 'unrelated'
        other.write_bytes(b'unrelated')
        self.archive.unlink()
        self.archive.symlink_to(other)
        with self.assertRaises(ValueError):
            update.commit(manifest, staged)
        self.assertEqual(original.read_bytes(), b'original')
        self.assertEqual(other.read_bytes(), b'unrelated')
        self.assertTrue(staged.is_file())

    @unittest.skipUnless(SQUASH, 'SquashFS tools unavailable')
    def test_real_squash_cleanup_choices_and_retargeting(self):
        saves = self.home / 'external saves'
        saves.mkdir()
        (saves / 'progress').write_bytes(b'keep')
        (self.real / 'save').symlink_to(saves)
        other = prefix(self.home / 'other')
        for answer in ('keep', 'decline', 'retarget', 'unlink', 'both'):
            with self.subTest(choice=answer):
                self.game.unlink(missing_ok=True)
                self.game.symlink_to(self.real)
                self.archive.unlink(missing_ok=True)
                self.shell(r'''
yesno_default_no() {
    if [ "$ANSWER" = retarget ]; then ln -sfn "$WT_HOME/other" "$GAME"; fi
    [ "$ANSWER" != decline ]
}
yesno() { return 0; }
checklist_select() { echo 1; }
menu_select() {
    [ "$3" = keep ] || exit 98
    case "$ANSWER" in decline|retarget) echo both ;; *) echo "$ANSWER" ;; esac
}
maintenance_select_and_squash
''', ANSWER=answer)
                self.assertEqual(subprocess.check_output(['unsquashfs', '-cat', self.archive,
                                                         'drive_c/game/play.exe']), b'old game')
                self.assertEqual(self.game.is_symlink(), answer not in ('unlink', 'both'))
                self.assertEqual(self.real.exists(), answer != 'both')
                if answer == 'retarget':
                    self.assertTrue(self.game.samefile(other))
                self.assertTrue(other.is_dir())
                self.assertEqual((saves / 'progress').read_bytes(), b'keep')

    @unittest.skipUnless(SQUASH, 'SquashFS tools unavailable')
    def test_recompress_linked_destination_and_preserve_backup(self):
        physical = self.home / 'original.sqfs'
        physical.write_bytes(b'old')
        self.archive.symlink_to(physical)
        self.shell(r'''
menu_select() { echo 1; }
wt_log() { :; }
wsq_prepare_existing_archive "${GAME%.*}.wsquashfs" || exit 1
maintenance_squash_wine "$GAME" "$WSQ_ARCHIVE_TARGET" || exit 1
printf '%s' "$WSQ_LAST_ARCHIVE_BACKUP" > "$WT_HOME/backup"
''')
        self.assertTrue(self.archive.is_symlink())
        self.assertEqual(Path((self.home / 'backup').read_text()).read_bytes(), b'old')
        self.assertEqual(subprocess.check_output(['unsquashfs', '-cat', physical, 'drive_c/game/play.exe']), b'old game')

    @unittest.skipUnless(SQUASH, 'SquashFS tools unavailable')
    def test_real_archive_rebuild_keeps_alias_for_components(self):
        physical = self.home / 'original.sqfs'
        subprocess.run(['mksquashfs', self.real, physical, '-noappend', '-processors', '1'],
                       check=True, capture_output=True)
        self.archive.symlink_to(physical)
        edit = winetricks_archive.ArchiveEdit(self.archive, self.home)
        with patch.object(winetricks_archive, 'ensure_idle'):
            edit.prepare()
            (edit.prefix / 'component').write_bytes(b'installed')
            edit.build(self.home / 'components.log')
        self.assertTrue(self.archive.is_symlink())
        self.assertEqual(subprocess.check_output(['unsquashfs', '-cat', physical, 'component']), b'installed')
