import importlib.util
import hashlib
import json
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('vulkan_installer', ROOT / 'scripts/install-reshade-vulkan-test.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class VulkanInstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / 'home'
        self.home.mkdir()
        (self.home / 'VERSION').write_text('0.8.1\n')
        self.hook = Path(self.temp.name) / 'hook.sh'
        self.hook.write_text('#!/bin/bash\necho original\n')
        path = 'toolbox/helpers/reshade_vulkan.py'
        self.payload = {'files': {installer.HOOK: '#!/bin/bash\necho new\n', path: '# new helper\n'},
                        'base_hashes': {installer.HOOK: [installer.digest(self.hook.read_bytes())], path: [None]}}
        source = self.home / installer.HOOK
        source.parent.mkdir(parents=True)
        source.write_bytes(self.hook.read_bytes())

    def test_embedded_sources_and_baselines_are_complete(self):
        payload = installer.unpack()
        for path, content in payload['files'].items():
            if path.startswith('toolbox/lang/'):
                # This historical scoped installer must retain all its own
                # translations. Later independent features may add keys to the
                # current catalog without belonging in the ReShade installer.
                def catalog(text):
                    command = 'declare -A I18N=(); source /dev/stdin; for key in "${!I18N[@]}"; do printf "%s\\0%s\\0" "$key" "${I18N[$key]}"; done'
                    result = subprocess.run(['bash', '-c', command], input=text,
                                            capture_output=True, text=True, check=True)
                    fields = result.stdout.split('\0')[:-1]
                    return dict(zip(fields[::2], fields[1::2]))
                embedded, current = catalog(content), catalog((ROOT/path).read_text())
                self.assertTrue(embedded)
                for key, value in embedded.items():
                    if key in {'wsq_update_exe_keep', 'wsq_update_exe_missing',
                               'wsq_update_exe_other', 'wsq_update_exe_prompt'}:
                        # The historical installer retains the previous WSquashFS menu.
                        continue
                    # Stable 0.9.1 deliberately improves this unrelated
                    # prefix-preparation diagnostic after the scoped installer.
                    if key == 'wsq_prepare_failed':
                        self.assertIn(key, current)
                    elif key == 'winetricks_tools_invalid':
                        self.assertEqual(value.replace('autorun.cmd, ', ''), current.get(key))
                    elif key == 'wsq_update_no_base':
                        self.assertEqual(value.replace('autorun.cmd', 'drive_c'), current.get(key))
                    elif key in {'wsq_source_prompt', 'wsq_update_source_prompt', 'wsq_update_source_list_prompt'}:
                        # The historical menu only moved data. Linked sources now use a copy.
                        self.assertIn('copi' if path.endswith('fr.sh') else 'cop', current[key])
                        self.assertEqual(value.count('%s'), current[key].count('%s'))
                    elif key == 'wsq_no_source_games':
                        # The historical picker only searched the Windows root.
                        recursive = value.replace('directement dans', 'sous').replace('directly inside', 'under')
                        self.assertEqual(recursive.replace('sous :', 'sous').replace('under:', 'under'),
                                         current.get(key))
                    elif key == 'resh_backend_fetch':
                        # The historical installer retains its pinned 1.3.5
                        # backend; current installations now prepare 1.4.1.
                        self.assertEqual(value.replace('1.3.5', '1.4.1'), current.get(key))
                    else:
                        self.assertEqual(value, current.get(key), (path, key))
            elif path.endswith(('.py', '.sh')):
                # The historical Vulkan-only installer must not acquire the
                # later version catalogue and its additional dependencies.
                historical = {
                    'toolbox/helpers/reshade_compat.py': 'aefb0fa505e0af11d9b86c476946e5ba72d6a51a04e40402a71d9276f67cb813',
                    'toolbox/helpers/reshade_manager.py': 'b69a190ddc9c8981c53d29107b7029de324e0934a1badb9b28fcddd297550ab3',
                    'toolbox/modules/reshade.sh': 'd30489aad7367e05a3b5c83341ea71e8b298bfc08a4ff6d83ff691a3a49e73d8',
                }
                if path in historical:
                    self.assertEqual(hashlib.sha256(content.encode()).hexdigest(), historical[path], path)
                else:
                    self.assertEqual(content, (ROOT / path).read_text(), path)
            else:
                # The scoped 0.8.1 installer keeps its historical help text;
                # stable releases can append hardware validation to the guides.
                self.assertTrue(content, path)
            self.assertTrue(payload['base_hashes'][path])

    def test_repeat_and_restore_preserve_mangohud_state_and_disable_vulkan_first(self):
        state = self.home / 'config/mangohud-settings.json'
        state.parent.mkdir()
        state.write_text('{"global":{"vulkan":"mailbox"}}\n')
        with patch.object(installer, 'unpack', return_value=self.payload):
            installer.install(self.home, self.hook)
            installer.install(self.home, self.hook)
        def check_still_new(home):
            self.assertEqual(self.hook.read_text(), self.payload['files'][installer.HOOK])
        with patch.object(installer, 'restore_vulkan_games', side_effect=check_still_new) as disable:
            installer.restore(self.home)
        disable.assert_called_once_with(self.home)
        self.assertEqual(self.hook.read_text(), '#!/bin/bash\necho original\n')
        self.assertFalse((self.home / 'toolbox/helpers/reshade_vulkan.py').exists())
        self.assertEqual(json.loads(state.read_text())['global']['vulkan'], 'mailbox')

    def test_restore_stops_if_game_cleanup_fails(self):
        with patch.object(installer, 'unpack', return_value=self.payload):
            installer.install(self.home, self.hook)
        with patch.object(installer, 'restore_vulkan_games', side_effect=ValueError('game active')):
            with self.assertRaisesRegex(ValueError, 'game active'):
                installer.restore(self.home)
        self.assertEqual(self.hook.read_text(), self.payload['files'][installer.HOOK])
        self.assertTrue((self.home / installer.STATE).exists())

    def test_unknown_files_are_refused_before_mutation(self):
        self.hook.write_text('# unknown user hook\n')
        with patch.object(installer, 'unpack', return_value=self.payload), self.assertRaises(ValueError):
            installer.install(self.home, self.hook)
        self.assertEqual(self.hook.read_text(), '# unknown user hook\n')
        self.assertFalse((self.home / installer.STATE).exists())


if __name__ == '__main__':
    unittest.main()
