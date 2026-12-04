#!/bin/sh
# Laptop -> z/OS: maakt datasets aan (indien nodig), uploadt data, scripts,
# JCL en REXX, en compileert het COBOL-programma.
# Gebruik (Git Bash):  ./deploy.sh      of      HLQ=Z12345 ./deploy.sh
set -e
export MSYS_NO_PATHCONV=1   # Git Bash mag /z/... niet naar een Windows-pad omzetten

HLQ=${HLQ:-Z71814}   # jouw z/OS-userid: de enige plaats waar het staat
USSDIR=/z/$(echo "$HLQ" | tr '[:upper:]' '[:lower:]')/riskbatch
cd "$(dirname "$0")"

exists() {
  zowe zos-files list data-set "$HLQ.$1" --rfj | grep -q "\"dsname\": \"$HLQ.$1\""
}
mkds() {  # naam  tracks
  exists "$1" || zowe zos-files create data-set-sequential "$HLQ.$1" \
    --record-format FB --record-length 80 --block-size 27920 \
    --size "${2}TRK" --secondary-space 2
}
mkpds() {
  exists "$1" || zowe zos-files create data-set-partitioned "$HLQ.$1" \
    --record-format FB --record-length 80 --block-size 27920 \
    --size 2TRK --secondary-space 1 --directory-blocks 5
}
upjcl() {  # member: @HLQ@ in de jobnaam vervangen door het userid
  mkdir -p build   # gegenereerde JCL (niet in git)
  sed "s/@HLQ@/$HLQ/g" "jcl/$1.jcl" > "build/$1.jcl"
  zowe zos-files upload file-to-data-set "build/$1.jcl" "$HLQ.RISK.JCL($1)"
}

echo "== datasets"
mkds RISK.PRICES 15
mkds RISK.POSITION 2
mkds RISK.LIMITS 2
mkds RISK.POSVALID 2
mkds RISK.POSREJ 2
mkds RISK.REPORT 2
mkds RISK.BTSERIES 8
mkpds RISK.JCL
mkpds RISK.EXEC
mkpds RISK.CBL
exists LOAD || { echo "FOUT: $HLQ.LOAD bestaat niet (load library nodig)"; exit 1; }

echo "== data, JCL, REXX, COBOL"
zowe zos-files upload file-to-data-set data/PRICES.txt   "$HLQ.RISK.PRICES"
zowe zos-files upload file-to-data-set data/POSITION.txt "$HLQ.RISK.POSITION"
zowe zos-files upload file-to-data-set data/LIMITS.txt   "$HLQ.RISK.LIMITS"
upjcl RISKJOB
upjcl RISKCOMP
zowe zos-files upload file-to-data-set rexx/RISKRC.rexx  "$HLQ.RISK.EXEC(RISKRC)"
zowe zos-files upload file-to-data-set rexx/RISK.rexx    "$HLQ.RISK.EXEC(RISK)"
zowe zos-files upload file-to-data-set cobol/RISKVAL.cbl "$HLQ.RISK.CBL(RISKVAL)"

echo "== USS"
zowe zos-files create uss-directory "$USSDIR" >/dev/null 2>&1 || true
zowe zos-files upload file-to-uss zos/run.sh    "$USSDIR/run.sh"
zowe zos-files upload file-to-uss zos/engine.py "$USSDIR/engine.py"

echo "== COBOL compileren (RISKCOMP)"
out=$(zowe zos-files list data-set "$HLQ.RISK.JCL" >/dev/null && \
      zowe jobs submit data-set "$HLQ.RISK.JCL(RISKCOMP)" --wait-for-output --rfj)
cc=$(echo "$out" | grep -o '"retcode": "[^"]*"' | head -1 | cut -d'"' -f4)
echo "RISKCOMP: $cc"
case "$cc" in
  "CC 0000"|"CC 0004") ;;   # 4 = enkel compiler-waarschuwingen
  *) echo "FOUT: compile mislukt, bekijk de joblog van RISKCOMP"; exit 1 ;;
esac
echo "deploy klaar: dien $HLQ.RISK.JCL(RISKJOB) in"
