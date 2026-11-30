"""Hold the real synthetic station and wallet HTTP stack for local browser acceptance."""
import argparse
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import threading

from station_fixture import real_stack


def main():
    parser = argparse.ArgumentParser(description='Start real capture-controller HTTP endpoints with generated pixels and substitute models. No real camera or checkpoint is loaded.')
    parser.add_argument('--port',type=int,default=8769)
    args = parser.parse_args()
    if sys.platform != 'linux':
        parser.error('Run the actual station fixture on Linux or WSL.')
    stopped = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name,lambda _signum,_frame: stopped.set())
    with tempfile.TemporaryDirectory(prefix='palmpay-browser-station-') as directory:
        with real_stack(Path(directory),port=args.port,intent_ttl=120) as stack:
            print(json.dumps({'status':'ready','origin':stack.origin,'operator_key':stack.operator_key,
                'pid':os.getpid(),'synthetic_pixels':True,'substitute_models':True,
                'capture_seconds':60,'preview_seconds':5,'authorization':'fpn','funds_mode':'simulated'}),flush=True)
            while not stopped.wait(.5):
                pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
