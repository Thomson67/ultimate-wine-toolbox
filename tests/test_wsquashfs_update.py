"""Update transaction and save isolation regressions, using temporary paths only."""
import json
import os
import subprocess
import shlex
import shutil
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'toolbox/helpers'))
import wsquashfs_update as update
import wsquashfs_integrity as integrity

class UpdateTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.base = Path(t.name)
        self.archive = self.base / 'Game.wsquashfs'; self.archive.write_bytes(b'old archive')
        self.prefix = self.base / 'Game.update-test.wine'
        self.game = self.prefix / 'drive_c/game'; self.game.mkdir(parents=True)
        (self.game / 'old.exe').write_bytes(b'old')
        (self.prefix / 'autorun.cmd').write_text('ENV=FOO=bar\nLANG=fr_FR\nDIR=drive_c/game\nCMD="old.exe" --launch\nSAVEDIR=drive_c/users/root/Saved\n')
        self.source = self.base / 'replacement'; self.source.mkdir()
        (self.source / 'new.exe').write_bytes(b'new')
        self.saves = self.base / 'saves'; self.original_save = self.saves / 'Game'
        self.original_save.mkdir(parents=True)
        (self.original_save / 'slot').write_text('original')
        self.manifest = self.base / 'metadata.json'

    def prepare(self):
        update.prepare(self.prefix, self.source, self.archive, self.saves, self.manifest)
        return Path(json.loads(self.manifest.read_text())['test_save'])

    def legacy_prepare(self):
        # Model a pending operation written by a previous Toolbox version.
        self.prepare()
        data = json.loads(self.manifest.read_text())
        data.pop('preserve_save_links', None)
        data.pop('save_backups', None)
        test = Path(data['test_save'])
        test.mkdir(parents=True, exist_ok=True)
        shutil.copytree(self.original_save, test, dirs_exist_ok=True, symlinks=True)
        location = self.prefix / data['savedir'] if data.get('savedir') else None
        if location is not None and location.is_symlink():
            location.unlink()
        update.save_json(self.manifest, data)
        return test

    def test_root_alias_keeps_steamuser_without_merging(self):
        users = self.prefix / 'drive_c/users'
        root = users / 'root'; root.mkdir(parents=True)
        steam = users / 'steamuser'; steam.mkdir()
        (root / 'duplicate').write_text('old')
        kept = steam / 'profile'; kept.write_text('steam')
        inode = kept.stat().st_ino
        external = self.base / 'external'; external.mkdir()
        (external / 'slot').write_text('save')
        (root / 'save').symlink_to(external)
        update.ensure_root_alias(self.prefix)
        self.assertEqual(os.readlink(root), 'steamuser')
        self.assertEqual(kept.stat().st_ino, inode)
        self.assertFalse((steam / 'duplicate').exists())
        self.assertEqual((external / 'slot').read_text(), 'save')
        update.ensure_root_alias(self.prefix)
        self.assertEqual(kept.stat().st_ino, inode)

    def test_shared_root_inspection_lists_children_and_excludes_test_and_external_links(self):
        self.prepare()
        data=json.loads(self.manifest.read_text())
        data.update(savedir='',savefiles='',save_links=[dict(target=str(self.saves),directory=True)])
        self.manifest.write_text(json.dumps(data))
        (self.saves/'SMG').mkdir()
        external=self.base/'external';external.mkdir()
        (self.saves/'escape').symlink_to(external,target_is_directory=True)
        (self.saves/(self.prefix.stem+'.validated')).mkdir()
        self.assertEqual(update.existing_save_locations(self.manifest),
                         [self.original_save,self.saves/'SMG'])

    def test_retest_of_native_prefix_keeps_permanent_target_and_live_progress(self):
        self.prefix.rename(self.base/'Game.wine'); self.prefix=self.base/'Game.wine'
        test=self.prepare()
        location=self.prefix/'drive_c/users/root/Saved'
        self.assertFalse(test.exists())
        self.assertEqual(location.resolve(), self.original_save)
        (location/'slot').write_text('tested progression')
        prepared=self.saves/'Game.validated'; prepared.mkdir()
        (prepared/'slot').write_text('stale prepared progression')
        update.prepare_retest(self.manifest,prepared)
        self.assertEqual(location.resolve(),self.original_save)
        self.assertEqual((location/'slot').read_text(),'tested progression')
        self.assertEqual(next(self.saves.glob('Game.backup-*')).joinpath('slot').read_text(),'original')

    def test_retest_of_legacy_root_link_preserves_shared_root_semantics(self):
        update.rewrite_save_rules(self.prefix,'','')
        link=self.game/'SMG';link.symlink_to(self.saves,target_is_directory=True)
        self.prepare()
        update.stage_legacy(self.manifest)
        update.restore_legacy(self.prefix,self.manifest)
        update.prepare_retest(self.manifest)
        self.assertEqual(link.resolve(),self.saves)
        self.assertEqual((self.original_save/'slot').read_text(),'original')

    def test_retest_of_dedicated_link_keeps_permanent_target(self):
        update.rewrite_save_rules(self.prefix,'','')
        shared=self.saves/'Shared';shared.mkdir();(shared/'slot').write_text('original shared')
        link=self.prefix/'drive_c/users/root/Custom'
        link.parent.mkdir(parents=True,exist_ok=True);link.symlink_to(shared,target_is_directory=True)
        raw_target = os.path.relpath(shared, link.parent)
        link.unlink(); link.symlink_to(raw_target)
        test=self.prepare()
        self.assertFalse(test.exists())
        self.assertEqual(os.readlink(link), raw_target)
        (link/'slot').write_text('tested shared')
        update.prepare_retest(self.manifest)
        self.assertEqual(os.readlink(link), raw_target)
        self.assertEqual((shared/'slot').read_text(),'tested shared')
        self.assertEqual(next(self.saves.glob('Shared.backup-*')).joinpath('slot').read_text(),
                         'original shared')

    def test_retest_refuses_redirected_prepared_save_copy(self):
        self.legacy_prepare()
        outside=self.base/'outside';outside.mkdir()
        prepared=self.saves/(self.prefix.stem+'.validated')
        prepared.symlink_to(outside,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'prepared save'):
            update.prepare_retest(self.manifest,prepared)
        self.assertEqual((self.original_save/'slot').read_text(),'original')

    def test_root_only_profile_is_renamed_without_copy(self):
        root = self.prefix / 'drive_c/users/root'; root.mkdir(parents=True)
        file = root / 'profile'; file.write_text('profile')
        inode = file.stat().st_ino
        update.ensure_root_alias(self.prefix)
        self.assertEqual(os.readlink(root), 'steamuser')
        self.assertEqual(file.stat().st_ino, inode)

    def test_missing_profiles_are_created(self):
        update.ensure_root_alias(self.prefix)
        users = self.prefix / 'drive_c/users'
        self.assertEqual(os.readlink(users / 'root'), 'steamuser')
        self.assertTrue((users / 'steamuser').is_dir())

    def test_reversed_profile_alias_preserves_files_and_save_links(self):
        for target in ('root', './root', str(self.prefix / 'drive_c/users/root')):
            with self.subTest(target=target):
                users = self.prefix / 'drive_c/users'
                if users.exists():
                    shutil.rmtree(users)
                root = users / 'root'; root.mkdir(parents=True)
                (root / 'profile').write_text('kept')
                inode = (root / 'profile').stat().st_ino
                (root / 'Saved').symlink_to(self.original_save)
                steam = users / 'steamuser'; steam.symlink_to(target)
                update.ensure_root_alias(self.prefix)
                self.assertFalse(steam.is_symlink())
                self.assertEqual(os.readlink(root), 'steamuser')
                self.assertEqual((steam / 'profile').stat().st_ino, inode)
                self.assertEqual(os.readlink(steam / 'Saved'), str(self.original_save))
                update.ensure_root_alias(self.prefix)
                self.assertEqual((root / 'profile').read_text(), 'kept')

    def test_reversed_profile_alias_keeps_save_link_and_profile_path(self):
        root = self.prefix / 'drive_c/users/root'; root.mkdir(parents=True)
        (root / 'Saved').symlink_to(self.original_save)
        (root.parent / 'steamuser').symlink_to('root')
        test_save = self.prepare()
        self.assertFalse(test_save.exists())
        self.assertEqual(os.readlink(root.parent / 'steamuser'), 'root')
        self.assertEqual(os.readlink(root / 'Saved'), str(self.original_save))
        (root / 'Saved/slot').write_text('tested')
        self.assertEqual((self.original_save / 'slot').read_text(), 'tested')
        self.assertTrue((self.game / 'new.exe').is_file())

    def test_invalid_steamuser_alias_is_rejected_without_changes(self):
        users = self.prefix / 'drive_c/users'; users.mkdir(parents=True)
        outside = self.base / 'external-profile'; outside.mkdir()
        for target in ('missing', str(outside), 'root'):
            with self.subTest(target=target):
                steam = users / 'steamuser'; steam.symlink_to(target)
                with self.assertRaises(ValueError):
                    update.ensure_root_alias(self.prefix)
                self.assertEqual(os.readlink(steam), target)
                steam.unlink()
        (users / 'root').symlink_to(outside)
        (users / 'steamuser').symlink_to('root')
        with self.assertRaises(ValueError):
            update.ensure_root_alias(self.prefix)
        self.assertTrue((users / 'root').is_symlink())

    def test_save_link_and_launch_arguments_survive_prepare_and_retest(self):
        save_link = self.prefix / 'drive_c/users/root/Saved'
        save_link.parent.mkdir(parents=True); save_link.symlink_to(self.original_save)
        test_save = self.prepare()
        self.assertFalse(test_save.exists())
        self.assertEqual(os.readlink(save_link), str(self.original_save))
        (save_link / 'slot').write_text('tested')
        self.assertEqual((self.original_save / 'slot').read_text(), 'tested')
        self.assertFalse(self.source.exists())
        self.assertEqual((self.game / 'new.exe').read_bytes(), b'new')
        self.assertFalse((self.game / 'old.exe').exists())
        update.write_autorun(self.prefix, 'drive_c/game/new.exe')
        autorun = (self.prefix / 'autorun.cmd').read_text()
        for line in ('ENV=FOO=bar', 'LANG=fr_FR', 'CMD="new.exe" --launch'):
            self.assertIn(line, autorun)
        update.prepare_retest(self.manifest)
        self.assertEqual(os.readlink(save_link), str(self.original_save))
        self.assertEqual((save_link / 'slot').read_text(), 'tested')

    def test_update_log_detail_shows_recent_failure_reason(self):
        root = Path(__file__).resolve().parents[1]
        log = self.base / 'update.log'
        log.write_text('old line\nsecond line\nthird line\nfourth line\nexact blocking path')
        q = shlex.quote
        script = f"""
WT_ROOT={q(str(root / 'toolbox'))}
source "$WT_ROOT/modules/wsquashfs-update.sh"
wsq_update_log_detail {q(str(log))}
"""
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('exact blocking path', result.stdout)
        self.assertNotIn('old line', result.stdout)

    def test_post_launch_executable_change_preserves_autorun_settings(self):
        root = Path(__file__).resolve().parents[1]
        state = self.base / 'state'; state.mkdir()
        prefix = self.base / 'Executable Review.wine'
        game = prefix / 'drive_c/game'
        game.mkdir(parents=True)
        (game / 'old.exe').write_text('old')
        (game / 'new.exe').write_text('new')
        (prefix / 'autorun.cmd').write_text(
            'ENV=DXVK_HUD=1\nLANG=fr_FR\nDIR=drive_c/game\n'
            'CMD="old.exe" --launch\nSAVEDIR=drive_c/users/root/Saved\n'
            'SAVEFILES=slot*.sav\n'
        )
        log = self.base / 'update.log'
        state_file = state / 'wsquashfs-builder.json'
        state_file.write_text(json.dumps({
            'mode': 'update', 'phase': 'testing', 'prefix': str(prefix),
            'game_name': 'Executable Review', 'snapshot': str(self.base / 'snapshot.json'),
            'exe_rel': 'drive_c/game/old.exe', 'update_log': str(log),
        }))
        q = shlex.quote
        script = f"""
WT_ROOT={q(str(root / 'toolbox'))}; WT_HOME={q(str(self.base))}
source "$WT_ROOT/modules/wsquashfs.sh"
prefix={q(str(prefix))}
exe_rel=drive_c/game/old.exe
wsq_apply_executable_selection drive_c/game/new.exe
"""
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        directives = (prefix / 'autorun.cmd').read_text()
        self.assertIn('CMD="new.exe" --launch', directives)
        self.assertIn('ENV=DXVK_HUD=1', directives)
        self.assertIn('LANG=fr_FR', directives)
        self.assertIn('SAVEDIR=drive_c/users/root/Saved', directives)
        self.assertIn('SAVEFILES=slot*.sav', directives)
        state_data = json.loads(state_file.read_text())
        self.assertEqual(state_data['exe_rel'], 'drive_c/game/new.exe')

    def test_update_workflow_defers_executable_review_until_after_launch(self):
        root = Path(__file__).resolve().parents[1]
        update_module = (root / 'toolbox/modules/wsquashfs-update.sh').read_text()
        create_module = (root / 'toolbox/modules/wsquashfs.sh').read_text()
        update_flow = update_module.split('wsq_update_new() {', 1)[1].split(
            '\nwsq_update_review_save() {', 1
        )[0]
        review_flow = create_module.split('wsq_review_launch() {', 1)[1].split(
            '\nwsq_resume_build() {', 1
        )[0]
        create_flow = create_module.split('wsq_create_new() {', 1)[1].split(
            '\nwsq_recover_invalid_pending() {', 1
        )[0]
        self.assertNotIn('wsq_update_select_executable "$prefix"', update_flow)
        self.assertIn('wsq_update_select_executable "$prefix"', review_flow)
        self.assertIn('exe_rel="$(wsq_select_executable "$target")"', create_flow)

    def test_unfinished_preparation_reports_exact_artifacts(self):
        old_game = self.game.with_name(self.game.name + '.bak')
        old_game.mkdir()
        embedded = self.prefix / '.uwt-update-embedded-save'
        embedded.mkdir()
        with self.assertRaisesRegex(ValueError, 'unfinished preparation artifacts') as error:
            update.prepare(self.prefix, self.source, self.archive, self.saves, self.manifest)
        self.assertIn(str(old_game), str(error.exception))
        self.assertIn(str(embedded), str(error.exception))
        self.assertEqual((self.game / 'old.exe').read_bytes(), b'old')
        self.assertEqual(self.archive.read_bytes(), b'old archive')

    def test_embedded_save_survives_game_replacement(self):
        (self.prefix / 'autorun.cmd').write_text('SAVEDIR=drive_c/game/Saved\n')
        (self.game / 'Saved').mkdir(); (self.game / 'Saved/embedded-slot').write_text('embedded')
        self.prepare()
        self.assertEqual((self.game / 'Saved/embedded-slot').read_text(), 'embedded')

    def test_existing_registry_link_is_kept_across_retest_and_rule_restore(self):
        (self.original_save / 'user.reg').write_text('registry')
        (self.prefix / 'autorun.cmd').write_bytes(b'ENV=FOO=bar\r\nSAVEDIR=.\r\nLANG=fr_FR\r\nSAVEFILES=user.reg')
        (self.prefix / 'user.reg').symlink_to(self.original_save / 'user.reg')
        test_save = self.prepare()
        original_rules = (self.prefix / 'autorun.cmd').read_bytes()
        update.prepare_retest(self.manifest)
        data = json.loads(self.manifest.read_text())
        self.assertFalse(update.directives(self.prefix)[1].get('SAVEFILES'))
        update.restore_live_save_rules(self.manifest, data)
        self.assertEqual((self.prefix / 'autorun.cmd').read_bytes(), original_rules)
        self.assertEqual(os.readlink(self.prefix / 'user.reg'), str(self.original_save / 'user.reg'))
        self.assertEqual((self.prefix / 'user.reg').read_text(), 'registry')
        self.assertFalse(test_save.exists())

    def test_unsafe_sources_are_refused(self):
        (self.source / 'outside').symlink_to(self.original_save)
        with self.assertRaises(ValueError): self.prepare()
        self.assertTrue((self.game / 'old.exe').exists())
        (self.source / 'outside').unlink()
        with self.assertRaises(ValueError): update.validate_source(self.prefix, self.prefix)

    def source_link_fixture(self, missing=False):
        (self.prefix / 'autorun.cmd').write_text('DIR=drive_c/game\nCMD=old.exe\n')
        old = self.game / 'ph/work/out'
        old.parent.mkdir(parents=True)
        old.symlink_to(self.original_save)
        stale = self.saves / '.uwt-test-previous/.legacy-shared/Game'
        if not missing:
            stale.mkdir(parents=True)
            (stale / 'slot').write_text('previous test progress')
        source_link = self.source / 'ph/work/out'
        source_link.parent.mkdir(parents=True)
        source_link.symlink_to(stale)
        return stale, source_link

    def test_source_save_link_requires_consent_without_changing_source(self):
        stale, source_link = self.source_link_fixture()
        offered = update.source_save_links(self.prefix, self.source, self.saves)
        self.assertEqual(offered, [dict(path='ph/work/out', original=str(stale),
                                      target=str(self.original_save))])
        with self.assertRaisesRegex(ValueError, 'link escapes'):
            self.prepare()
        self.assertEqual(os.readlink(source_link), str(stale))
        self.assertTrue((self.game / 'old.exe').is_file())
        self.assertFalse(self.manifest.exists())

    def test_replace_source_save_links_reuses_original_target_and_keeps_previous_progress(self):
        stale, _ = self.source_link_fixture()
        update.prepare(self.prefix, self.source, self.archive, self.saves, self.manifest,
                       replace_source_save_links=True)
        data = json.loads(self.manifest.read_text())
        link = self.game / 'ph/work/out'
        self.assertEqual(os.readlink(link), str(self.original_save))
        self.assertFalse(Path(data['test_save']).exists())
        self.assertEqual((link / 'slot').read_text(), 'original')
        (link / 'slot').write_text('new test')
        self.assertEqual((stale / 'slot').read_text(), 'previous test progress')
        self.assertEqual((self.original_save / 'slot').read_text(), 'new test')
        self.assertEqual(data['replaced_source_save_links'][0]['original'], str(stale))
        update.restore_legacy(self.prefix, self.manifest)
        self.assertEqual(link.resolve(), self.original_save)

    def test_replace_broken_source_save_link(self):
        self.source_link_fixture(missing=True)
        update.prepare(self.prefix, self.source, self.archive, self.saves, self.manifest,
                       replace_source_save_links=True)
        self.assertEqual((self.game / 'ph/work/out/slot').read_text(), 'original')

    def test_replace_consent_does_not_allow_other_external_links(self):
        _, source_link = self.source_link_fixture()
        (self.source / 'other').symlink_to(self.original_save)
        for operation in (lambda: update.source_save_links(self.prefix, self.source, self.saves),
                          lambda: update.prepare(self.prefix, self.source, self.archive,
                              self.saves, self.manifest, replace_source_save_links=True)):
            with self.assertRaisesRegex(ValueError, 'link escapes'):
                operation()
        self.assertTrue(source_link.is_symlink())
        self.assertTrue((self.game / 'old.exe').is_file())

    def test_replace_consent_refuses_redirected_parent(self):
        stale, source_link = self.source_link_fixture()
        source_link.unlink()
        source_link.parent.rmdir()
        source_link.parent.symlink_to(stale)
        with self.assertRaisesRegex(ValueError, 'link escapes'):
            update.source_save_links(self.prefix, self.source, self.saves)

    def test_config_backup_and_all_game_options(self):
        conf = self.base / 'batocera.conf'
        conf.write_text('# comment\nwindows.dxvk=1\nwindows["Game.wsquashfs"].wine-runner=UMU\nwindows["Game.wsquashfs"].custom=42\n')
        backup = self.base / 'backups'
        self.assertEqual(update.copy_config(conf, 'Game.wsquashfs', self.prefix.name, backup), 'UMU')
        self.assertIn(f'windows["{self.prefix.name}"].custom=42', conf.read_text())
        self.assertEqual(len(list(backup.iterdir())), 1)
        self.assertIn('windows.dxvk=1', conf.read_text())

    def test_commit_preserves_original_archive_and_saves(self):
        self.legacy_prepare(); staged = self.base / 'replacement.wsquashfs'; staged.write_bytes(b'new archive')
        prepared = self.saves / 'validated'; prepared.mkdir(); (prepared / 'slot').write_text('new save')
        backup = update.commit(self.manifest, staged, prepared)
        self.assertEqual(backup.read_bytes(), b'old archive')
        self.assertEqual(self.archive.read_bytes(), b'new archive')
        self.assertEqual((self.original_save / 'slot').read_text(), 'new save')
        data = json.loads(self.manifest.read_text())
        self.assertEqual((Path(data['save_backup']) / 'slot').read_text(), 'original')
        self.assertTrue(data['committed'])

    def test_archive_changed_refuses_both_replacements(self):
        self.legacy_prepare(); self.archive.write_bytes(b'changed archive')
        staged = self.base / 'new.wsquashfs'; staged.write_bytes(b'new')
        prepared = self.saves / 'validated'; prepared.mkdir()
        with self.assertRaises(ValueError): update.commit(self.manifest, staged, prepared)
        self.assertEqual(self.archive.read_bytes(), b'changed archive')
        self.assertEqual((self.original_save / 'slot').read_text(), 'original')

    def test_failed_archive_swap_restores_original_saves(self):
        self.legacy_prepare(); staged = self.base / 'new.wsquashfs'; staged.write_bytes(b'new')
        prepared = self.saves / 'validated'; prepared.mkdir(); (prepared / 'slot').write_text('new save')
        with patch.object(update.os, 'replace', side_effect=OSError('write error')):
            with self.assertRaises(OSError): update.commit(self.manifest, staged, prepared)
        self.assertEqual(self.archive.read_bytes(), b'old archive')
        self.assertEqual((self.original_save / 'slot').read_text(), 'original')
        self.assertEqual((prepared / 'slot').read_text(), 'new save')

    def test_shell_compression_failure_can_resume_without_touching_original_saves(self, final_mode="backup", navigate_back=0, deleted_original=False, delete_source=False, cleanup_failure=False):
        test_save = self.legacy_prepare()
        (test_save / 'slot').write_text('tested save')
        root = Path(__file__).resolve().parents[1]
        state_dir = self.base / 'state'; state_dir.mkdir()
        state = state_dir / 'wsquashfs-builder.json'
        snapshot = state_dir / 'before.json'; snapshot.write_text('{}')
        log = self.base / 'update.log'; log.touch()
        state.write_text(json.dumps(dict(prefix=str(self.prefix), game_name='Game', snapshot=str(snapshot), exe_rel='drive_c/game/new.exe', runner='__SYSTEM__', mode='update', metadata=str(self.manifest), phase='testing', update_log=str(log))))
        tools = self.base / 'bin'; tools.mkdir()
        unsquash = tools / 'unsquashfs'
        unsquash.write_text('#!/bin/sh\nif [ "$1" = -help ]; then echo "-pf pseudo-file"; fi\nexit 0\n')
        unsquash.chmod(0o755)
        q = shlex.quote
        script = f"""
WT_ROOT={q(str(root / 'toolbox'))}
WT_HOME={q(str(self.base))}
source "$WT_ROOT/modules/maintenance.sh"
WINDOWS_ROMS_DIR={q(str(self.base))}
source "$WT_ROOT/modules/wsquashfs.sh"
WSQ_STATE_DIR={q(str(state_dir))}; WSQ_STATE_FILE={q(str(state))}
WSQ_SAVE_ROOT={q(str(self.saves))}; WSQ_CONF={q(str(self.base / 'batocera.conf'))}
have_dialog() {{ return 1; }}
wt_clear_tty() {{ :; }}
i18n() {{ printf '%s' "$1"; }}
msgbox() {{
    case "$2" in wsq_update_done*)
        [ {int(delete_source)} -eq 0 ] || [ ! -e {q(str(self.prefix))} ] || exit 84
        [ ! -e "$WSQ_STATE_FILE" ] || exit 85 ;;
    esac
    echo "$2" >> "$WT_HOME/messages"
}}
clear() {{ :; }}
menu_select() {{
    echo final >> "$WT_HOME/navigation"
    if [ {navigate_back} -ne 0 ] && [ ! -f "$WT_HOME/back-once" ] &&
       {{ [ {navigate_back} -ne 3 ] || [ "$(wsq_state_value phase)" = ready ]; }}; then
        touch "$WT_HOME/back-once"
        if [ {navigate_back} -ne 3 ]; then
            [ ! -d "$WSQ_SAVE_ROOT/Game.update-test.validated" ] || exit 80
            [ -L "$prefix/drive_c/users/root/Saved" ] || exit 82
        fi
        [ "$(cat {q(str(test_save / 'slot'))})" = 'tested save' ] || exit 81
        if [ {navigate_back} -ne 2 ]; then echo back; return 0; fi
        return 1
    fi
    printf {final_mode}
}}
wsq_review_launch() {{ :; }}
wsq_update_review_save() {{ echo review >> "$WT_HOME/navigation"; WSQ_SAVE_KIND=existing; WSQ_SELECTED_SAVE=drive_c/users/root/Saved; }}
yesno_default_no() {{ [ "$1" != squash_delete_source_title ] || [ {int(delete_source)} -eq 1 ]; }}
wsq_restart_emulationstation_deferred() {{ :; }}
wsq_post_build_menu() {{ :; }}
maintenance_squash_wine() {{ return 1; }}
wsq_resume_build
python3 - {q(str(self.archive))} {q(str(self.original_save / 'slot'))} "$WSQ_STATE_FILE" <<'CHECK'
import json, sys
from pathlib import Path
assert Path(sys.argv[1]).read_bytes() == b'old archive'
assert Path(sys.argv[2]).read_text() == 'original'
assert json.loads(Path(sys.argv[3]).read_text())['phase'] == 'ready'
CHECK
[ "$?" = 0 ] || exit 3
maintenance_squash_wine() {{ printf 'new archive' > "$2"; }}
if [ {int(cleanup_failure)} -eq 1 ]; then
    maintenance_delete_wine_dir_symlink_safe() {{ echo 'cleanup test: Permission denied' >&2; return 7; }}
fi
{("rm -- " + q(str(self.archive))) if deleted_original else ":"}
wsq_resume_build
"""
        result = subprocess.run(['bash', '-c', script], env=dict(os.environ, PATH=str(tools) + ':' + os.environ['PATH']), capture_output=True, text=True)
        if cleanup_failure:
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.archive.read_bytes(), b'new archive')
            self.assertEqual(json.loads(state.read_text())['phase'], 'committed')
            self.assertTrue(self.prefix.exists())
            self.assertIn('SourceCleanup exit=7', log.read_text())
            self.assertIn('Permission denied', log.read_text())
            self.assertIn('squash_delete_source_failed', (self.base / 'messages').read_text())
            self.assertNotIn('wsq_update_done', (self.base / 'messages').read_text())
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.prefix.exists(), not delete_source)
        self.assertFalse(state.exists())
        self.assertEqual(self.archive.read_bytes(), b'new archive')
        self.assertEqual((self.original_save / 'slot').read_text(), 'tested save')
        self.assertEqual(len(list(self.base.glob('Game.backup-*.wsquashfs'))), 1 if final_mode == 'backup' and not deleted_original else 0)
        if navigate_back in (1, 2):
            self.assertEqual((self.base/'navigation').read_text().splitlines()[:4],
                             ['review', 'final', 'review', 'final'])
        if navigate_back == 3:
            self.assertEqual((self.base/'navigation').read_text().splitlines(),
                             ['review', 'final', 'final', 'review', 'final'])
            self.assertEqual(list(self.saves.glob('*.validated.backup-*')), [])

    def test_shell_linked_update_preserves_live_save_on_compression_failure(self, existing_link=True):
        if existing_link:
            link = self.game / 'Save'
            raw_target = os.path.relpath(self.original_save, link.parent)
            link.symlink_to(raw_target)
        self.prepare()
        if not existing_link:
            link = self.prefix / 'drive_c/users/root/Saved'
            raw_target = str(self.original_save)
        (link / 'slot').write_text('played')
        root = Path(__file__).resolve().parents[1]
        state = self.base / 'pending.json'
        log = self.base / 'update.log'
        state.write_text(json.dumps(dict(phase='testing', metadata=str(self.manifest),
                                              update_log=str(log))))
        q = shlex.quote
        script = f'''
WT_ROOT={q(str(root / 'toolbox'))}
WT_HOME={q(str(self.base))}
source "$WT_ROOT/modules/wsquashfs.sh"
WSQ_STATE_FILE={q(str(state))}
WSQ_SAVE_ROOT={q(str(self.saves))}
WSQ_CONF={q(str(self.base / 'batocera.conf'))}
i18n() {{ printf '%s' "$1"; }}
msgbox() {{ :; }}
menu_select() {{ printf keep; }}
wsq_update_final_choice() {{ printf replace; }}
maintenance_squash_wine() {{ return 1; }}
run_update() {{
    local prefix={q(str(self.prefix))} game_name=Game
    wsq_resume_update
}}
run_update
'''
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(state.read_text())['phase'], 'ready')
        self.assertEqual(os.readlink(link), raw_target)
        self.assertEqual((link / 'slot').read_text(), 'played')
        self.assertEqual(next(self.saves.glob('Game.backup-*')).joinpath('slot').read_text(),
                         'original')
        self.assertEqual(self.archive.read_bytes(), b'old archive')

    def test_shell_native_update_restores_permanent_link_after_compression_failure(self):
        self.test_shell_linked_update_preserves_live_save_on_compression_failure(existing_link=False)

    def test_replace_and_delete_source_finishes_only_after_cleanup(self):
        self.test_shell_compression_failure_can_resume_without_touching_original_saves(
            final_mode='replace', delete_source=True)
        self.assertIn('SourceCleanup exit=0', (self.base / 'update.log').read_text())

    def test_failed_source_cleanup_retains_committed_state_and_reports_failure(self):
        self.test_shell_compression_failure_can_resume_without_touching_original_saves(
            final_mode='replace', delete_source=True, cleanup_failure=True)

    def test_cleanup_retry_does_not_recompress_committed_archive(self, source_already_gone=False):
        self.test_failed_source_cleanup_retains_committed_state_and_reports_failure()
        if source_already_gone:
            shutil.rmtree(self.prefix)
        root = Path(__file__).resolve().parents[1]; q = shlex.quote
        script = f"""
WT_ROOT={q(str(root / 'toolbox'))}; WT_HOME={q(str(self.base))}
source "$WT_ROOT/modules/maintenance.sh"
WINDOWS_ROMS_DIR={q(str(self.base))}
source "$WT_ROOT/modules/wsquashfs.sh"
WSQ_SAVE_ROOT={q(str(self.saves))}; WSQ_CONF={q(str(self.base / 'batocera.conf'))}
have_dialog() {{ return 1; }}; wt_clear_tty() {{ :; }}; clear() {{ :; }}
i18n() {{ printf '%s' "$1"; }}; msgbox() {{ :; }}; yesno_default_no() {{ return 0; }}
maintenance_squash_wine() {{ echo forbidden-recompression >&2; exit 92; }}
wsq_restart_emulationstation_deferred() {{ :; }}; wsq_post_build_menu() {{ :; }}
wsq_resume_build
"""
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('forbidden-recompression', result.stderr)
        self.assertEqual(self.archive.read_bytes(), b'new archive')
        self.assertFalse(self.prefix.exists())
        self.assertFalse((self.base / 'state/wsquashfs-builder.json').exists())

    def test_cleanup_can_finish_when_prefix_was_already_removed_before_session_closed(self):
        self.test_cleanup_retry_does_not_recompress_committed_archive(source_already_gone=True)

    def test_ready_update_can_resume_after_original_archive_was_deleted(self):
        self.test_shell_compression_failure_can_resume_without_touching_original_saves(deleted_original=True)

    def test_deleted_original_is_recreated_with_saves_and_without_archive_backup(self, keep_backup=True):
        self.legacy_prepare()
        self.archive.unlink()
        staged = self.base / 'validated.wsquashfs'; staged.write_bytes(b'validated new archive')
        prepared = self.saves / 'validated'; prepared.mkdir(); (prepared / 'slot').write_text('new save')
        result = update.commit(self.manifest, staged, prepared, keep_archive_backup=keep_backup)
        self.assertEqual(result, '')
        self.assertEqual(self.archive.read_bytes(), b'validated new archive')
        self.assertEqual((self.original_save / 'slot').read_text(), 'new save')
        data = json.loads(self.manifest.read_text())
        self.assertTrue(data['committed'])
        self.assertEqual(data['archive_backup'], '')
        self.assertEqual((Path(data['save_backup']) / 'slot').read_text(), 'original')
        self.assertFalse(staged.exists())
        self.assertFalse(list(self.base.glob('Game.backup-*.wsquashfs')))

    def test_deleted_original_is_recreated_in_direct_replacement_mode(self):
        self.test_deleted_original_is_recreated_with_saves_and_without_archive_backup(keep_backup=False)

    def test_deleted_original_reappearing_during_commit_is_not_overwritten(self):
        self.legacy_prepare(); self.archive.unlink()
        staged = self.base / 'validated.wsquashfs'; staged.write_bytes(b'validated')
        prepared = self.saves / 'validated'; prepared.mkdir(); (prepared / 'slot').write_text('new save')
        def competing_archive(source, target):
            Path(target).write_bytes(b'concurrent archive')
            raise FileExistsError('destination appeared during commit')
        with patch.object(update.os, 'link', side_effect=competing_archive):
            with self.assertRaises(FileExistsError): update.commit(self.manifest, staged, prepared)
        self.assertEqual(self.archive.read_bytes(), b'concurrent archive')
        self.assertEqual((self.original_save / 'slot').read_text(), 'original')
        self.assertEqual((prepared / 'slot').read_text(), 'new save')
        self.assertTrue(staged.exists())
        self.assertFalse(json.loads(self.manifest.read_text()).get('committed', False))

    def test_broken_archive_symlink_is_not_treated_as_a_deleted_original(self):
        self.legacy_prepare(); self.archive.unlink()
        self.archive.symlink_to(self.base / 'missing-target')
        staged = self.base / 'validated.wsquashfs'; staged.write_bytes(b'validated')
        with self.assertRaisesRegex(ValueError, 'changed'):
            update.commit(self.manifest, staged)
        self.assertTrue(self.archive.is_symlink())
        self.assertTrue(staged.exists())

    def test_update_final_menu_back_revisits_existing_save_rules_before_preparing_data(self):
        self.test_shell_compression_failure_can_resume_without_touching_original_saves(navigate_back=1)

    def test_update_final_menu_back_button_revisits_existing_save_rules(self):
        self.test_shell_compression_failure_can_resume_without_touching_original_saves(navigate_back=2)

    def test_prepared_update_back_reuses_existing_save_copy_without_repeating_transfers(self):
        self.test_shell_compression_failure_can_resume_without_touching_original_saves(navigate_back=3)

    def test_restoring_existing_rules_after_changing_location_keeps_test_data(self):
        test_save = self.legacy_prepare()
        (test_save/'slot').write_text('tested progression')
        update.rewrite_save_rules(self.prefix, 'drive_c/game/Other', 'slot.sav')
        helper = Path(__file__).resolve().parents[1]/'toolbox/helpers/wsquashfs_update.py'
        result = subprocess.run([sys.executable, str(helper),
                                 'restore-save-rules', str(self.manifest)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        values = update.directives(self.prefix)[1]
        self.assertEqual(values.get('SAVEDIR'), 'drive_c/users/root/Saved')
        self.assertFalse(values.get('SAVEFILES'))
        self.assertEqual((test_save/'slot').read_text(), 'tested progression')
        self.assertEqual((self.original_save/'slot').read_text(), 'original')

    @unittest.skipUnless(shutil.which('mksquashfs') and shutil.which('unsquashfs'), 'SquashFS tools unavailable')
    def test_real_archive_round_trip_and_corruption_refusal(self):
        def run(*args):
            subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.archive.unlink()
        run('mksquashfs', str(self.prefix), str(self.archive), '-noappend', '-processors', '1')
        test_save = self.prepare()
        update.write_autorun(self.prefix, 'drive_c/game/new.exe')
        update.finish_game(self.manifest)
        staged = self.base / 'new.wsquashfs'
        run('mksquashfs', str(self.prefix), str(staged), '-noappend', '-processors', '1')
        log = self.base / 'integrity.log'; cancel = self.base / 'cancel'
        self.assertEqual(integrity.check(staged, 'full', log, cancel), 0)
        backup = update.commit(self.manifest, staged)
        extracted = self.base / 'extracted'
        run('unsquashfs', '-no-xattrs', '-d', str(extracted), str(self.archive))
        self.assertEqual((extracted / 'drive_c/game/new.exe').read_bytes(), b'new')
        self.assertIn('CMD="new.exe" --launch', (extracted / 'autorun.cmd').read_text())
        old = self.base / 'old'
        run('unsquashfs', '-no-xattrs', '-d', str(old), str(backup))
        self.assertEqual((old / 'drive_c/game/old.exe').read_bytes(), b'old')
        corrupt = self.base / 'corrupt.wsquashfs'
        corrupt.write_bytes(self.archive.read_bytes()[:96])
        self.assertNotEqual(integrity.check(corrupt, 'full', log, cancel), 0)

    def test_default_launch_preserves_custom_batch_wrapper(self):
        (self.prefix / 'autorun.cmd').write_text('DIR=drive_c/game\nCMD="start.bat" --flag\n')
        (self.game / 'start.bat').write_text('new.exe\n')
        self.prepare()
        self.assertEqual(update.launch_executable(self.prefix), 'drive_c/game/start.bat')
        self.assertEqual((self.game / 'start.bat').read_text(), 'new.exe\n')

    def test_custom_save_link_is_restored_and_committed_to_its_original_name(self):
        (self.prefix / 'autorun.cmd').write_text('DIR=drive_c/game\nCMD="old.exe"\n')
        custom = self.saves / 'NameFromStartBat'; custom.mkdir()
        (custom / 'slot').write_text('custom original')
        link = self.game / 'saves'; link.symlink_to(custom)
        test_save = self.prepare()
        self.assertFalse(test_save.exists())
        self.assertEqual(os.readlink(link), str(custom))
        (link / 'slot').write_text('custom tested')
        self.assertEqual((custom / 'slot').read_text(), 'custom tested')
        update.stage_legacy(self.manifest)
        update.restore_legacy(self.prefix, self.manifest)
        self.assertEqual(os.readlink(link), str(custom))
        staged = self.base / 'new.wsquashfs'; staged.write_bytes(b'new archive')
        update.commit(self.manifest, staged)
        self.assertEqual((custom / 'slot').read_text(), 'custom tested')
        self.assertEqual((self.original_save / 'slot').read_text(), 'original')
        backups = update.manage_save_backups(self.manifest)
        custom_backup = next(path for path in backups if path.name.startswith('NameFromStartBat.backup-'))
        self.assertEqual((custom_backup / 'slot').read_text(), 'custom original')
        update.manage_save_backups(self.manifest, remove=True)
        self.assertFalse(custom_backup.exists())
        self.assertEqual(os.readlink(link), str(custom))
        self.assertEqual((custom / 'slot').read_text(), 'custom tested')

    def test_root_link_and_batch_paths_are_preserved(self):
        (self.prefix / 'autorun.cmd').write_text('DIR=drive_c/game\nCMD="start.bat"\n')
        custom = self.saves / 'GameCreatedName'; custom.mkdir()
        (custom / 'slot').write_text('old progress')
        unrelated = self.saves / 'UnrelatedGame'; unrelated.mkdir()
        (unrelated / 'huge').write_text('unrelated')
        batch = f'mkdir "{self.saves}/GameCreatedName"\nnew.exe\n'
        (self.game / 'start.bat').write_text(batch)
        link = self.game / 'shared'; link.symlink_to(self.saves)
        test_save = self.prepare()
        shared = self.saves
        self.assertEqual(link.resolve(), shared)
        self.assertEqual((shared / 'GameCreatedName/slot').read_text(), 'old progress')
        self.assertTrue((shared / 'UnrelatedGame').exists())
        self.assertFalse((test_save / '.legacy-shared').exists())
        self.assertIn(str(shared), (self.game / 'start.bat').read_text())
        subprocess.run([sys.executable, update.__file__, 'backup-shared-save', str(self.manifest),
                        str(custom)], check=True, capture_output=True, text=True)
        backup = next(shared.glob('GameCreatedName.backup-*'))
        self.assertFalse(list(shared.glob('UnrelatedGame.backup-*')))
        (shared / 'GameCreatedName/slot').write_text('new progress')
        self.assertEqual((backup / 'slot').read_text(), 'old progress')
        (shared / 'EngineCreatedName').mkdir()
        (shared / 'EngineCreatedName/new').write_text('saved by game')
        update.stage_legacy(self.manifest); update.restore_legacy(self.prefix, self.manifest)
        self.assertEqual((self.game / 'start.bat').read_text(), batch)
        self.assertEqual(os.readlink(link), str(self.saves))
        staged = self.base / 'new.wsquashfs'; staged.write_bytes(b'new archive')
        update.commit(self.manifest, staged)
        self.assertEqual((custom / 'slot').read_text(), 'new progress')
        self.assertEqual((self.saves / 'EngineCreatedName/new').read_text(), 'saved by game')
        self.assertEqual((unrelated / 'huge').read_text(), 'unrelated')
        update.manage_save_backups(self.manifest, remove=True)
        self.assertFalse(backup.exists())
        self.assertEqual((custom / 'slot').read_text(), 'new progress')

    def test_mixed_savedir_and_custom_links_keep_their_separate_rules(self):
        standard = self.prefix / 'drive_c/users/root/Saved'
        standard.parent.mkdir(parents=True); standard.symlink_to(self.original_save)
        custom = self.saves / 'CustomOther'; custom.mkdir(); (custom / 'slot').write_text('custom')
        extra = self.game / 'extra'; extra.symlink_to(custom)
        test_save = self.prepare()
        update.stage_legacy(self.manifest)
        update.detach_saves(self.prefix, test_save)
        update.restore_legacy(self.prefix, self.manifest, 'custom')
        self.assertEqual(os.readlink(standard), str(self.original_save))
        self.assertEqual(os.readlink(extra), str(custom))

    def test_existing_executable_resolution(self):
        (self.game / 'Game Title.exe').write_text('exe')
        (self.prefix / 'autorun.cmd').write_text('DIR=C:\\game\nCMD=Game Title.exe -windowed\n')
        self.assertEqual(update.launch_executable(self.prefix), 'drive_c/game/Game Title.exe')
        update.write_autorun(self.prefix, 'drive_c/game/Game Title.exe')
        self.assertIn('CMD="Game Title.exe" -windowed', (self.prefix / 'autorun.cmd').read_text())
        (self.prefix / 'autorun.cmd').write_text('DIR=drive_c/game\nCMD="missing.exe"\n')
        self.assertEqual(update.launch_executable(self.prefix), '')

    def test_named_game_directory_and_mario_batch_layout(self):
        name = 'Super Mario Bros Remastered'
        game = self.prefix / 'drive_c' / name
        self.game.rename(game); self.game = game
        (self.prefix / 'autorun.cmd').write_text(f'DIR=drive_c/{name}\nCMD=start.bat\n')
        batch = f'@echo off\nmkdir "z:{str(self.saves).replace(chr(47), chr(92))}\\{name}"\nstart /wait "" ".\\SMB1R.exe"'
        (game / 'start.bat').write_text(batch)
        save = self.saves / name; save.mkdir(); (save / 'slot').write_text('progress')
        link = self.prefix / 'drive_c/users/root/AppData/Roaming/SMB1R'
        link.parent.mkdir(parents=True); link.symlink_to(save)
        (self.source / 'SMB1R.exe').write_text('new mario executable')
        test_save = self.prepare()
        self.assertEqual(update.game_directory(self.prefix), game)
        self.assertEqual(update.launch_executable(self.prefix), f'drive_c/{name}/start.bat')
        self.assertTrue((game / 'SMB1R.exe').exists())
        self.assertFalse(test_save.exists())
        self.assertEqual((game / 'start.bat').read_text(), batch)
        update.stage_legacy(self.manifest); update.restore_legacy(self.prefix, self.manifest)
        self.assertEqual((game / 'start.bat').read_text(), batch)
        self.assertEqual(os.readlink(link), str(save))

    def test_cat_quest_named_directory_and_two_root_links(self):
        game = self.prefix / 'drive_c/Cat Quest'
        self.game.rename(game); self.game = game
        (self.prefix / 'autorun.cmd').write_text('DIR=drive_c/Cat Quest\nCMD="Cat Quest.exe"\n')
        (self.source / 'Cat Quest.exe').write_text('updated cat quest')
        links = []
        for user in ('root', 'steamuser'):
            link = self.prefix / f'drive_c/users/{user}/AppData/LocalLow/The Gentlebros Pte_ Ltd_'
            link.parent.mkdir(parents=True); link.symlink_to(self.saves); links.append(link)
        test_save = self.prepare(); shared = self.saves
        self.assertEqual(update.game_directory(self.prefix), game)
        self.assertEqual(update.launch_executable(self.prefix), 'drive_c/Cat Quest/Cat Quest.exe')
        for link in links: self.assertEqual(link.resolve(), shared)
        (shared / 'Cat Quest').mkdir(); (shared / 'Cat Quest/slot').write_text('saved by game')
        update.stage_legacy(self.manifest); update.restore_legacy(self.prefix, self.manifest)
        for link in links: self.assertEqual(os.readlink(link), str(self.saves))
        staged = self.base / 'new.wsquashfs'; staged.write_bytes(b'new archive')
        update.commit(self.manifest, staged)
        self.assertEqual((self.saves / 'Cat Quest/slot').read_text(), 'saved by game')

    def test_test_save_cleanup_requires_commit_and_preserves_originals(self):
        test_save = self.legacy_prepare()
        with self.assertRaises(ValueError): update.cleanup_test_saves(self.manifest)
        self.assertTrue(test_save.exists())
        data = json.loads(self.manifest.read_text()); data['committed'] = True
        self.manifest.write_text(json.dumps(data))
        outside = self.base / 'outside'; outside.mkdir()
        (outside / 'keep').write_text('keep')
        (test_save / 'external').symlink_to(outside)
        update.cleanup_test_saves(self.manifest)
        update.cleanup_test_saves(self.manifest)
        self.assertFalse(test_save.exists())
        self.assertEqual((outside / 'keep').read_text(), 'keep')
        self.assertEqual((self.original_save / 'slot').read_text(), 'original')
        data['test_save'] = str(self.original_save)
        self.manifest.write_text(json.dumps(data))
        with self.assertRaises(ValueError): update.cleanup_test_saves(self.manifest)

    def test_runtime_bottle_cleanup_removes_all_matches_without_following_symlinks(self):
        root = self.base / 'wine-bottles'
        first = root / 'Vanilla-11.5' / (self.archive.name + '.wine')
        second = root / 'wine-tkg' / (self.archive.name.upper() + '.WINE')
        unrelated = root / 'Vanilla-11.5' / 'Other Game.wsquashfs.wine'
        outside = self.base / 'outside-save'
        first.mkdir(parents=True)
        second.mkdir(parents=True)
        unrelated.mkdir(parents=True)
        outside.mkdir()
        (outside / 'slot').write_text('keep')
        (first / 'savedir-link').symlink_to(outside, target_is_directory=True)
        linked_bottle = root / 'alternate-runner' / (self.archive.name + '.wine')
        linked_bottle.parent.mkdir()
        linked_bottle.symlink_to(outside, target_is_directory=True)

        removed = update.cleanup_runtime_bottles(root, self.archive.name)

        self.assertEqual(len(removed), 3)
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())
        self.assertFalse(linked_bottle.exists())
        self.assertTrue(unrelated.is_dir())
        self.assertEqual((outside / 'slot').read_text(), 'keep')

    def test_runtime_bottle_cleanup_rejects_paths_and_symlink_roots(self):
        root = self.base / 'wine-bottles'
        root.mkdir()
        with self.assertRaises(ValueError):
            update.cleanup_runtime_bottles(root, '../Game.wsquashfs')
        linked_root = self.base / 'linked-bottles'
        linked_root.symlink_to(root, target_is_directory=True)
        with self.assertRaises(ValueError):
            update.cleanup_runtime_bottles(linked_root, self.archive.name)

    def test_update_cleans_runtime_bottles_only_after_archive_commit(self):
        root = Path(__file__).resolve().parents[1]
        update_module = (root / 'toolbox/modules/wsquashfs-update.sh').read_text()
        commit_position = update_module.index('python3 "$WSQ_UPDATE_HELPER" commit')
        cleanup_position = update_module.index('cleanup-bottles')
        state_cleanup_position = update_module.index('rm -f -- "$snapshot" "$WSQ_STATE_FILE"')
        self.assertLess(commit_position, cleanup_position)
        self.assertLess(cleanup_position, state_cleanup_position)
        self.assertIn('$(basename "$archive")', update_module[cleanup_position:cleanup_position + 180])

    def test_deleted_prefix_can_be_discarded_before_new_update(self):
        root = Path(__file__).resolve().parents[1]
        state = self.base / 'state'; state.mkdir()
        pending = state / 'wsquashfs-builder.json'
        pending.write_text(json.dumps({'prefix': str(self.base / 'deleted.wine'),
                                      'snapshot': str(self.base / 'snapshot.json')}))
        q = shlex.quote
        script = f"""
WT_ROOT={q(str(root / 'toolbox'))}; WT_HOME={q(str(self.base))}
source "$WT_ROOT/modules/wsquashfs.sh"
i18n() {{ printf '%s' "$1"; }}
msgbox() {{ :; }}
menu_select() {{ printf '%s' "${{CHOICE:-abandon}}"; }}
wsq_pending_guard
"""
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(pending.exists())
        self.assertEqual(self.archive.read_bytes(), b'old archive')
        self.assertEqual((self.original_save / 'slot').read_text(), 'original')
        pending.write_text('{broken json')
        result = subprocess.run(['bash', '-c', 'CHOICE=cancel; ' + script.replace('wsq_pending_guard', 'wsq_resume_build')],
                                capture_output=True, text=True)
        self.assertFalse(pending.exists())

    def test_partial_update_is_named_and_can_be_abandoned_without_deleting_files(self):
        root = Path(__file__).resolve().parents[1]
        state = self.base / 'state'; state.mkdir()
        pending = state / 'wsquashfs-builder.json'
        work = self.base / 'Game.partial.wine'; work.mkdir()
        archive = self.base / 'Game.wsquashfs'; archive.write_bytes(b'archive')
        log = self.base / 'update.log'; log.write_text('failed')
        pending.write_text(json.dumps({
            'mode': 'update', 'phase': 'extracting', 'game_name': 'Game',
            'prefix': str(work), 'snapshot': str(state / 'not-created.json'),
            'archive': str(archive), 'metadata': str(state / 'metadata.json'),
            'update_log': str(log),
        }))
        capture = self.base / 'menu.txt'
        q = shlex.quote
        script = f"""
WT_ROOT={q(str(root / 'toolbox'))}; WT_HOME={q(str(self.base))}
CAPTURE={q(str(capture))}
source "$WT_ROOT/modules/wsquashfs.sh"
i18n() {{
    local key="$1"; shift
    case "$key" in
        wsq_pending_summary) printf 'summary: %s|%s|%s|%s|%s|%s' "$@" ;;
        wsq_pending_stage_extracting) printf extracting ;;
        *) printf '%s' "$key" ;;
    esac
}}
menu_select() {{ printf '%s\\n' "$@" > "$CAPTURE"; printf abandon; }}
msgbox() {{ :; }}
wsq_pending_guard
"""
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        prompt = capture.read_text()
        for expected in ('Game', 'extracting', str(work), str(archive), str(log)):
            self.assertIn(expected, prompt)
        self.assertIn('wsq_pending_abandon', prompt)
        self.assertFalse(pending.exists())
        self.assertTrue(work.is_dir())
        self.assertEqual(archive.read_bytes(), b'archive')
        self.assertEqual(log.read_text(), 'failed')
        self.assertEqual((self.original_save / 'slot').read_text(), 'original')

    def test_orphaned_preparation_artifacts_are_named_and_preserved(self):
        root = Path(__file__).resolve().parents[1]
        backup = self.game.with_name(self.game.name + '.bak')
        backup.mkdir()
        embedded = self.prefix / '.uwt-update-embedded-save'
        embedded.mkdir()
        capture = self.base / 'orphan-menu.txt'
        q = shlex.quote
        script = f"""
WT_ROOT={q(str(root / 'toolbox'))}; WT_HOME={q(str(self.base))}
CAPTURE={q(str(capture))}
source "$WT_ROOT/modules/wsquashfs.sh"
WSQ_WINDOWS_DIR={q(str(self.base))}
i18n() {{ local key="$1"; shift; printf '%s\\n' "$key" "$@"; }}
menu_select() {{ printf '%s\\n' "$@" > "$CAPTURE"; printf back; }}
wsq_pending_guard
"""
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        prompt = capture.read_text()
        self.assertIn(str(backup), prompt)
        self.assertIn(str(embedded), prompt)
        self.assertTrue(backup.is_dir())
        self.assertTrue(embedded.is_dir())

    def test_update_source_menu_filters_media_and_keeps_browse(self):
        root = Path(__file__).resolve().parents[1]
        roms = self.base / 'roms'; roms.mkdir()
        for name in ('Plain Game', '.hidden', 'images', 'media', 'videos'):
            (roms / name).mkdir()
        (roms / 'alias').symlink_to(roms / 'Plain Game')
        q = shlex.quote
        setup = f"""
WT_ROOT={q(str(root / 'toolbox'))}; WT_HOME={q(str(self.base))}
source "$WT_ROOT/modules/wsquashfs.sh"
WSQ_WINDOWS_DIR={q(str(roms))}
i18n() {{ printf '%s' "$1"; }}
menu_select() {{ printf '%s\\n' "$@" >&2; printf '1'; }}
wsq_update_select_source
"""
        result = subprocess.run(['bash', '-c', setup], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), str(roms / 'alias'))
        self.assertIn('Plain Game', result.stderr)
        self.assertIn('browse', result.stderr)
        for hidden in ('.hidden', 'images', 'media', 'videos'):
            self.assertNotIn(hidden, result.stderr)
        prefix = roms / 'A prefix.wine'
        (prefix / 'drive_c/Named Game').mkdir(parents=True)
        (prefix / 'system.reg').write_text('registry')
        (prefix / 'autorun.cmd').write_text('DIR=drive_c/Named Game\nCMD=play.exe\n')
        result = subprocess.run(['bash', '-c', setup], capture_output=True, text=True)
        self.assertEqual(result.stdout.strip(), str(prefix / 'drive_c/Named Game'))
        browse = setup.replace("printf '1';", "printf 'browse';")
        # Force the text fallback to avoid relying on an installed desktop picker.
        fallback = 'command() { [ "$*" != "-v yad" ] && builtin command "$@"; }\n'
        fallback += "input_text() { printf '%s' " + q(str(self.source)) + "; }\nwsq_update_select_source\n"
        browse = browse.replace('wsq_update_select_source\n', fallback)
        result = subprocess.run(['bash', '-c', browse], capture_output=True, text=True)
        self.assertEqual(result.stdout.strip(), str(self.source), result.stderr)

    def test_archive_priority_keeps_exact_matching_when_available(self):
        roms = self.base / 'priority'; roms.mkdir()
        names = ['Alpha.wsquashfs', 'Bravo.wsquashfs', 'Charlie.wsquashfs', 'Delta.wsquashfs', 'Images.wsquashfs']
        for name in names: (roms / name).write_bytes(b'not opened')
        for name in ('bravo.wine', 'CHARLIE.pc', 'Delta Deluxe', 'images', '.Alpha'):
            (roms / name).mkdir()
        with patch.object(update.os, 'walk', side_effect=AssertionError('must not recurse')):
            rows = update.update_listing(roms, 'archives')
        self.assertEqual([Path(path).name for path, _ in rows], ['Bravo.wsquashfs', 'Charlie.wsquashfs', 'Delta.wsquashfs', 'Alpha.wsquashfs', 'Images.wsquashfs'])
        self.assertEqual([matched for _, matched in rows], [True, True, True, False, False])
        self.assertEqual(len(rows), len(names))
        sources = update.update_listing(roms, 'sources', 'Charlie.wsquashfs')
        self.assertEqual(Path(sources[0][0]).name, 'CHARLIE.pc')
        self.assertTrue(sources[0][1])
        self.assertNotIn('images', [Path(path).name for path, _ in sources])

    def test_matching_ignores_trailing_tags_but_keeps_edition_names(self):
        roms = self.base / 'tags'; roms.mkdir()
        archive = roms / 'Horizon Zero Dawn Remastered[Wine-9.17][Hidraw].wsquashfs'
        archive.write_bytes(b'no archive inspection')
        matching = roms / 'Horizon Zero Dawn Remastered'; matching.mkdir()
        other = roms / 'Horizon Zero Dawn'; other.mkdir()
        rows = update.update_listing(roms, 'archives')
        self.assertEqual(rows, [(str(archive), True)])
        sources = update.update_listing(roms, 'sources', archive.name)
        self.assertEqual(sources[0], (str(matching), True))
        self.assertEqual(sources[1], (str(other), False))
        self.assertEqual(update.game_name('Game [GE-Proton-11-7][Hidraw].wine'), 'game')
        self.assertNotEqual(update.game_name('Game Definitive Edition.wsquashfs'), update.game_name('Game'))
        self.assertNotEqual(update.game_name('Game 2[Wine-9.17].wsquashfs'), update.game_name('Game'))

    def test_first_word_suggestions_handle_versions_tags_and_case_without_prefix_matches(self):
        roms = self.base / 'suggestions'; roms.mkdir()
        for name in ('Game.wsquashfs', 'Game 2[Wine].wsquashfs', 'Gameplay.wsquashfs',
                     'Other.wsquashfs', '[Wine].wsquashfs'):
            (roms / name).write_bytes(b'no archive inspection')
        for name in ('gAME Deluxe Build 123', 'Game', 'Gameplay Extra', '.Game Hidden', 'images'):
            (roms / name).mkdir()
        rows = update.update_listing(roms, 'archives')
        self.assertEqual([Path(path).name for path, matched in rows if matched],
                         ['Game.wsquashfs', 'Game 2[Wine].wsquashfs', 'Gameplay.wsquashfs'])
        sources = update.update_listing(roms, 'sources', 'Game 2[Wine].wsquashfs')
        self.assertEqual([Path(path).name for path, matched in sources if matched],
                         ['Game', 'gAME Deluxe Build 123'])
        exact_sources = update.update_listing(roms, 'sources', 'Game[Wine].wsquashfs')
        self.assertEqual([Path(path).name for path, matched in exact_sources if matched], ['Game'])
        (roms / 'Game').rmdir()
        fallback_archives = update.update_listing(roms, 'archives')
        self.assertEqual([Path(path).name for path, matched in fallback_archives if matched],
                         ['Game 2[Wine].wsquashfs', 'Game.wsquashfs', 'Gameplay.wsquashfs'])
        self.assertFalse(any(matched for _, matched in update.update_listing(roms, 'sources')))

    def test_unrelated_exact_match_does_not_disable_other_game_suggestions(self):
        roms = self.base / 'mixed-matches'; roms.mkdir()
        for name in ('UnJeu.wsquashfs', 'Ravenswatch.wsquashfs',
                     'Little Nightmares III.wsquashfs', 'UnJeu 2.wsquashfs',
                     'Ravenswatching.wsquashfs'):
            (roms / name).write_bytes(b'no archive inspection')
        for name in ('UnJeu', 'Ravenswatch Kintaro', 'Little Nightmares III The Shores'):
            (roms / name).mkdir()
        for kind in ('archives', 'bases'):
            with self.subTest(kind=kind):
                rows = update.update_listing(roms, kind)
                self.assertEqual([Path(path).name for path, matched in rows if matched],
                                 ['UnJeu.wsquashfs', 'Little Nightmares III.wsquashfs',
                                  'Ravenswatch.wsquashfs'])
        for archive, folder in (
                ('Ravenswatch.wsquashfs', 'Ravenswatch Kintaro'),
                ('Little Nightmares III.wsquashfs', 'Little Nightmares III The Shores')):
            with self.subTest(archive=archive):
                rows = update.update_listing(roms, 'sources', archive)
                self.assertEqual([Path(path).name for path, matched in rows if matched], [folder])
        (roms / 'Ravenswatch').mkdir()
        rows = update.update_listing(roms, 'sources', 'Ravenswatch.wsquashfs')
        self.assertEqual([Path(path).name for path, matched in rows if matched], ['Ravenswatch'])

    def test_suggestions_prefer_longest_shared_word_prefix(self):
        roms = self.base / 'similarity'; roms.mkdir()
        for name in ('Little Misfortune', 'Little Nightmares', 'Little Nightmares II',
                     'Little Nightmares III', 'Littleness', 'Exact'):
            (roms / (name + '.wsquashfs')).write_bytes(b'no archive inspection')
        (roms / 'Little Nightmares III The Shores').mkdir()
        (roms / 'Exact').mkdir()
        for kind in ('archives', 'bases'):
            with self.subTest(kind=kind):
                rows = update.update_listing(roms, kind)
                self.assertEqual([Path(path).name for path, matched in rows if matched],
                                 ['Exact.wsquashfs', 'Little Nightmares III.wsquashfs',
                                  'Little Nightmares II.wsquashfs', 'Little Nightmares.wsquashfs',
                                  'Little Misfortune.wsquashfs'])
        for name in ('little NIGHTMARES iii Extra', 'Little Misfortune Update',
                     'Little Nightmares II Update'):
            (roms / name).mkdir()
        rows = update.update_listing(roms, 'sources', 'Little Nightmares III[Wine].wsquashfs')
        self.assertEqual([Path(path).name for path, matched in rows if matched],
                         ['little NIGHTMARES iii Extra', 'Little Nightmares III The Shores',
                          'Little Nightmares II Update', 'Little Misfortune Update'])
        (roms / 'Little Nightmares III').mkdir()
        rows = update.update_listing(roms, 'sources', 'Little Nightmares III.wsquashfs')
        self.assertEqual([Path(path).name for path, matched in rows if matched], ['Little Nightmares III'])

    def test_update_moves_game_without_copying_and_retains_bak_until_validation(self):
        inode = (self.source / 'new.exe').stat().st_ino
        (self.game / 'start.bat').write_text('original launcher')
        (self.source / 'start.bat').write_text('incoming launcher')
        custom = self.saves / 'Custom'; custom.mkdir()
        link = self.game / 'saves'; link.symlink_to(custom)
        self.prepare()
        backup = self.game.with_name('game.bak')
        self.assertTrue((backup / 'old.exe').exists())
        self.assertEqual((backup / 'start.bat').read_text(), 'original launcher')
        self.assertEqual(os.readlink(backup / 'saves'), str(custom))
        self.assertFalse(self.source.exists())
        self.assertEqual((self.game / 'new.exe').stat().st_ino, inode)
        self.assertEqual((self.game / 'start.bat').read_text(), 'original launcher')
        self.assertTrue((self.game / 'saves').is_symlink())
        update.finish_game(self.manifest)
        self.assertFalse(backup.exists())
        self.assertTrue((self.game / 'new.exe').exists())
        update.finish_game(self.manifest)  # Resume is idempotent.

    def test_failed_move_restores_old_game_and_does_not_copy_source(self):
        import errno
        original = Path.rename
        def rename(path, target):
            if path == self.source:
                raise OSError(errno.EXDEV, 'different filesystem')
            return original(path, target)
        with patch.object(Path, 'rename', rename):
            with self.assertRaises(OSError): self.prepare()
        self.assertEqual((self.game / 'old.exe').read_bytes(), b'old')
        self.assertEqual((self.source / 'new.exe').read_bytes(), b'new')
        self.assertFalse(self.game.with_name('game.bak').exists())
        self.assertEqual(self.archive.read_bytes(), b'old archive')

    def test_exdev_dispatches_to_physical_mergerfs_move_and_retains_old_game(self):
        import errno
        original = Path.rename
        def rename(path, target):
            if path == self.source:
                raise OSError(errno.EXDEV, 'mergerfs rename restriction')
            return original(path, target)
        def physical(source, target, record):
            record([dict(source=str(source), destination=str(target), moved=False)])
            original(source, target)
            record([dict(source=str(source), destination=str(target), moved=True)])
        inode = (self.source / 'new.exe').stat().st_ino
        with patch.object(Path, 'rename', rename), patch.object(update, 'rename_in_branches', side_effect=physical) as fallback:
            self.prepare()
        fallback.assert_called_once()
        self.assertEqual((self.game / 'new.exe').stat().st_ino, inode)
        self.assertTrue((self.game.with_name('game.bak') / 'old.exe').exists())
        self.assertTrue(json.loads(self.manifest.read_text())['physical_moves'][0]['moved'])
        self.assertEqual(self.archive.read_bytes(), b'old archive')

    def test_incomplete_physical_rollback_does_not_restore_old_game_over_new_parts(self):
        import errno
        original = Path.rename
        def rename(path, target):
            if path == self.source: raise OSError(errno.EXDEV, 'mergerfs')
            return original(path, target)
        def partial(source, target, record):
            target.mkdir(); (target / 'partial').write_text('new part')
            raise update.MoveRecoveryRequired('retain backup')
        with patch.object(Path, 'rename', rename), patch.object(update, 'rename_in_branches', side_effect=partial):
            with self.assertRaises(update.MoveRecoveryRequired): self.prepare()
        self.assertEqual((self.game / 'partial').read_text(), 'new part')
        self.assertTrue((self.game.with_name('game.bak') / 'old.exe').exists())
        self.assertTrue((self.source / 'new.exe').exists())
        self.assertEqual(self.archive.read_bytes(), b'old archive')

    def test_reused_prefix_preserves_old_game_and_archive_without_extraction(self):
        (self.prefix / 'system.reg').write_text('existing registry')
        update.prepare(self.prefix, self.source, self.archive, self.saves, self.manifest, reuse_prefix=True)
        self.assertEqual((self.prefix / 'system.reg').read_text(), 'existing registry')
        self.assertTrue((self.game.with_name('game.bak') / 'old.exe').exists())
        self.assertTrue((self.game / 'new.exe').exists())
        self.assertEqual(self.archive.read_bytes(), b'old archive')
        self.assertTrue(json.loads(self.manifest.read_text())['reuse_prefix'])

    def test_reused_prefix_can_create_a_missing_archive(self):
        (self.prefix / 'system.reg').write_text('registry')
        self.archive.unlink()
        update.prepare(self.prefix, self.source, self.archive, self.saves, self.manifest, reuse_prefix=True)
        self.assertIsNone(json.loads(self.manifest.read_text())['archive_signature'])
        staged = self.base / 'validated.wsquashfs'; staged.write_bytes(b'new archive')
        result = update.commit(self.manifest, staged)
        self.assertEqual(result, '')
        self.assertEqual(self.archive.read_bytes(), b'new archive')
        self.assertFalse(staged.exists())
        self.assertTrue(json.loads(self.manifest.read_text())['committed'])

    def test_new_archive_created_by_another_process_is_never_overwritten(self):
        (self.prefix / 'system.reg').write_text('registry')
        self.archive.unlink()
        update.prepare(self.prefix, self.source, self.archive, self.saves, self.manifest, reuse_prefix=True)
        staged = self.base / 'validated.wsquashfs'; staged.write_bytes(b'validated')
        self.archive.write_bytes(b'appeared later')
        with self.assertRaisesRegex(ValueError, 'appeared'):
            update.commit(self.manifest, staged)
        self.assertEqual(self.archive.read_bytes(), b'appeared later')
        self.assertTrue(staged.exists())

    def test_new_archive_creation_race_preserves_other_archive_and_rolls_back_saves(self):
        (self.prefix / 'system.reg').write_text('registry')
        self.archive.unlink()
        update.prepare(self.prefix, self.source, self.archive, self.saves, self.manifest, reuse_prefix=True)
        data = json.loads(self.manifest.read_text())
        data.pop('preserve_save_links', None)
        update.save_json(self.manifest, data)
        staged = self.base / 'validated.wsquashfs'; staged.write_bytes(b'validated')
        prepared = self.saves / 'prepared'; prepared.mkdir(); (prepared / 'slot').write_text('updated save')
        def create_competing_archive(src, dst):
            Path(dst).write_bytes(b'concurrent archive')
            raise FileExistsError('destination was created during commit')
        with patch.object(update.os, 'link', side_effect=create_competing_archive):
            with self.assertRaises(FileExistsError): update.commit(self.manifest, staged, prepared)
        self.assertEqual(self.archive.read_bytes(), b'concurrent archive')
        self.assertEqual((self.original_save / 'slot').read_text(), 'original')
        self.assertEqual((prepared / 'slot').read_text(), 'updated save')
        self.assertTrue(staged.exists())

    def test_reuse_requires_a_real_prefix_and_is_not_implicitly_enabled(self):
        with self.assertRaisesRegex(ValueError, 'system.reg'):
            update.prepare(self.prefix, self.source, self.archive, self.saves, self.manifest, reuse_prefix=True)
        self.assertTrue((self.source / 'new.exe').exists())
        self.assertTrue((self.game / 'old.exe').exists())
        self.archive.unlink()
        with self.assertRaisesRegex(ValueError, 'regular file'):
            self.prepare()

    def test_base_list_includes_valid_wine_prefix_and_excludes_it_from_source_matches(self):
        (self.prefix / 'system.reg').write_text('registry')
        invalid = self.base / 'Invalid.wine'; invalid.mkdir()
        alias = self.base / 'Alias.wine'; alias.symlink_to(self.prefix, target_is_directory=True)
        bases = [Path(path) for path, _ in update.update_listing(self.base, 'bases')]
        self.assertIn(self.prefix, bases)
        self.assertIn(self.archive, bases)
        self.assertNotIn(invalid, bases)
        self.assertNotIn(alias, bases)
        sources = [Path(path) for path, _ in update.update_listing(
            self.base, 'sources', self.archive.name, str(self.prefix))]
        self.assertNotIn(self.prefix, sources)
        self.assertIn(self.source, sources)

    def test_direct_archive_replacement_does_not_create_an_archive_backup(self):
        self.legacy_prepare()
        staged = self.base / 'new.wsquashfs'; staged.write_bytes(b'updated archive')
        with patch.object(update.os, 'link', side_effect=AssertionError('no archive backup in direct mode')):
            result = update.commit(self.manifest, staged, keep_archive_backup=False)
        self.assertEqual(result, '')
        self.assertEqual(self.archive.read_bytes(), b'updated archive')
        self.assertEqual(list(self.base.glob('Game.backup-*.wsquashfs')), [])
        self.assertEqual(json.loads(self.manifest.read_text())['archive_backup'], '')

    def test_direct_replacement_failure_preserves_archive_and_restores_saves(self):
        self.legacy_prepare()
        staged = self.base / 'new.wsquashfs'; staged.write_bytes(b'new')
        prepared = self.saves / 'validated'; prepared.mkdir(); (prepared / 'slot').write_text('new save')
        with patch.object(update.os, 'replace', side_effect=OSError('write failure')):
            with self.assertRaises(OSError): update.commit(self.manifest, staged, prepared, False)
        self.assertEqual(self.archive.read_bytes(), b'old archive')
        self.assertEqual((self.original_save / 'slot').read_text(), 'original')
        self.assertEqual((prepared / 'slot').read_text(), 'new save')

    def test_shell_direct_replacement_keeps_save_transaction_arguments(self):
        self.test_shell_compression_failure_can_resume_without_touching_original_saves(final_mode='replace')

    def test_native_savedir_is_permanent_when_the_toolbox_stops_after_preparation(self):
        for same_name in (False, True):
            with self.subTest(same_name=same_name):
                if same_name:
                    self.setUp()
                    new_prefix = self.base / 'Game.wine'
                    self.prefix.rename(new_prefix)
                    self.prefix = new_prefix
                    self.game = new_prefix / 'drive_c/game'
                before = (self.prefix / 'autorun.cmd').read_bytes()
                test = self.prepare()
                link = self.prefix / 'drive_c/users/root/Saved'
                self.assertEqual(os.readlink(link), str(self.original_save))
                self.assertFalse(test.exists())
                self.assertEqual((self.prefix / 'autorun.cmd').read_bytes(), before)
                # No finalization or return to the Toolbox has occurred.
                (link / 'slot').write_text('test progress')
                backup = next(self.saves.glob('Game.backup-*'))
                self.assertEqual((backup / 'slot').read_text(), 'original')
                update.prepare_retest(self.manifest)
                self.assertEqual(os.readlink(link), str(self.original_save))
                update.restore_live_save_rules(self.manifest, json.loads(self.manifest.read_text()))
                update.detach_generated_native_saves(self.manifest)
                self.assertFalse(link.is_symlink())
                self.assertTrue(link.is_dir())
                # A cancelled compression can retest without restoring a temporary target.
                update.prepare_retest(self.manifest)
                self.assertEqual(os.readlink(link), str(self.original_save))
                update.detach_generated_native_saves(self.manifest)
                staged = self.base / 'validated.wsquashfs'; staged.write_bytes(b'new')
                update.commit(self.manifest, staged)
                update.cleanup_test_saves(self.manifest)
                update.manage_save_backups(self.manifest, remove=True)
                self.assertFalse(link.is_symlink())
                self.assertEqual((self.original_save / 'slot').read_text(), 'test progress')
                self.assertFalse(backup.exists())

    def test_native_registry_without_an_existing_link_uses_permanent_saves(self):
        new_prefix = self.base / 'Game.wine'
        self.prefix.rename(new_prefix); self.prefix = new_prefix; self.game = new_prefix / 'drive_c/game'
        (self.original_save / 'user.reg').write_text('original registry')
        (self.prefix / 'user.reg').write_text('archive registry')
        (self.prefix / 'autorun.cmd').write_text('DIR=drive_c/game\nCMD=old.exe\nSAVEDIR=.\nSAVEFILES=user.reg\n')
        before = (self.prefix / 'autorun.cmd').read_bytes()
        test = self.prepare()
        self.assertFalse(test.exists())
        self.assertEqual((self.prefix / 'user.reg').resolve(), self.original_save / 'user.reg')
        self.assertEqual((self.prefix / 'autorun.cmd').read_bytes(), before)
        update.prepare_retest(self.manifest)
        self.assertEqual((self.prefix / 'user.reg').resolve(), self.original_save / 'user.reg')
        (self.prefix / 'user.reg').write_text('tested registry')
        self.assertEqual((self.original_save / 'user.reg').read_text(), 'tested registry')
        update.restore_live_save_rules(self.manifest, json.loads(self.manifest.read_text()))
        self.assertEqual((self.prefix / 'autorun.cmd').read_bytes(), before)
        self.assertEqual(next(self.saves.glob('Game.backup-*')).joinpath('user.reg').read_text(),
                         'original registry')
        update.detach_generated_native_saves(self.manifest)
        self.assertFalse((self.prefix / 'user.reg').is_symlink())
        self.assertEqual((self.prefix / 'user.reg').read_text(), 'tested registry')
        self.assertEqual((self.original_save / 'user.reg').read_text(), 'tested registry')

    def test_interrupted_native_update_recovers_original_path_and_retains_test_progress(self):
        new_prefix = self.base / 'Game.wine'
        self.prefix.rename(new_prefix); self.prefix = new_prefix; self.game = new_prefix / 'drive_c/game'
        test = self.legacy_prepare()
        link = self.prefix / 'drive_c/users/root/Saved'
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(test)
        (test / 'slot').write_text('interrupted test progression')
        update.rewrite_save_rules(self.prefix, '', '')
        update.recover_original_saves(self.manifest)
        self.assertEqual(os.readlink(link), str(self.original_save))
        self.assertEqual((link / 'slot').read_text(), 'original')
        self.assertEqual((test / 'slot').read_text(), 'interrupted test progression')
        self.assertEqual(update.directives(self.prefix)[1]['SAVEDIR'],
                         'drive_c/users/root/Saved')
        update.prepare_retest(self.manifest)
        self.assertEqual(os.readlink(link), str(self.original_save))

    def test_recovery_refuses_an_unknown_temporary_link_before_restoring_any_link(self):
        self.prefix.rename(self.base/'Game.wine'); self.prefix=self.base/'Game.wine'
        test = self.legacy_prepare()
        known = self.prefix/'drive_c/users/root/Saved'
        known.parent.mkdir(parents=True, exist_ok=True); known.symlink_to(test)
        unknown = self.prefix/'drive_c/game/UnknownSave'; unknown.symlink_to(test/'unexpected')
        with self.assertRaisesRegex(ValueError, 'no original destination'):
            update.recover_original_saves(self.manifest)
        self.assertEqual(os.readlink(known), str(test))
        self.assertEqual(os.readlink(unknown), str(test/'unexpected'))
        self.assertEqual((self.original_save/'slot').read_text(), 'original')

    def test_recovery_of_native_savefiles_keeps_test_and_original_registries_separate(self):
        self.prefix.rename(self.base/'Game.wine'); self.prefix=self.base/'Game.wine'
        (self.prefix/'autorun.cmd').write_text('DIR=drive_c/game\nSAVEDIR=.\nSAVEFILES=user.reg\nCMD=old.exe\n')
        (self.original_save/'user.reg').write_text('original registry')
        test = self.legacy_prepare()
        reg = self.prefix/'user.reg'
        reg.unlink(missing_ok=True)
        reg.symlink_to(test/'user.reg')
        (test/'user.reg').write_text('interrupted registry')
        update.rewrite_save_rules(self.prefix, '', '')
        update.recover_original_saves(self.manifest)
        self.assertEqual(os.readlink(reg), str(self.original_save/'user.reg'))
        self.assertEqual(reg.read_text(), 'original registry')
        self.assertEqual((test/'user.reg').read_text(), 'interrupted registry')

    def test_archive_settings_take_priority_and_wine_settings_are_fallback(self):
        conf = self.base / 'batocera.conf'
        conf.write_text('windows["Game.wsquashfs"].wine-runner=ArchiveRunner\nwindows["Game.wine"].wine-runner=OldWineRunner\nwindows["Game.wine"].hidraw=1\n')
        self.assertEqual(update.copy_config(conf, 'Game.wsquashfs', 'Game.wine', preserve_existing=True), 'ArchiveRunner')
        self.assertIn('windows["Game.wine"].wine-runner=ArchiveRunner', conf.read_text())
        self.assertNotIn('windows["Game.wine"].hidraw=1', conf.read_text())
        conf.write_text('windows["Game.wine"].wine-runner=OldWineRunner\nwindows["Game.wine"].hidraw=1\n')
        self.assertEqual(update.copy_config(conf, 'Game.wsquashfs', 'Game.wine', preserve_existing=True), 'OldWineRunner')
        self.assertIn('windows["Game.wine"].hidraw=1', conf.read_text())

    def test_stable_prefix_target_collision_choices(self):
        root = Path(__file__).resolve().parents[1]
        target = self.base / 'Game.wine'
        q = shlex.quote
        setup = f"""
WT_ROOT={q(str(root / 'toolbox'))}; WT_HOME={q(str(self.base))}
source "$WT_ROOT/modules/wsquashfs.sh"
i18n() {{ printf '%s' "$1"; }}
msgbox() {{ :; }}
menu_select() {{ printf '%s' "$CHOICE"; }}
input_text() {{ printf 'Renamed'; }}
wsq_update_prefix_target {q(str(self.archive))} {q(str(self.source))}
"""
        result = subprocess.run(['bash', '-c', setup], capture_output=True, text=True)
        self.assertEqual(result.stdout.strip(), str(target))
        target.mkdir(); (target / 'keep').write_text('untouched')
        for choice, expected in [('replace', target), ('rename', self.base / 'Renamed.wine')]:
            result = subprocess.run(['bash', '-c', setup], env=dict(os.environ, CHOICE=choice), capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(expected))
            self.assertEqual((target / 'keep').read_text(), 'untouched')
        result = subprocess.run(['bash', '-c', setup], env=dict(os.environ, CHOICE='cancel'), capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')

    def test_shell_stable_prefix_restores_save_rules_before_final_archive(self):
        new_prefix = self.base / 'Game.wine'
        self.prefix.rename(new_prefix); self.prefix = new_prefix; self.game = new_prefix / 'drive_c/game'
        self.test_shell_compression_failure_can_resume_without_touching_original_saves()
        self.assertIn('SAVEDIR=drive_c/users/root/Saved', (self.prefix / 'autorun.cmd').read_text())
        self.assertFalse((self.prefix / 'drive_c/users/root/Saved').is_symlink())

if __name__ == '__main__': unittest.main()
