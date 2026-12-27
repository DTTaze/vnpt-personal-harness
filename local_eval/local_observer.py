"""Local Harbor observer. It never supplies observations to the model."""
import asyncio
import json
import re
import shlex
import time

from personal_harness.minimal_harness import MinimalAgent


PROBE = """
import hashlib, json, os
from pathlib import Path

root = Path('/app/files')
if root.is_symlink() or not root.is_dir():
    raise ValueError('missing directory')
def fail(error):
    raise error
digest = hashlib.sha256()
count = 0
for folder, dirs, files in os.walk(root, onerror=fail):
    dirs.sort()
    for name in dirs + sorted(files):
        path = Path(folder) / name
        if path.is_symlink():
            raise ValueError('link')
        if path.is_dir():
            value = 'dir'
        elif path.is_file():
            with path.open('rb') as stream:
                file_hash = hashlib.sha256()
                for block in iter(lambda: stream.read(65536), b''):
                    file_hash.update(block)
                value = file_hash.hexdigest()
            count += 1
        else:
            raise ValueError('unexpected entry')
        digest.update(json.dumps([str(path.relative_to(root)), value]).encode())
if count:
    print(digest.hexdigest())
"""


async def fingerprint(environment, seconds):
    if seconds <= 0:
        return None
    try:
        async with asyncio.timeout(seconds):
            reply = await environment.exec(shlex.join(['python3', '-I', '-B', '-c', PROBE]), timeout_sec=2)
            if reply.return_code == 0 and re.fullmatch('[0-9a-f]{64}', reply.stdout.strip()):
                return reply.stdout.strip()
    except (TimeoutError, RuntimeError, OSError, ValueError):
        pass
    return None


class ObservedAgent(MinimalAgent):
    async def setup(self, environment):
        await super().setup(environment)
        self._initial_files = await fingerprint(environment, 3)

    async def run(self, instruction, environment, context):
        start = time.monotonic()
        result = await super().run(instruction, environment, context)
        after = await fingerprint(environment, min(3, 599 - (time.monotonic() - start)))
        (self.logs_dir / 'local-files.json').write_text(
            json.dumps({'before': self._initial_files, 'after': after}), encoding='utf-8',
        )
        return result
