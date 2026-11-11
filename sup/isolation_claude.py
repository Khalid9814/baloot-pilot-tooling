"""Fixed fresh-Claude transport inside the outer sandbox. No resumption or plugins.

Claude Code 2.1.303 --help inspected 2026-11-11. Tool results use 0/1 for
success/error, not the shell's numeric exit code. Only result/exit evidence is
forwarded; the actual final answer is written to the sandbox result mount.
"""
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    model = sys.argv[1]
    command = ['/run/claude-cli', '--print', '--model', model,
               '--verbose', '--output-format', 'stream-json', '--no-session-persistence',
               '--setting-sources', '', '--strict-mcp-config', '--disable-slash-commands',
               '--tools', 'Bash,Read,Glob,Grep', '--dangerously-skip-permissions',
               '--settings', '{"disableAllHooks":true}', '--mcp-config',
               json.dumps({'mcpServers': {'context7': {'type':'http','url':'https://mcp.context7.com/mcp'}}})]
    process = subprocess.Popen(command, stdin=sys.stdin.buffer, stdout=subprocess.PIPE)
    answer = None
    for raw in process.stdout:
        event = json.loads(raw)
        if event.get('type') == 'result':
            if event.get('is_error') or event.get('subtype') != 'success':
                print(json.dumps(dict(type='turn.failed')), flush=True)
            else:
                answer = event.get('result')
        message = event.get('message', {})
        if isinstance(message, dict):
            for item in message.get('content', []):
                if isinstance(item, dict) and item.get('type') == 'tool_result':
                    failed = item.get('is_error', False)
                    print(json.dumps(dict(type='item.completed',item=dict(type='command_execution',
                          exit_code=int(bool(failed)), status='failed' if failed else 'completed',
                          source='claude-tool-result'))), flush=True)
    rc = process.wait()
    if rc or not isinstance(answer, str) or not answer.strip():
        return rc or 1
    Path('/run/result/answer').write_text(answer)
    return 0


if __name__ == '__main__':
    sys.exit(main())
