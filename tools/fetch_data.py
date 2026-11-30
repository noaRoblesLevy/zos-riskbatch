"""Laptop-kant: haalt dagkoersen op en schrijft de drie invoerbestanden
in vaste-kolomformaat (LRECL 80), klaar om naar z/OS-datasets te uploaden.

Gebruik:  python tools/fetch_data.py
Uitvoer:  data/PRICES.txt, data/POSITION.txt, data/LIMITS.txt
"""
from pathlib import Path

import yfinance as yf

TICKERS = ["SPY", "QQQ", "JPM", "XOM", "TLT", "GLD"]
START = "2023-01-01"
OUT = Path(__file__).resolve().parent.parent / "data"

# Voorbeeldportefeuille: twee "books" zoals op een tradingdesk.
POSITIONS = [
    ("EQUITY", "SPY", 1500),
    ("EQUITY", "QQQ", 800),
    ("EQUITY", "JPM", 1200),
    ("EQUITY", "XOM", 2000),
    ("MACRO", "TLT", 4000),
    ("MACRO", "GLD", 1500),
    ("MACRO", "QQQ", -500),   # short als hedge
]

# Limieten per book (USD, 1-daags).
LIMITS = [
    ("EQUITY", "VAR99", 60_000.00),
    ("EQUITY", "ES975", 70_000.00),
    ("MACRO", "VAR99", 18_000.00),
    ("MACRO", "ES975", 22_000.00),
]


def rec(text: str) -> str:
    """Eén record: precies 80 tekens, zoals een FB/80-dataset verwacht."""
    if len(text) > 80:
        raise ValueError(f"record langer dan 80 tekens: {text!r}")
    return text.ljust(80)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    closes = yf.download(TICKERS, start=START, auto_adjust=True, progress=False)["Close"]
    closes = closes.dropna()  # enkel dagen waarop alle assets een koers hebben

    lines = []
    for day, row in closes.iterrows():
        for t in TICKERS:
            lines.append(rec(f"{day:%Y%m%d} {t:<8} {row[t]:012.4f}"))
    (OUT / "PRICES.txt").write_text("\n".join(lines) + "\n", encoding="ascii")

    pos = [rec(f"{b:<8} {t:<8} {q:+013d}") for b, t, q in POSITIONS]
    (OUT / "POSITION.txt").write_text("\n".join(pos) + "\n", encoding="ascii")

    lim = [rec(f"{b:<8} {m:<5} {v:015.2f}") for b, m, v in LIMITS]
    (OUT / "LIMITS.txt").write_text("\n".join(lim) + "\n", encoding="ascii")

    print(f"{len(closes)} dagen x {len(TICKERS)} tickers = {len(lines)} records "
          f"({closes.index[0]:%Y-%m-%d} t/m {closes.index[-1]:%Y-%m-%d})")


if __name__ == "__main__":
    main()
