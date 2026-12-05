"""External notification mailbox for ANGIN and other systems. No network, local file-based only."""
from pathlib import Path
import argparse, os, uuid, json

ROOT = Path(__file__).resolve().parent / 'external_notifications'

def publish(message: str, source: str = "external", root=ROOT):
    """Publish an external notification with custom message."""
    root.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex
    tmp = root / (name + '.tmp')
    data = {
        'message': message,
        'source': source,
        'timestamp': __import__('time').time()
    }
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    tmp.replace(root / (name + '.done'))

def pending(root=ROOT):
    """Return sorted list of pending notification files."""
    return sorted(root.glob('*.done'))

def read_notification(path):
    """Read a notification file and return its data."""
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return None

def acknowledge(paths):
    """Acknowledge (delete) processed notifications."""
    for p in paths:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Notify AXI of an external event locally')
    parser.add_argument('event', choices=['notify'])
    parser.add_argument('--message', default='外部通知')
    parser.add_argument('--source', default='external')
    args = parser.parse_args()
    publish(args.message, args.source)
    print(f'AXI: external notification queued (source={args.source})')