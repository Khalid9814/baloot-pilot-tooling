# Supervisor 2026-11-02 (Context7 replacement): local read-only docs MCP server for reviews too; same flags as prep.sh. $S/docs-mcp-off disables it.
DOCS_FLAGS=()
if [ -s /home/khalid/work/baloot-docs-mcp/store/documents.db ] && [ ! -e "$S/docs-mcp-off" ]; then
  DOCS_FLAGS=(-c 'mcp_servers.docs.command="/home/khalid/work/baloot-docs-mcp/node_modules/.bin/docs-mcp-server"'
    -c 'mcp_servers.docs.args=["mcp","--protocol","stdio","--quiet","--telemetry","false","--store-path","/home/khalid/work/baloot-docs-mcp/store"]'
    -c 'mcp_servers.docs.env={DOCS_MCP_READ_ONLY="true",DOCS_MCP_TELEMETRY="false"}'
    -c 'mcp_servers.docs.enabled_tools=["search_docs","read_page","list_pages","list_libraries","find_version"]'
    -c 'mcp_servers.docs.default_tools_approval_mode="approve"' -c 'mcp_servers.docs.startup_timeout_sec=60')
fi
codex_run() { # dir, prompt-file, out-file, sandbox, optional flow
  timeout 5400 nice -n 15 python3 /home/khalid/work/baloot-autopilot3/sup/isolate.py --flow "${5:-merge-slot}" --workspace "$W" --docs -- codex exec --skip-git-repo-check -m "${CODEX_MODEL:-$MODEL}" -c model_reasoning_effort=medium 9>&- \
    -c sandbox_workspace_write.network_access=true --add-dir "$W/gitdir" --add-dir "$HOME/.cache/baloot-gate-slots" "${DOCS_FLAGS[@]}" \
    -s "$4" -C "$1" -o "$3" - < <(cat "$2" "$D/rules/reuse-before-invent.md" "$D/rules/library-docs.md" "$D/rules/heavy-check-lock.md" "$D/rules/standing-lessons.md" $( [ -s "$S/ci-feedback-learned.md" ] && echo "$S/ci-feedback-learned.md" )) >> "$3.log" 2>&1
}
