# Watchdog observations and publication

The public watchdog retains startup, runtime state, checkpoint mutation and all
17 detector slots in their original order. Helpers for observations, publication
and deadline outcomes receive the public namespace at each call. Detector 4's
body is lifted into a cycling helper; checkpoint, catch, and completion remain
in the same guarded slot. Alerts and incident dictionaries remain shared; local
iteration variables are confined to the helper. No detector policy is changed.

`detector-lift.json` binds the exact original body before dedenting. The function
certificate then binds the helper extraction. Hosted watchdog fixtures exercise
actual alert publication, incident identity, unknown observations and deadlines.
