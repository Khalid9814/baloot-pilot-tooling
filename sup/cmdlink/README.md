# Command worker source and standalone distribution

The 217-line embedded sync payload is now `sync-payload.sh`; the development
entry checks its digest before sourcing it. `source.read_cmdlink` expands only
that explicit, digest-bound include. A missing/corrupt declared member fails
closed. There is no lookup of historical Git bytes or live host fallback.

Landing assembles the override into the same standalone script as before. Both
expected companion identity and first-transition comparison use those emitted
bytes. Thus self-update, SSH payload matching and copied worker distribution do
not gain an external package dependency. `sync_dispatch` and source consumers
read the actual closure. The sealed `companion/` vendor source is untouched.

The extraction certificate records the pre-split worker identity and proves the
entry source and generated payload closure. The generated transport artifact is
47,043 bytes and 748 lines after the reviewed writer-safety update. It is built
from separately bounded source files, not tracked as a second editable source.
The implemented [S12 policy](../checks/S12.md) verifies this exact output
against the trusted historical blob, the authorized revision chain and current
source reconstruction. It is a separate exact-output exception, not a blanket
waiver for assembled tools. Existing sync assertions are retained and run on
hosted CI.
