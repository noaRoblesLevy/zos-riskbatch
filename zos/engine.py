"""RISKBATCH engine - draait op z/OS USS onder Python 3.9 + NumPy 1.18.

Leest de vaste-kolombestanden die run.sh uit de datasets kopieerde,
berekent risicomaatstaven per book en schrijft REPORT.txt (LRECL 80).

Return codes (worden de RC van de jobstap):
  0  alles binnen limiet
  4  minstens een limiet overschreden
  12 invoerfout
"""
import sys
from pathlib import Path
from statistics import NormalDist  # inverse normale verdeling zonder SciPy

import numpy as np

RC_OK, RC_BREACH, RC_ERROR = 0, 4, 12

WINDOW = 250        # 1 handelsjaar aan rendementen
N_SIMS = 10000      # Monte Carlo-scenario's per book
T_DF = 5            # vrijheidsgraden Student-t (dikke staarten)
SEED = 20261130     # vaste seed: elke run geeft exact hetzelfde rapport
WARN_PCT = 0.90     # status WARN vanaf 90% van de limiet


def _ebcdic_codec():
    """IBM-1047 op z/OS; elders cp037 (zelfde letters, cijfers en - = . ).

    Zo kan de engine ook lokaal op de laptop getest worden.
    """
    import codecs
    try:
        import ebcdic  # noqa: F401  (registreert cp1047 waar het ontbreekt)
    except ImportError:
        pass
    for name in ("cp1047", "cp037"):
        try:
            return codecs.lookup(name).name
        except LookupError:
            continue
    raise LookupError("geen EBCDIC-codec beschikbaar")


EBCDIC = _ebcdic_codec()


# ---------------------------------------------------------------- invoer
def read_records(path):
    """Leest een bestand dat uit een MVS-dataset gekopieerd werd.

    cp levert EBCDIC (IBM-1047) of, bij een getagd bestand, ASCII op.
    We lezen binair en kiezen zelf de codepage: een record begint altijd
    met een cijfer of hoofdletter, en die liggen in ASCII onder 0x80 en in
    EBCDIC boven 0xC0.
    """
    raw = Path(path).read_bytes()
    enc = "ascii" if raw[:1] and raw[0] < 0x80 else EBCDIC
    return [r.rstrip() for r in raw.decode(enc).splitlines() if r.strip()]


def load_prices(path):
    """Geeft (datums, tickers, koersmatrix[dag, ticker])."""
    table = {}
    for r in read_records(path):
        day, ticker, close = r[0:8], r[9:17].strip(), float(r[18:30])
        table.setdefault(day, {})[ticker] = close
    days = sorted(table)
    tickers = sorted(table[days[0]])
    prices = np.array([[table[d][t] for t in tickers] for d in days])
    return days, tickers, prices


def load_positions(path):
    """Geeft {book: {ticker: aantal}}."""
    books = {}
    for r in read_records(path):
        book, ticker, qty = r[0:8].strip(), r[9:17].strip(), int(r[18:31])
        books.setdefault(book, {})[ticker] = books.get(book, {}).get(ticker, 0) + qty
    return books


def load_limits(path):
    """Geeft {(book, maatstaf): limiet_usd}."""
    return {(r[0:8].strip(), r[9:14].strip()): float(r[15:30])
            for r in read_records(path)}


# ---------------------------------------------------------------- risico
# Conventie: P&L is positief bij winst; VaR en ES zijn positieve verliesbedragen.

def exposures(prices, tickers, positions):
    """Dollarblootstelling per ticker vandaag: aantal * laatste koers."""
    return np.array([positions.get(t, 0) * prices[-1, i]
                     for i, t in enumerate(tickers)])


def simple_returns(prices):
    """Dagrendementen r_t = P_t / P_(t-1) - 1, vorm (dagen-1, tickers)."""
    return prices[1:] / prices[:-1] - 1.0


def historical_var(pnl, level=0.99):
    """Historische simulatie: het (1-level)-kwantiel van de P&L-reeks."""
    return -np.quantile(pnl, 1.0 - level)


def expected_shortfall(pnl, level=0.975):
    """Gemiddeld verlies op de dagen die slechter zijn dan de VaR op dit niveau.

    VaR zegt waar de staart begint; ES zegt hoe diep hij gemiddeld is.
    """
    cutoff = np.quantile(pnl, 1.0 - level)
    return -pnl[pnl <= cutoff].mean()


def parametric_var(returns, expo, level=0.99):
    """Variantie-covariantie (delta-normaal), gemiddelde rendement = 0.

    sigma_book = sqrt(e' S e)  met S de covariantiematrix van de rendementen
    VaR        = z_level * sigma_book
    """
    cov = np.cov(returns, rowvar=False)
    sigma = float(np.sqrt(expo @ cov @ expo))
    return NormalDist().inv_cdf(level) * sigma


def parametric_es(returns, expo, level=0.975):
    """ES onder normaliteit: sigma * phi(z) / (1 - level)."""
    cov = np.cov(returns, rowvar=False)
    sigma = float(np.sqrt(expo @ cov @ expo))
    z = NormalDist().inv_cdf(level)
    return sigma * NormalDist().pdf(z) / (1.0 - level)


def monte_carlo_pnl(returns, expo, n=N_SIMS, df=T_DF, seed=SEED):
    """Gesimuleerde P&L met correlaties en dikke staarten (multivariate t).

    1. Cholesky: S = L L'. Als Z onafhankelijk N(0,1) is, heeft Z L' covariantie S.
    2. Delen door sqrt(W/df), W ~ chi2(df), maakt er een t-verdeling van.
    3. Factor sqrt((df-2)/df) zet de variantie terug op S, zodat het verschil
       met de normale VaR enkel uit de staartvorm komt, niet uit meer volatiliteit.
    """
    cov = np.cov(returns, rowvar=False)
    chol = np.linalg.cholesky(cov)
    rng = np.random.default_rng(seed)
    z = rng.standard_normal((n, len(expo)))
    w = rng.chisquare(df, size=(n, 1))
    sim = (z @ chol.T) / np.sqrt(w / df) * np.sqrt((df - 2.0) / df)
    return sim @ expo


# ---------------------------------------------------------------- backtest
def backtest(prices, tickers, positions, method, level=0.99, window=WINDOW):
    """Doorschuivende backtest van de 1-daagse VaR.

    Voor elke testdag t: VaR uit de `window` rendementen ervoor, met de
    blootstelling op dag t (zelfde aantallen, koers van die dag). Daarna de
    werkelijke P&L van dag t+1 ernaast. Overschrijding = verlies > VaR.
    Geeft (pnl, var): twee arrays per testdag, oudste dag eerst.
    Overschrijding op dag i:  pnl[i] < -var[i].
    """
    rets = simple_returns(prices)
    qty = np.array([positions.get(t, 0) for t in tickers], dtype=float)
    pnl, var = [], []
    for t in range(window, len(rets)):
        past = rets[t - window:t]
        expo = qty * prices[t]          # prices[t] = koers bij aanvang van rets[t]
        if method == "HIST":
            var.append(historical_var(past @ expo, level))
        else:
            var.append(parametric_var(past, expo, level))
        pnl.append(rets[t] @ expo)
    return np.array(pnl), np.array(var)


def kupiec_pof(exceptions, days, p=0.01):
    """Kupiec proportion-of-failures test.

    H0: de echte overschrijdingskans is p (het model is juist gekalibreerd).
    LR = -2 ln[ (1-p)^(T-x) p^x ] + 2 ln[ (1-x/T)^(T-x) (x/T)^x ]
    Onder H0 is LR chi-kwadraat met 1 vrijheidsgraad; verwerp bij LR > 3.841
    (5%). Voor 1 vrijheidsgraad geldt p-waarde = erfc(sqrt(LR/2)).
    Geeft (LR, p-waarde).
    """
    import math
    x, T = exceptions, days

    def loglik(prob):
        # 0 * ln(0) = 0: anders crasht het bij x = 0 of x = T
        a = (T - x) * math.log(1.0 - prob) if x < T else 0.0
        b = x * math.log(prob) if x > 0 else 0.0
        return a + b

    lr = max(0.0, -2.0 * (loglik(p) - loglik(x / T)))
    return lr, math.erfc(math.sqrt(lr / 2.0))


def basel_zone(exceptions_250):
    """Basel traffic light voor VaR99 over 250 dagen."""
    if exceptions_250 <= 4:
        return "GREEN"
    if exceptions_250 <= 9:
        return "YELLOW"
    return "RED"


def check_backtest(lr_pvalue, zone):
    """Modelstatus voor het rapport en de RC (enkel getoetst voor HIST).

    REJECT : Kupiec verwerpt het model op 5% (te veel of te weinig hits)
    RED    : Basel rode zone, toezichthouder zou het model afkeuren
    Beide zijn modelrisico: operations moet het zien, dus RC 4.
    YELLOW is een waarschuwing (RC 0).
    """
    if zone == "RED":
        return "RED", RC_BREACH
    if lr_pvalue < 0.05:
        return "REJECT", RC_BREACH
    return zone, RC_OK


# ---------------------------------------------------------------- limieten
def check_limit(value, limit):
    """Vergelijkt een risicomaatstaf met zijn limiet.

    value : berekende maatstaf in USD (positief = verlies), bv. VaR99 = 19350.34
    limit : limiet in USD uit HLQ.RISK.LIMITS, of None als er geen limiet is

    Geeft (status, rc) terug:
      status : tekst voor het rapport, max 8 tekens (bv. "OK", "BREACH")
      rc     : RC_OK of RC_BREACH; main() neemt het maximum over alle regels,
               en dat wordt de return code van de jobstap in SDSF.
    """
    # Geen limiet = controlegat: risico dat niemand bewaakt. Operations moet
    # dat zien, dus zelfde RC als een overschrijding.
    if limit is None:
        return "NOLIMIT", RC_BREACH
    if value > limit:
        return "BREACH", RC_BREACH
    # Vroege waarschuwing voor de desk; geen alarm voor operations (RC 0).
    if value >= WARN_PCT * limit:
        return "WARN", RC_OK
    return "OK", RC_OK


# ---------------------------------------------------------------- rapport
def write_report(path, lines):
    for ln in lines:
        if len(ln) > 80:
            raise ValueError("rapportregel > 80 tekens: " + ln)
    # cp naar een MVS-dataset verwacht EBCDIC; \n wordt 0x15 = recordeinde.
    Path(path).write_bytes(("\n".join(lines) + "\n").encode(EBCDIC))


def main(work):
    work = Path(work)
    days, tickers, prices = load_prices(work / "PRICES.txt")
    books = load_positions(work / "POSITION.txt")
    limits = load_limits(work / "LIMITS.txt")
    # Afgekeurde posities van de COBOL-stap (bestaat niet bij een lokale test)
    rej_file = work / "REJECTS.txt"
    rejects = read_records(rej_file) if rej_file.exists() else []

    window = prices[-(WINDOW + 1):]
    rets = simple_returns(window)
    rule = "-" * 66
    rc = RC_OK
    n_ok = sum(len(b) for b in books.values())
    lines = ["RISKBATCH  END-OF-DAY RISK REPORT  AS OF " + days[-1],
             "=" * 66,
             "INPUT VALIDATION (COBOL RISKVAL) %4d ACCEPTED %4d REJECTED  %s"
             % (n_ok, len(rejects), "REJECTED" if rejects else "OK")]
    for r in rejects:                      # origineel record + reden
        lines.append("  " + r.rstrip()[:78])
    if rejects:
        rc = RC_BREACH                     # afgekeurde invoer: operations moet kijken
    lines += [rule,
              "BOOK     MEASURE METHOD      VALUE (USD)    LIMIT (USD)  STATUS",
              rule]
    for book in sorted(books):
        expo = exposures(window, tickers, books[book])
        hist = rets @ expo                      # 250 historische P&L-dagen
        mc = monte_carlo_pnl(rets, expo)        # 10.000 gesimuleerde dagen
        rows = [
            ("VAR99", "HIST", historical_var(hist, 0.99)),
            ("VAR99", "NORMAL", parametric_var(rets, expo, 0.99)),
            ("VAR99", "MC-T5", historical_var(mc, 0.99)),
            ("ES975", "HIST", expected_shortfall(hist, 0.975)),
            ("ES975", "NORMAL", parametric_es(rets, expo, 0.975)),
            ("ES975", "MC-T5", expected_shortfall(mc, 0.975)),
        ]
        lines.append("%-8s GROSS EXPOSURE %14.2f" % (book, np.abs(expo).sum()))
        for measure, method, value in rows:
            # Limieten worden getoetst op de historische methode (zoals FRTB
            # voor ES); de andere methodes staan er ter vergelijking.
            if method == "HIST":
                limit = limits.get((book, measure))
                status, line_rc = check_limit(value, limit)
                rc = max(rc, line_rc)
                lim_txt = "-" if limit is None else "%.2f" % limit
            else:
                status, lim_txt = "", ""
            lines.append("%-8s %-7s %-7s %14.2f %14s  %s"
                         % ("", measure, method, value, lim_txt, status))
        lines.append(rule)

    # Backtest over alle beschikbare dagen (niet enkel het laatste venster).
    n_test = len(prices) - 1 - WINDOW
    lines += ["BACKTEST VAR99  %d DAYS  %s - %s"
              % (n_test, days[WINDOW + 1], days[-1]),
              "BOOK     METHOD  EXCEPT  EXPECT  KUPIEC LR  P-VALUE  LAST250  ZONE",
              rule]
    series = []     # dagreeksen voor RISK.BTSERIES (dashboard)
    test_days = days[WINDOW + 1:]
    for book in sorted(books):
        bt = {m: backtest(prices, tickers, books[book], m)
              for m in ("HIST", "NORMAL")}
        pnl = bt["HIST"][0]
        for i, day in enumerate(test_days):
            series.append("%-8s %s %+015.2f %015.2f %015.2f"
                          % (book, day, pnl[i], bt["HIST"][1][i],
                             bt["NORMAL"][1][i]))
        for method in ("HIST", "NORMAL"):
            m_pnl, m_var = bt[method]
            hits = m_pnl < -m_var
            x, x250 = int(hits.sum()), int(hits[-WINDOW:].sum())
            lr, pval = kupiec_pof(x, len(hits), 0.01)
            zone, line_rc = check_backtest(pval, basel_zone(x250))
            if method == "HIST":    # enkel de limietmethode bepaalt de RC
                rc = max(rc, line_rc)
            lines.append("%-8s %-7s %6d %7.1f %10.2f %8.3f %8d  %s"
                         % (book, method, x, 0.01 * len(hits), lr, pval,
                            x250, zone))
    lines.append(rule)
    lines += ["WINDOW %d DAYS | MC %d SIMS, STUDENT-T DF=%d, SEED %d"
              % (WINDOW, N_SIMS, T_DF, SEED),
              "LIMITS CHECKED ON HIST; NORMAL AND MC-T5 FOR COMPARISON",
              "RETURN CODE %d" % rc]
    write_report(work / "REPORT.txt", lines)
    write_report(work / "BTSERIES.txt", series)
    print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
