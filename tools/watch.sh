#!/bin/zsh
# Watches one run and says at once what needs a person: the lid, sleep, power, a lost connection, a week that didn't come.
#     zsh tools/watch.sh RUN_ID [seconds a week may take, 170 in practice and 320 in a graded run]
# Week 2 comes about six minutes after week 1, so the first gap may be three times as long.
# Practice run 16: the lid was closed in week 10, the Mac slept twice, and weeks 11 and 13 were never played.
cd "${0:A:h}/.."
R=$1; MAX=${2:-170}; N=0; LAST=$(date +%s); BEAT=$LAST; LATE=0; LID=No; SEEN=$(wc -l < logs/desk.log)
while true; do
  NOW=$(date +%s)
  (( NOW - BEAT > 20 )) && echo "THE MAC SLEPT for about $((NOW - BEAT)) s: open the lid"
  BEAT=$NOW
  L=$(ioreg -r -k AppleClamshellState | awk -F'= ' '/"AppleClamshellState"/{print $2; exit}')
  [[ $L != $LID ]] && { echo "lid closed: $L"; LID=$L; }
  T=$(wc -l < logs/desk.log)
  (( T > SEEN )) && sed -n "$((SEEN + 1)),${T}p" logs/desk.log | grep -E " ERROR |Traceback|connection lost" | cut -c1-200
  SEEN=$T
  W=$(ls runs/$R 2>/dev/null | grep -c '^week-')
  (( W > N )) && { N=$W; LAST=$NOW; LATE=0; case $N in 1|5|9|13) echo "$N weeks played";; esac; }
  (( NOW - LAST > (N < 2 ? 3 * MAX : MAX) && ! LATE && N < 13 )) && { echo "NO NEW WEEK for $((NOW - LAST)) s, $N played"; LATE=1; }
  [[ -f runs/$R/outcome.json ]] && { echo "QUARTER OVER, $N weeks played"; exit; }
  pgrep -f "[Pp]ython run.py" > /dev/null || { echo "DESK PROCESS GONE"; exit; }
  sleep 5
done
