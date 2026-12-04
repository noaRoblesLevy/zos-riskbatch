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
                                     STEP VALIDATE COBOL: checks positions,
                                                  RC 8 stops the run
                                     STEP ENGINE  BPXBATCH -> Python 3.9 + NumPy 1.18
                                                  VaR99 / ES97.5: HIST, NORMAL, MC-T5
                                                  rolling backtest + Kupiec test
                                     STEP RISKRC  REXX (IRXJCL) reads the report,
                                                  sets job RC: 0 = OK, 4 = limit alert
                                          |
                                    HLQ.RISK.REPORT
                                          |
                                    RISK (REXX command in TSO): dashboard,
                                    rerun, change limits
```

## Dashboard

![Risk by method and the EQUITY backtest](docs/dashboard-charts.png)

A Streamlit dashboard on the laptop downloads `HLQ.RISK.REPORT` and `HLQ.RISK.BTSERIES` through
Zowe CLI and has a button that submits RISKJOB on z/OS. It computes nothing itself: every number
on the page was produced by the batch on the mainframe. The backtest chart shows why the model
fails for EQUITY: the 250-day VaR line only steps down *after* the April 2025 sell-off.

```sh
pip install -r dashboard/requirements.txt
streamlit run dashboard/app.py
```

## The TSO command

```
READY
EX 'Z71814.RISK.EXEC(RISK)'

 RISKBATCH  end-of-day risk   as of 20261127         RETURN CODE 4
 ====================================================================
 BOOK     MAAT        VALUE       LIMIT  GEBRUIK
 --------------------------------------------------------------------
 EQUITY   VAR99       52,339      60,000     87% [########..] OK
          ES975       60,165      70,000     85% [########..] OK
 MACRO    VAR99       19,350      18,000    107% [##########] BREACH
          ES975       23,713      22,000    107% [##########] BREACH
 --------------------------------------------------------------------
 INPUT      7 geldig, 0 afgekeurd
 BACKTEST   EQUITY   HIST  15 van 7.3 verwacht  p=0.012  REJECT
 BACKTEST   MACRO    HIST  10 van 7.3 verwacht  p=0.340  GREEN
```

| Command | What it does |
|---|---|
| `RISK` | dashboard of the latest report, with limit usage bars |
| `RISK RUN` | submits RISKJOB, waits (bounded, max 90 s), shows the dashboard |
| `RISK LIMIT MACRO VAR99 25000` | changes a limit in `HLQ.RISK.LIMITS` |
| `RISK HELP` | usage |

Raising the MACRO limits clears both breaches, but the job still ends with RC 4: the EQUITY
backtest rejection is model risk, and **model risk is not fixed by raising a limit**.

## Input validation (COBOL)

`RISKVAL` runs first. It builds the set of valid tickers from `HLQ.RISK.PRICES` and checks every
position: book present, ticker present and priced, sign `+`/`-`, numeric quantity. Accepted
records go to `HLQ.RISK.POSVALID` (the only input the engine sees), rejects with a reason to
`HLQ.RISK.POSREJ` and into the report:

```
RISKVAL04W EQUITY   spy      +000000000100 TICKER ONBEKEND: GEEN KOERSEN IN PRICES
RISKVAL04W MACRO    TLT      +00000000ABCD AANTAL IS GEEN GETAL (KOLOM 20-31)
RISKVAL04W MACRO    GLD      0000000000100 AANTAL MOET MET + OF - BEGINNEN (KOLOM 19)
```

RC 0 all valid, RC 4 some rejected (the engine runs on the valid ones), RC 8 nothing valid
or an empty file: JCL `IF/THEN` skips the engine, so a risk number is never produced from
bad input. Every `READ` is followed by an explicit `FILE STATUS` check, because an I/O error
triggers neither `AT END` nor `NOT AT END` and would loop forever.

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
BACKTEST VAR99  729 DAYS  20240103 - 20261127
BOOK     METHOD  EXCEPT  EXPECT  KUPIEC LR  P-VALUE  LAST250  ZONE
------------------------------------------------------------------
EQUITY   HIST        15     7.3       6.31    0.012        4  REJECT
EQUITY   NORMAL      17     7.3       9.50    0.002        4  REJECT
MACRO    HIST        10     7.3       0.91    0.340        2  GREEN
MACRO    NORMAL      11     7.3       1.65    0.199        4  GREEN
...
RETURN CODE 4
```

And in the job log, readable by operations without opening the report:

```
$HASP395 Z71814RB ENDED - RC=0004
RISKRC04W MACRO    VAR99 HIST 19350.34 18000.00 BREACH
RISKRC04W MACRO    ES975 HIST 23712.53 22000.00 BREACH
RISKRC04W          EQUITY HIST 15 7.3 6.31 0.012 4 REJECT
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

### Backtesting

Every day from day 251 on, VaR99 is computed from the 250 returns before it (exposure at that
day's prices) and compared with the next day's actual P&L: 729 test days, no look-ahead.

- **Kupiec proportion-of-failures test**: likelihood ratio of the observed exception rate
  against 1%, chi-squared with 1 degree of freedom. Without SciPy on z/OS, the p-value uses
  `erfc(sqrt(LR/2))`; it matches `scipy.stats.chi2.sf` to four decimals.
- **Basel traffic light** over the last 250 days: 0-4 exceptions green, 5-9 yellow, 10+ red.

Result: the EQUITY book has **15 exceptions where 7.3 are expected**, and Kupiec rejects
historical VaR at the 5% level (p = 0.012). The exceptions cluster around
**1-5 August 2024** (yen carry-trade unwind) and **3-10 April 2025** (tariff sell-off).
A 250-day historical window reacts too slowly when volatility jumps; the delta-normal
model does even worse (17 exceptions). The MACRO book passes.

A rejected backtest on the limit method (`REJECT`) or a red zone (`RED`) is model risk and
also sets RC 4; `YELLOW` is shown as a warning.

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
HLQ=Z12345 ./deploy.sh              # your z/OS user id: data sets, uploads, COBOL compile
```

Then in TSO: `EX 'Z12345.RISK.EXEC(RISK)' 'RUN'`, or from the laptop:

```sh
zowe jobs submit data-set "Z12345.RISK.JCL(RISKJOB)" --wait-for-output
zowe zos-files view data-set "Z12345.RISK.REPORT"
```

Change `HLQ.RISK.LIMITS` or `HLQ.RISK.POSITION` and resubmit to see the return code change.

## Repository layout

```
tools/fetch_data.py   laptop: download prices, write fixed-width input records
deploy.sh             laptop: allocate data sets, upload data, JCL, REXX and USS scripts
jcl/RISKJOB.jcl       the batch job (3 steps)
jcl/RISKCOMP.jcl      compile + link of RISKVAL (deploy.sh runs it)
cobol/RISKVAL.cbl     COBOL input validation
zos/run.sh            USS: copy data sets to USS, run the engine, copy the report back
zos/engine.py         USS: risk engine (Python 3.9, NumPy 1.18, no SciPy)
rexx/RISKRC.rexx      REXX step: reads the report, sets the job return code
rexx/RISK.rexx        TSO command: dashboard, rerun, change limits
dashboard/app.py      Streamlit dashboard (Zowe CLI -> report + backtest series)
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

- [x] Rolling backtest of VaR99 with the Kupiec proportion-of-failures test
- [ ] Volatility-weighted (EWMA) historical VaR to react faster to regime changes
- [x] COBOL step that validates positions before the engine runs
- [x] REXX command in TSO to browse the report, rerun and change limits
- [x] Streamlit dashboard fed through Zowe CLI

Price data comes from Yahoo Finance via `yfinance` and is not included in this repository.
