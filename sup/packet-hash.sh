#!/bin/bash
# Lesson 158: normalized packet identity — sha256 of the packet without the lines the pilot itself adds when it re-queues
# (REQUEUED:, GATE-MERGED:). Any other edit (scope, gates the supervisor writes, text) changes the identity and needs a new receipt.
grep -vE '^(REQUEUED|GATE-MERGED):' "$1" | sha256sum | cut -d' ' -f1
