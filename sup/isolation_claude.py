"""Fixed fresh-Claude transport inside the outer sandbox. No resumption or plugins.

Claude Code 2.1.303 --help inspected 2026-11-11. Tool results use 0/1 for
success/error, not the shell's numeric exit code. Only result/exit evidence is
forwarded; the actual final answer is written to the sandbox result mount.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    model = sys.argv[1]
    scoped = len(sys.argv) == 3 and sys.argv[2] == 'scoped-analysis'
    if len(sys.argv) > 2 and not scoped: raise ValueError('unknown Claude transport purpose')
    command = ['/run/claude-cli', '--print', '--model', model,
               '--verbose', '--output-format', 'stream-json', '--no-session-persistence',
               '--setting-sources', '', '--strict-mcp-config', '--disable-slash-commands',
               '--tools', 'Bash,Read,Glob,Grep', '--dangerously-skip-permissions',
               '--settings', '{"disableAllHooks":true}', '--mcp-config',
               json.dumps({'mcpServers': {'context7': {'type':'http','url':'https://mcp.context7.com/mcp'}}})]
    if scoped:
        command[command.index('--tools')+1] = ''
        command[command.index('--mcp-config')+1] = '{"mcpServers":{}}'
    process = subprocess.Popen(command, stdin=sys.stdin.buffer, stdout=subprocess.PIPE)
    answer = None
    tools = {}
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
                if not isinstance(item, dict):
                    continue
                if item.get('type') == 'tool_use':
                    name = item.get('name', '')
                    if name.startswith('mcp__context7__'):
                        key = item.get('id')
                        if not key or key in tools:
                            raise ValueError('missing/duplicate Claude MCP tool id')
                        tools[key] = name[len('mcp__context7__'):]
                elif item.get('type') == 'tool_result':
                    failed = bool(item.get('is_error', False))
                    key = item.get('tool_use_id')
                    if key in tools:
                        # Correlate the actual response; retain presence/error
                        # evidence only, never returned documentation or inputs.
                        present = bool(item.get('content'))
                        print(json.dumps(dict(type='item.completed',item=dict(type='mcp_tool_call',
                              server='context7', tool=tools.pop(key),
                              status='failed' if failed else 'completed',
                              result=dict(content=['present'] if present else [], isError=failed),
                              error='tool failed' if failed else None))), flush=True)
                    else:
                        print(json.dumps(dict(type='item.completed',item=dict(type='command_execution',
                              exit_code=int(failed), status='failed' if failed else 'completed',
                              source='claude-tool-result'))), flush=True)
    rc = process.wait()
    if rc or not isinstance(answer, str) or not answer.strip():
        return rc or 1
    Path('/run/result/answer').write_text(answer)
    return 0


if __name__ == '__main__':
    sys.exit(main())
