"""以完全脱离终端/作业对象的方式启动阿蜥 V2.6.17。

关键点：CREATE_BREAKAWAY_FROM_JOB 让子进程脱离父进程所在的 Job Object，
否则 WorkBuddy 工具会话结束时会连同子进程一起回收，表现为"运行一会儿就闪退"。
"""
import subprocess, os, sys

DIR = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
out = open(os.path.join(DIR, "v2617_stable_out.log"), "w", encoding="utf-8")
err = open(os.path.join(DIR, "v2617_stable_err.log"), "w", encoding="utf-8")

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB

try:
    p = subprocess.Popen([PY, "main.py"], cwd=DIR, stdout=out, stderr=err,
                         creationflags=flags, close_fds=True)
    print("PID=%d (breakaway from job)" % p.pid)
except OSError as e:
    # 若 Job 不允许 breakaway，退回到仅脱离终端
    print("breakaway failed (%s), fallback to detached" % e)
    flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    p = subprocess.Popen([PY, "main.py"], cwd=DIR, stdout=out, stderr=err,
                         creationflags=flags, close_fds=True)
    print("PID=%d (detached only)" % p.pid)
