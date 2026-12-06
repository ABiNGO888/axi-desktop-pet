import hashlib
import json
import os
from pathlib import Path

base = Path(r'E:\development\阿蜥的舌尖\桌宠阿蜥\build\axi_v2620')

# default character for a fresh install
cfg_path = base / 'config.json'
cfg = json.loads(cfg_path.read_text(encoding='utf-8'))
cfg['character'] = 'axi'
cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')

skip_dirs = {'__pycache__', '.venv', 'task_notifications', '.git'}
skip_names = {'PACKAGE_MANIFEST.json', 'PACKAGE_CHECK_RESULT.txt', 'run_log.txt', 'run_err.txt',
              'license.json', '_mk_manifest.py', '_zip_v2618.py'}
entries = {}
for root, dirs, files in os.walk(base):
    dirs[:] = [d for d in dirs if d not in skip_dirs]
    for name in files:
        if name in skip_names:
            continue
        if name.startswith('_') and Path(root) == base:
            continue  # dev-only helper scripts at package root
        p = Path(root) / name
        rel = p.relative_to(base).as_posix()
        entries[rel] = hashlib.sha256(p.read_bytes()).hexdigest()

data = {'format': 1, 'version': '2.6.20', 'files': dict(sorted(entries.items()))}
(base / 'PACKAGE_MANIFEST.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
print('manifest entries:', len(entries))
print('config character -> axi')


