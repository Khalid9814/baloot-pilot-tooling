#!/bin/bash
# The former issue runner had a separate claim, review and auto-merge lifecycle.
# The canonical timer/service invokes baloot.sh; never start another controller
# from this compatibility entrypoint (including when shadow is explicitly off).
printf '%s\n' 'autopilot.sh is retired; use the canonical baloot.sh service and its task admission workflow.' >&2
exit 0
