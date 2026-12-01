# Use the same reservation as prep on the authoritative host. claim.sh holds its
# global mutex only for the short reservation, never across a network operation.
REVIEW_CLAIM=
REVIEW_CLAIM_GENERATION=
REVIEW_CLAIM_TOKEN=
review_release() {
  if [ -n "$REVIEW_CLAIM" ]; then
    printf '%s' "$REVIEW_CLAIM_TOKEN" | BALOOT_STATE="$S" timeout 35 bash \
      "$A/sup/claim.sh" release "$REVIEW_CLAIM" khalidWorks "$$" \
      "$REVIEW_CLAIM_GENERATION" lease
  fi
  REVIEW_CLAIM=
  REVIEW_CLAIM_GENERATION=
  REVIEW_CLAIM_TOKEN=
}
review_claim() {
  review_release
  [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ] || return 1
  local result
  result=$(BALOOT_STATE="$S" timeout 35 bash "$A/sup/claim.sh" claim-repair-leased-v1 "$1" khalidWorks "$$") || return 1
  REVIEW_CLAIM_GENERATION=$(printf '%s' "$result" | jq -er '.holder.claim_generation') || return 1
  REVIEW_CLAIM_TOKEN=$(printf '%s' "$result" | jq -er '.token') || return 1
  REVIEW_CLAIM=$1
}
trap review_release EXIT
