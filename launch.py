"""Windows/macOS startup, using an isolated environment; setup only if needed."""
from pathlib import Path
import hashlib, os, subprocess, sys, venv, json, time
BASE=Path(__file__).resolve().parent


def launch_main(py):
    """Start main.py without leaving a black python.exe console behind on Windows."""
    if os.name != 'nt':
        return subprocess.call([str(py), str(BASE / 'main.py')], cwd=BASE)
    pyw = py.with_name('pythonw.exe')
    if not pyw.exists():
        pyw = py
    log_path = BASE / 'launch_main.log'
    log = open(log_path, 'w', encoding='utf-8', errors='replace')
    kwargs = dict(cwd=str(BASE), stdout=log, stderr=subprocess.STDOUT, close_fds=True)
    base_flags = 0x00000200 | 0x08000000  # CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    breakaway = 0x01000000               # CREATE_BREAKAWAY_FROM_JOB
    try:
        p = subprocess.Popen([str(pyw), str(BASE / 'main.py')],
                             creationflags=base_flags | breakaway, **kwargs)
    except OSError:
        p = subprocess.Popen([str(pyw), str(BASE / 'main.py')],
                             creationflags=base_flags, **kwargs)
    time.sleep(2.0)
    if p.poll() is not None:
        print('桌宠启动失败，退出码 %s。日志：%s' % (p.returncode, log_path), flush=True)
        try:
            log.flush()
            for line in log_path.read_text(encoding='utf-8', errors='replace').splitlines()[-12:]:
                print('  | ' + line, flush=True)
        except Exception:
            pass
        log.close()
        return int(p.returncode or 1)
    print('桌宠已启动（无黑框控制台）。这个安装窗口现在可以关闭。', flush=True)
    log.close()
    return 0


def main():
    print("阿蜥 V2.6.17 | LOCAL AI + WEB + AGENT | WAKE / WEB / AGENT NOTIFICATIONS",flush=True)
    os.environ.setdefault("PIP_DEFAULT_TIMEOUT", "180")
    os.environ.setdefault("PIP_RETRIES", "5")
    print("启动目录 / Folder: "+str(BASE),flush=True)
    if sys.version_info[:2] != (3,11):
        print('Please install Python 3.11 (64-bit): https://www.python.org/downloads/');return 1
    if '--light' in sys.argv:
        config=BASE/'config.json';cfg=json.loads(config.read_text(encoding='utf-8'));cfg.setdefault('local_ai',{})['model']='qwen2.5:0.5b';config.write_text(json.dumps(cfg,ensure_ascii=False,indent=2),encoding='utf-8')
    env=BASE/'.venv';py=env/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if not py.exists():venv.EnvBuilder(with_pip=True).create(env)
    req=BASE/'requirements.txt';digest=hashlib.sha256(req.read_bytes()).hexdigest();marker=env/'.axi-requirements'
    if not marker.exists() or marker.read_text()!=digest:
        subprocess.run([str(py),'-m','pip','install','--prefer-binary','-r',str(req)],check=True);marker.write_text(digest)
    res=subprocess.run([str(py),str(BASE/'local_setup.py')],cwd=BASE)
    if res.returncode:
        print('本地 AI 安装未完成，暂不打开桌宠。请查看上方错误，修复后重新启动。', flush=True)
        return res.returncode
    return launch_main(py)
if __name__=='__main__':
    try:sys.exit(main())
    except Exception as e:print('Startup failed:',e);sys.exit(1)
