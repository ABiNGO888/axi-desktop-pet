"""Local task completion mailbox. No network, no process/notification interception."""
from pathlib import Path
import argparse,os,uuid
ROOT=Path(__file__).resolve().parent/'task_notifications'
def publish(root=ROOT):
    root.mkdir(parents=True,exist_ok=True)
    name=uuid.uuid4().hex; tmp=root/(name+'.tmp');tmp.write_text('completed\n',encoding='utf-8');tmp.replace(root/(name+'.done'))
def pending(root=ROOT):
    return sorted(root.glob('*.done'))
def acknowledge(paths):
    for p in paths:
        try:p.unlink(missing_ok=True)
        except OSError:pass
if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Notify AXI of a completed task locally');parser.add_argument('event',choices=['completed']);parser.parse_args();publish();print('AXI: completion notification queued')
