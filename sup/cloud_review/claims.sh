# Use the same reservation as prep on the authoritative host. claim.sh holds its
# global mutex only for the short reservation, never across a network operation.
REVIEW_CLAIM=
REVIEW_CLAIM_GENERATION=
REVIEW_CLAIM_REVISION=
REVIEW_CLAIM_TOKEN=
REVIEW_CLAIM_IDENTITY=
review_release() {
  if [ -n "$REVIEW_CLAIM_IDENTITY" ]
  then
    local holder_host holder_pid holder_generation
    holder_host=$(printf '%s' "$REVIEW_CLAIM_IDENTITY" | jq -er '.holder.host')
    holder_pid=$(printf '%s' "$REVIEW_CLAIM_IDENTITY" | jq -er '.holder.pid')
    holder_generation=$(printf '%s' "$REVIEW_CLAIM_IDENTITY" | jq -er '.holder.claim_generation')
    if printf '%s' "$REVIEW_CLAIM_TOKEN" | BALOOT_STATE="$S" timeout 35 bash \
      "$A/sup/claim.sh" release "$REVIEW_CLAIM" "$holder_host" "$holder_pid" \
      "$holder_generation" lease
    then
      :
    elif BALOOT_STATE="$S" timeout 35 bash "$A/sup/claim.sh" release "$REVIEW_CLAIM" \
      "$holder_host" "$holder_pid" "$holder_generation"
    then
      :
    else
      return 1
    fi
  fi
  REVIEW_CLAIM=
  REVIEW_CLAIM_GENERATION=
  REVIEW_CLAIM_REVISION=
  REVIEW_CLAIM_TOKEN=
  REVIEW_CLAIM_IDENTITY=
}
review_claim() {
  review_release || return 1
  [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ] || return 1
  local result
  local identity
  local revision
  result=$(BALOOT_STATE="$S" timeout 35 bash "$A/sup/claim.sh" claim-repair-leased-v1 "$1" khalidWorks "$$") || return 1
  identity=$(printf '%s' "$result" | jq -cer '
    select(.holder | type == "object")
    | select(.token | type == "string")
  ') || return 1
  revision=$(jq -er --argjson claim "$identity" 'select(.holder == $claim.holder) | .revision' \
    "$S/.claim-lease-$1.json") || return 1
  identity=$(printf '%s' "$identity" | jq -cer --argjson revision "$revision" '. + {revision: $revision}') || return 1
  REVIEW_CLAIM_GENERATION=$(printf '%s' "$identity" | jq -er '.holder.claim_generation') || return 1
  REVIEW_CLAIM_REVISION=$revision
  REVIEW_CLAIM_TOKEN=$(printf '%s' "$identity" | jq -er '.token') || return 1
  REVIEW_CLAIM=$1
  REVIEW_CLAIM_IDENTITY=$identity
}
trap review_release EXIT
