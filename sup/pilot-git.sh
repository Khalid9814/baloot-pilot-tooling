# Shared host-side boundary, also inherited by pilot helper shells.
git() { nice -n 15 python3 /home/khalid/work/baloot-autopilot3/sup/pilot_git.py "$@"; }
export -f git
export PATH=/home/khalid/work/baloot-autopilot3/sup/git-bin:$PATH
