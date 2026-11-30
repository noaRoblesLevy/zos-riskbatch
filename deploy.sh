#!/bin/sh
# Laptop -> z/OS: maakt datasets aan (indien nodig), uploadt data, scripts en JCL.
# Gebruik (Git Bash):  ./deploy.sh
set -e
export MSYS_NO_PATHCONV=1   # Git Bash mag /z/... niet naar een Windows-pad omzetten

HLQ=${HLQ:-Z71814}   # jouw z/OS-userid: de enige plaats waar het staat
USSDIR=/z/$(echo "$HLQ" | tr '[:upper:]' '[:lower:]')/riskbatch
cd "$(dirname "$0")"

mkds() {  # naam  tracks
  if ! zowe zos-files list data-set "$HLQ.$1" --rfj | grep -q "\"dsname\": \"$HLQ.$1\""; then
    zowe zos-files create data-set-sequential "$HLQ.$1" --record-format FB \
      --record-length 80 --block-size 27920 --size "${2}TRK" --secondary-space 2
  fi
}
mkpds() {
  if ! zowe zos-files list data-set "$HLQ.$1" --rfj | grep -q "\"dsname\": \"$HLQ.$1\""; then
    zowe zos-files create data-set-partitioned "$HLQ.$1" --record-format FB \
      --record-length 80 --block-size 27920 --size 2TRK --secondary-space 1 \
      --directory-blocks 5
  fi
}

mkds RISK.PRICES 15
mkds RISK.POSITION 2
mkds RISK.LIMITS 2
mkds RISK.REPORT 2
mkpds RISK.JCL
mkpds RISK.EXEC

zowe zos-files upload file-to-data-set data/PRICES.txt    "$HLQ.RISK.PRICES"
zowe zos-files upload file-to-data-set data/POSITION.txt "$HLQ.RISK.POSITION"
zowe zos-files upload file-to-data-set data/LIMITS.txt    "$HLQ.RISK.LIMITS"
mkdir -p build   # gegenereerde JCL met jouw userid (niet in git)
sed "s/@HLQ@/$HLQ/g" jcl/RISKJOB.jcl > build/RISKJOB.jcl
zowe zos-files upload file-to-data-set build/RISKJOB.jcl "$HLQ.RISK.JCL(RISKJOB)"
zowe zos-files upload file-to-data-set rexx/RISKRC.rexx   "$HLQ.RISK.EXEC(RISKRC)"

zowe zos-files create uss-directory "$USSDIR" >/dev/null 2>&1 || true
zowe zos-files upload file-to-uss zos/run.sh    "$USSDIR/run.sh"
zowe zos-files upload file-to-uss zos/engine.py "$USSDIR/engine.py"
echo "deploy klaar"
