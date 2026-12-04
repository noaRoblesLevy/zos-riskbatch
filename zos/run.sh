#!/bin/sh
# RISKBATCH - wordt gestart door JCL (BPXBATCH). Kopieert de invoer-datasets
# naar USS, draait de risk engine en schrijft het rapport terug naar MVS.
# De exit code van de engine wordt de return code van de jobstap.

HLQ=${HLQ:-$(id -un | tr '[:lower:]' '[:upper:]')}
HOME_DIR=${RISK_HOME:-$HOME/riskbatch}
WORK=$HOME_DIR/work

# NumPy staat enkel bij Python 3.9; /etc/zprofile zet PYTHONHOME naar 3.14.
PY=/usr/lpp/IBM/cyp/v3r9/pyz
export PYTHONHOME=$PY
unset PYTHONPATH

mkdir -p "$WORK"
# dataset -> bestand voor de engine. POSVALID en POSREJ komen van de
# COBOL-stap RISKVAL: de engine rekent enkel met goedgekeurde posities.
for pair in PRICES:PRICES POSVALID:POSITION LIMITS:LIMITS POSREJ:REJECTS; do
  ds=${pair%%:*}; file=${pair##*:}
  if ! cp "//'$HLQ.RISK.$ds'" "$WORK/$file.txt"; then
    echo "RISK000E kan $HLQ.RISK.$ds niet lezen" >&2
    exit 12
  fi
done

rm -f "$WORK/REPORT.txt" "$WORK/BTSERIES.txt"   # nooit uitvoer van een vorige run doorgeven
"$PY/bin/python3" "$HOME_DIR/engine.py" "$WORK"
rc=$?

# Engine-RC 0 (binnen limiet) of 4 (limietmelding) = berekening gelukt.
# BPXBATCH zou exit 4 tonen als RC 1024 (exit x 256); daarom zet de
# REXX-stap RISKRC de RC van de job op basis van het rapport.
if [ $rc -ne 0 ] && [ $rc -ne 4 ]; then
  echo "RISK012E engine mislukt, exit $rc" >&2
  exit 12
fi
if [ ! -s "$WORK/REPORT.txt" ]; then
  echo "RISK012E engine schreef geen rapport" >&2
  exit 12
fi
cp "$WORK/REPORT.txt" "//'$HLQ.RISK.REPORT'" || exit 12
# dagreeksen van de backtest voor het dashboard (geen invloed op de RC)
if [ -s "$WORK/BTSERIES.txt" ]; then
  cp "$WORK/BTSERIES.txt" "//'$HLQ.RISK.BTSERIES'" ||
    echo "RISK004W kon $HLQ.RISK.BTSERIES niet schrijven" >&2
fi
echo "RISK999I engine klaar, rapport in $HLQ.RISK.REPORT (engine RC=$rc)"
exit 0
