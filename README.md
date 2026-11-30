# RISKBATCH: an end-of-day market risk batch on z/OS

A nightly risk run, built the way banks actually run them: positions and prices live in
**z/OS data sets**, a **JCL batch job** computes Value at Risk and Expected Shortfall per
trading book with **Python + NumPy on the mainframe**, and the **job's return code is the
alarm** when a risk limit is breached.

Built for the IBM Z Xplore *Grand Challenge* (Computersystemen 3, Karel de Grote University
of Applied Sciences).

```
Laptop                              z/OS
------                              ----
tools/fetch_data.py  --Zowe CLI-->  HLQ.RISK.PRICES     (FB/80, fixed columns)
                                    HLQ.RISK.POSITION
                                    HLQ.RISK.LIMITS
                                          |
                                    RISKJOB (JCL)
                                     STEP ENGINE  BPXBATCH -> Python 3.9 + NumPy 1.18
                                                  VaR99 / ES97.5: HIST, NORMAL, MC-T5
                                     STEP RISKRC  REXX (IRXJCL) reads the report,
                                                  sets job RC: 0 = OK, 4 = limit alert
                                          |
                                    HLQ.RISK.REPORT
```

## Sample report

```
RISKBATCH  END-OF-DAY RISK REPORT  AS OF 20261127
==================================================================
BOOK     MEASURE METHOD      VALUE (USD)    LIMIT (USD)  STATUS
------------------------------------------------------------------
EQUITY   GROSS EXPOSURE     2321184.00
         VAR99   HIST          52339.14       60000.00  OK
         VAR99   NORMAL        46588.63
         VAR99   MC-T5         52395.63
         ES975   HIST          60164.88       70000.00  OK
         ES975   NORMAL        46818.03
         ES975   MC-T5         52953.79
------------------------------------------------------------------
MACRO    GROSS EXPOSURE     1152175.00
         VAR99   HIST          19350.34       18000.00  BREACH
         ...
RETURN CODE 4
```

And in the job log, readable by operations without opening the report:

```
$HASP395 Z71814RB ENDED - RC=0004
RISKRC04W MACRO    VAR99 HIST 19350.34 18000.00 BREACH
RISKRC04W MACRO    ES975 HIST 23712.53 22000.00 BREACH
```

## Risk methodology

| Method | How | Why it is there |
|---|---|---|
| **HIST** | Historical simulation: today's positions replayed over the last 250 trading days | Model-free; limits are checked on this method |
| **NORMAL** | Variance-covariance (delta-normal), sigma = sqrt(e' S e) | Fast closed form, shows what a bell curve assumes |
| **MC-T5** | 10,000 scenarios from a multivariate Student-t (df = 5) via Cholesky, rescaled to keep the same covariance | Correlations plus fat tails |

What the numbers show for the EQUITY book: historical VaR is **12% above** the normal VaR,
and the Student-t Monte Carlo lands almost exactly on the historical figure. Real returns
have fatter tails than a normal distribution, and a delta-normal model underestimates this
book's 1-day risk by about USD 6,000.

Expected Shortfall at 97.5% is reported next to VaR 99% because that is the FRTB (Basel)
choice: under normality both are about 2.33 sigma, but ES also sees how deep the tail goes.

The Monte Carlo uses a fixed seed (NumPy `default_rng`, PCG64): the mainframe (NumPy 1.18)
and a laptop (NumPy 2.4) produce the **same report to the cent**.

### Limit logic

| Situation | Status | RC |
|---|---|---|
| No limit defined for a book | `NOLIMIT` | 4 (unmonitored risk is a control gap) |
| Above limit | `BREACH` | 4 |
| At or above 90% of limit | `WARN` | 0 (early warning for the desk) |
| Otherwise | `OK` | 0 |

## Running it

Requirements: Zowe CLI with a working `zosmf` profile, Python 3 with `yfinance` on the laptop.

```sh
python tools/fetch_data.py          # prices since 2023 for SPY QQQ JPM XOM TLT GLD
HLQ=Z12345 ./deploy.sh              # your z/OS user id; creates data sets, uploads everything
zowe jobs submit data-set "Z12345.RISK.JCL(RISKJOB)" --wait-for-output
zowe zos-files view data-set "Z12345.RISK.REPORT"
```

Change `HLQ.RISK.LIMITS` or `HLQ.RISK.POSITION` and resubmit to see the return code change.

## Repository layout

```
tools/fetch_data.py   laptop: download prices, write fixed-width input records
deploy.sh             laptop: allocate data sets, upload data, JCL, REXX and USS scripts
jcl/RISKJOB.jcl       the batch job (2 steps)
zos/run.sh            USS: copy data sets to USS, run the engine, copy the report back
zos/engine.py         USS: risk engine (Python 3.9, NumPy 1.18, no SciPy)
rexx/RISKRC.rexx      REXX step: reads the report, sets the job return code
```

## Things the mainframe taught me

- **BPXBATCH returns exit status x 256.** A shell `exit 4` shows up as `RC=1024`. The USS
  step therefore only reports success (0) or failure (12); a REXX step sets the business RC.
- **DD statements enqueue data sets at job start.** A `DD` for the report in step 2 blocked
  the USS `cp` in step 1 from writing it (`EDC5061I`). The REXX step allocates the report
  dynamically with `BPXWDYN` instead.
- **Data set qualifiers are at most 8 characters.** `RISK.POSITIONS` fails with a bare
  "Dynamic allocation Error".
- **The default `python3` (3.14) has no NumPy**; NumPy 1.18 lives with Python 3.9, which
  only starts after resetting `PYTHONHOME`/`PYTHONPATH` that the system profile points at 3.14.
  Nothing is installed: no venv, no pip, per the system's rules.
- **EBCDIC record ends:** in IBM-1047 `\n` is `0x15`, which `cp` turns into record
  boundaries.

## Roadmap

- [ ] Rolling backtest of VaR99 with the Kupiec proportion-of-failures test
- [ ] COBOL step that validates positions before the engine runs
- [ ] REXX command in TSO to browse the report
- [ ] Streamlit dashboard fed through Zowe CLI

Price data comes from Yahoo Finance via `yfinance` and is not included in this repository.
