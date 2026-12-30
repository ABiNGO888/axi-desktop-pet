# -*- coding: utf-8 -*-
"""Windows startup must never leave a python.exe console behind."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import launch


class LaunchWindowlessTests(unittest.TestCase):
    def test_windows_spawns_pythonw_without_console(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            scripts = base / '.venv' / 'Scripts'
            scripts.mkdir(parents=True)
            py = scripts / 'python.exe'
            pyw = scripts / 'pythonw.exe'
            py.touch(); pyw.touch()
            (base / 'main.py').write_text('# ok', encoding='utf-8')
            calls = []
            class P:
                pid = 4321
                def poll(self): return None
            def popen(argv, **kwargs):
                calls.append((argv, kwargs))
                return P()
            with patch.object(launch, 'BASE', base), \
                 patch.object(launch.os, 'name', 'nt'), \
                 patch.object(launch.subprocess, 'Popen', side_effect=popen), \
                 patch.object(launch.time, 'sleep', return_value=None):
                rc = launch.launch_main(py)
            self.assertEqual(rc, 0)
            self.assertEqual(len(calls), 1)
            argv, kwargs = calls[0]
            self.assertEqual(Path(argv[0]).name.lower(), 'pythonw.exe')
            self.assertEqual(Path(argv[1]).name, 'main.py')
            self.assertTrue(kwargs['creationflags'] & 0x08000000)  # CREATE_NO_WINDOW
            self.assertTrue(kwargs['creationflags'] & 0x00000200)  # NEW_PROCESS_GROUP
            self.assertNotIn('start', str(argv[0]).lower().split('pythonw')[0].split('scripts')[-1])

    def test_early_exit_is_reported_not_hidden(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            scripts = base / '.venv' / 'Scripts'
            scripts.mkdir(parents=True)
            py = scripts / 'python.exe'; pyw = scripts / 'pythonw.exe'
            py.touch(); pyw.touch()
            (base / 'main.py').write_text('# ok', encoding='utf-8')
            class P:
                pid = 1
                returncode = 7
                def poll(self): return 7
            with patch.object(launch, 'BASE', base), \
                 patch.object(launch.os, 'name', 'nt'), \
                 patch.object(launch.subprocess, 'Popen', return_value=P()), \
                 patch.object(launch.time, 'sleep', return_value=None):
                rc = launch.launch_main(py)
            self.assertEqual(rc, 7)
            self.assertTrue((base / 'launch_main.log').is_file())


if __name__ == '__main__':
    unittest.main(verbosity=2)