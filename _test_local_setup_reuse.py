"""Regression: nested installs can reuse models from neighbouring AXI folders."""
import tempfile, unittest
from pathlib import Path
from unittest.mock import patch

import local_setup as s
from local_wake import MODEL_NAME, STEM
from local_ai import ASR_NAME, TTS_NAME


def make_ready(root, name):
    root.mkdir(parents=True, exist_ok=True)
    if name == MODEL_NAME:
        (root / 'tokens.txt').write_text('ā 1\nx 2\nī 3\n', encoding='utf-8')
        for part in ('encoder', 'decoder', 'joiner'):
            (root / f'{part}-{STEM}.int8.onnx').write_bytes(b'x')
    elif name == ASR_NAME:
        (root / 'model.int8.onnx').write_bytes(b'x')
        (root / 'tokens.txt').write_text('x 1\n', encoding='utf-8')
    else:
        for f in ('model.onnx', 'tokens.txt', 'lexicon.txt'):
            (root / f).write_bytes(b'x')


class ReuseTests(unittest.TestCase):
    def test_nested_project_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / '桌宠阿蜥' / 'runtime' / 'axi_v265'
            old = Path(tmp) / '桌宠阿蜥_V2.6.5' / 'axi_v265'
            for name in (MODEL_NAME, ASR_NAME, TTS_NAME):
                make_ready(old / 'models' / name, name)
            with patch.object(s, 'BASE', base), patch.object(s, 'ROOT', base / 'models'):
                s.reuse_nearby_models()
                for name in (MODEL_NAME, ASR_NAME, TTS_NAME):
                    self.assertTrue(s.ready(name, base / 'models' / name), name)


if __name__ == '__main__':
    unittest.main(verbosity=2)
