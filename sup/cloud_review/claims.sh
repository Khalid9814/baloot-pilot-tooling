# Use the same reservation as prep on the authoritative host. claim.sh holds its
# global mutex only for the short reservation, never across a network operation.
REVIEW_CLAIM=
REVIEW_CLAIM_GENERATION=
review_release() {
  [ -z "$REVIEW_CLAIM" ] || BALOOT_STATE="$S" timeout 35 bash "${CLOUD_CODE_ORIGIN:-$A}/sup/claim.sh" release "$REVIEW_CLAIM" khalidWorks "$$" "$REVIEW_CLAIM_GENERATION"
  REVIEW_CLAIM=
  REVIEW_CLAIM_GENERATION=
}
review_claim() {
  review_release
  [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ] || return 1
  REVIEW_CLAIM_GENERATION=$(BALOOT_STATE="$S" timeout 35 bash "${CLOUD_CODE_ORIGIN:-$A}/sup/claim.sh" claim-task-repair-v2 "$1" khalidWorks "$$") || return 1
  REVIEW_CLAIM=$1
}
trap review_release EXIT
