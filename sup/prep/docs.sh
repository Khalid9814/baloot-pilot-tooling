# Supervisor 2026-11-02 (Context7 replacement): local, read-only docs MCP server (Grounded Docs 3.4.1 pinned, telemetry off, FTS only, stdio, no network port,
# fetch_url tool NOT enabled). Per-run flags only. Touch $S/docs-mcp-off to disable it everywhere.
DOCS_FLAGS=()
if [ -s /home/khalid/work/baloot-docs-mcp/store/documents.db ] && [ ! -e "$S/docs-mcp-off" ]; then
  DOCS_FLAGS=(-c 'mcp_servers.docs.command="/home/khalid/work/baloot-docs-mcp/node_modules/.bin/docs-mcp-server"'
    -c 'mcp_servers.docs.args=["mcp","--protocol","stdio","--quiet","--telemetry","false","--store-path","/home/khalid/work/baloot-docs-mcp/store"]'
    -c 'mcp_servers.docs.env={DOCS_MCP_READ_ONLY="true",DOCS_MCP_TELEMETRY="false"}'
    -c 'mcp_servers.docs.enabled_tools=["search_docs","read_page","list_pages","list_libraries","find_version"]'
    -c 'mcp_servers.docs.default_tools_approval_mode="approve"' -c 'mcp_servers.docs.startup_timeout_sec=60')
fi
