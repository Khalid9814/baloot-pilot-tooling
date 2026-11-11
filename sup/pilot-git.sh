# Host-shell scope only. Never export functions or alter descendant PATH.
# Live launch sites remain disabled until separate non-author qualification.
git() { nice -n 15 python3 /home/khalid/work/baloot-autopilot3/sup/pilot_git.py "$@"; }
gh() { nice -n 15 python3 /home/khalid/work/baloot-autopilot3/sup/pilot_git.py --gh "$@"; }
