# Shared shell stubs for the P0-12 recover-publication test (sourced; one statement per line).
task_lease() { printf 'fixpr=41\nadopt=42\n'; }
release_pr() {
  printf 'RELEASE=%s\n' "$1"
  [ "$1" != "$FAIL_RELEASE_PR" ]
}
resource_lease() { return 0; }
initial_publish() { printf 'PUBLISHED\n'; }
log() { printf 'LOG=%s\n' "$*"; }
