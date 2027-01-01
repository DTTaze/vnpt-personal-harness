"""Standalone entry points for workflow execution and reader staging."""

RUN_WORKFLOW = """
import json
import runpy
import subprocess
import sys

helper, program, invocation, payload = sys.argv[1:]
request = json.loads(invocation)
runtime = runpy.run_path(helper)
if reader := request.get('reader'):
    path = reader['path']
    runtime[reader['namespace']] = runpy.run_path(path) if path else {}
exec(program, runtime)
try:
    handler = request['handlers'][request['operation']]
    result = runtime[handler](**json.loads(payload))
except (OSError, LookupError, OverflowError, TypeError, ValueError, subprocess.SubprocessError) as error:
    result = {'ok': False, 'error': type(error).__name__, 'message': str(error)[:600]}
print(json.dumps(result, ensure_ascii=False))
"""

INSTALL_WORKFLOW_READER = """
import sys
from tempfile import NamedTemporaryFile

prefix, program = sys.argv[1:]
with NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', prefix=prefix,
                        suffix='.py', delete=False) as reader:
    reader.write(program)
print(reader.name)
"""
