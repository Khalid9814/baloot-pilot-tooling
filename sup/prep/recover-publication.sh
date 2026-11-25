# The slot lock serializes recovery; the retained task lease protects its run from cleanup.
if [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ]; then
  _initial=$(task_lease initial-next "$SLOT") || { log "INFRA: initial publication recovery scan failed"; exit 1; }
  if [ -n "$_initial" ]; then
    release_pr "${fixpr:-}" || exit 1
    release_pr "${adopt:-}" || exit 1
    fixpr=""
    adopt=""
    eval "$_initial"  # generated exclusively by shlex.quote over the fixed field allowlist
    resource_lease "$W" || exit 1
    cd "$W/repo" || exit 1
    log "resuming initial publication for $PLAN_NEXT from $W"
    initial_publish
    exit $?
  fi
fi

