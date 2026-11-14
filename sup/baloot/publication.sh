# Supervisor 2026-11-08 (lesson 44): five pushes failed today on a network blip ("Could not resolve host", sknana DNS) and each
# threw away a whole round (hours of agent work). gpush retries ONLY network/transport errors with backoff (15,30,60,120,240 s);
# hook rejections, non-fast-forward and lease failures return at once with the same output, so their existing handling is unchanged.
gpush() {
  local pr=$1 out rc i d; shift; [[ $pr =~ ^[1-9][0-9]*$ ]] || return 2
  for i in 1 2 3 4 5 6; do
    local expected; expected=$(git rev-parse "origin/$br") || return 1
    out=$(python3 "$D/sup/publication_fence.py" "$S" "$pr" "$expected" -- git push "$@" 2>&1); rc=$?
    [ "$rc" = 0 ] && { [ -n "$out" ] && printf '%s\n' "$out"; return 0; }
    printf '%s' "$out" | grep -qE 'Could not resolve host|Failed to connect to|Connection timed out|Operation timed out|Connection reset by peer|RPC failed|early EOF|remote end hung up unexpectedly|The requested URL returned error: 50[234]|gnutls_handshake|SSL_ERROR|SSL_connect|Recv failure|Send failure' || break
    [ "$i" = 6 ] && break
    d=$(( 15 * (1 << (i - 1)) )); [ "$d" -gt 240 ] && d=240
    echo "$(date -u +%FT%TZ) [push] network error (attempt $i), retrying in ${d}s: $(printf '%s' "$out" | tr '\n' ' ' | head -c 160)" >> "${LOG:-/dev/null}"
    sleep "$d"
  done
  printf '%s\n' "$out"; return "$rc"
}
