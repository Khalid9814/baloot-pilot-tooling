# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Primary evidence and its identity are published before a remote lease releases.
mirror_primary_evidence() {
  local pr=$1 path="${S:?}/evidence-$1.md"
  [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || return 0
  local central=${KW_S:-$S}
  # Identity is installed last. A reader between the two atomic replacements
  # sees a digest mismatch and retries; it cannot consume partially bound prose.
  $KW_SSH "t=\$(mktemp '$central/.evidence-$pr.XXXXXX') && cat > \"\$t\" && mv -fT \"\$t\" '$central/evidence-$pr.md'" < "$path" || return 1
  $KW_SSH "t=\$(mktemp '$central/.evidence-$pr-identity.XXXXXX') && cat > \"\$t\" && mv -fT \"\$t\" '$central/evidence-$pr.md.identity.json'" < "$path.identity.json"
}
