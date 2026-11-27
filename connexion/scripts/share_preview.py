"""Temporary HTTPS access to this app; PostgreSQL and Mailpit stay local.

Run with the project's Python and an official cloudflared executable.
Stopping this process stops both the tunnel and the dedicated app instance.
"""
import argparse
import json
import os
from pathlib import Path
import queue
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / '.runtime'
STATE = RUNTIME / 'share-preview.json'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cloudflared', default=shutil.which('cloudflared'))
    parser.add_argument('--port', type=int, default=8001)
    args = parser.parse_args()
    if not args.cloudflared or not Path(args.cloudflared).is_file():
        parser.error('Install official cloudflared or pass --cloudflared /path/to/cloudflared')
    # Never reuse or expose an unknown process already listening on this port.
    with socket.socket() as probe:
        if probe.connect_ex(('127.0.0.1', args.port)) == 0:
            raise SystemExit(f'Port {args.port} is already in use; choose another port.')

    RUNTIME.mkdir(exist_ok=True)
    children = []
    stopped = threading.Event()
    logs = queue.Queue()

    def stop(signum=None, frame=None):
        stopped.set()
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    tunnel = subprocess.Popen([
        args.cloudflared, 'tunnel', '--no-autoupdate', '--protocol', 'http2',
        '--url', f'http://127.0.0.1:{args.port}',
    ], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    children.append(tunnel)

    def read_logs():
        with (RUNTIME / 'tunnel.log').open('w') as log:
            for line in tunnel.stdout:
                log.write(line)
                log.flush()
                logs.put(line)

    threading.Thread(target=read_logs, daemon=True).start()
    try:
        print('Creating temporary HTTPS tunnel…', flush=True)
        deadline = time.monotonic() + 90
        url = None
        while time.monotonic() < deadline and not stopped.is_set():
            if tunnel.poll() is not None:
                raise RuntimeError('Tunnel exited; see .runtime/tunnel.log')
            try:
                line = logs.get(timeout=1)
            except queue.Empty:
                continue
            match = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', line)
            if match:
                url = match.group(0)
                break
        if not url:
            raise RuntimeError('No tunnel URL received; see .runtime/tunnel.log')
        env = os.environ.copy()
        env.update(APP_ORIGIN=url, APP_ENV='preview')
        app_log = (RUNTIME / 'preview-app.log').open('w')
        app = subprocess.Popen([
            sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1',
            '--port', str(args.port), '--no-access-log', '--no-proxy-headers',
        ], cwd=ROOT, env=env, stdout=app_log, stderr=subprocess.STDOUT)
        children.append(app)
        ready = False
        for _ in range(30):
            if stopped.is_set() or app.poll() is not None:
                break
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{args.port}/api/health', timeout=2) as response:
                    ready = response.status == 200
            except OSError:
                pass
            if ready:
                break
            stopped.wait(1)
        if not ready:
            raise RuntimeError('Preview app failed to start; see .runtime/preview-app.log')
        STATE.write_text(json.dumps({'url': url, 'port': args.port, 'runner_pid': os.getpid(),
                                     'app_pid': app.pid, 'tunnel_pid': tunnel.pid}, indent=2))
        print('READY ' + url, flush=True)
        print('Keep this process and computer running. Ctrl+C stops public access.', flush=True)
        while not stopped.wait(1):
            if any(child.poll() is not None for child in children):
                raise RuntimeError('A preview process stopped; check .runtime logs.')
    finally:
        stop()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
        if STATE.exists():
            state = json.loads(STATE.read_text())
            if state.get('runner_pid') == os.getpid():
                STATE.unlink()


if __name__ == '__main__':
    main()
