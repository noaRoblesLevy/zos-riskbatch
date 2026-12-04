"""RISKBATCH dashboard - laptop-kant.

Haalt RISK.REPORT en RISK.BTSERIES via Zowe CLI van z/OS en toont ze.
Een knop dient RISKJOB in op de mainframe. Alle cijfers komen van z/OS:
het dashboard rekent zelf niets uit, het leest en toont.

Start:  streamlit run dashboard/app.py
"""
import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

CACHE = Path(__file__).resolve().parent / ".cache"

# Referentiepalet (dataviz-skill, licht). Gevalideerd: slots 1-3 slagen voor
# CVD en normaal zicht; oranje en aqua < 3:1 contrast, daarom staan er
# waardelabels op de staven en is er een tabelweergave.
METHOD_COLOR = {"HIST": "#257de0", "NORMAL": "#f47230", "MC-T5": "#00b894"}
CRITICAL = "#dc3c3d"
GOOD = "#0aac23"
WARNING = "#fbb315"
INK, INK2 = "#191919", "#666666"
GRID, AXIS, PNL_BAR = "#e7e7e7", "#c2c2c2", "#c2c2c2"

# Marktgebeurtenissen die de overschrijdingen verklaren (enkel als er in dat
# venster echt overschrijdingen zijn, wordt het label getoond).
EVENTS = [("2024-08-01", "2024-08-05", "Yen carry-trade unwind"),
          ("2025-04-03", "2025-04-10", "Tariff sell-off")]


# ------------------------------------------------------------- Zowe-laag
def zowe(*args, timeout=300):
    exe = shutil.which("zowe")
    if exe is None:
        raise RuntimeError("Zowe CLI not found on PATH")
    res = subprocess.run([exe, *args], capture_output=True, text=True,
                         timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip())
    return res.stdout


def fetch(hlq):
    """Download het rapport en de backtestreeksen naar de lokale cache."""
    CACHE.mkdir(exist_ok=True)
    for ds in ("REPORT", "BTSERIES"):
        zowe("zos-files", "download", "data-set", f"{hlq}.RISK.{ds}",
             "-f", str(CACHE / f"{ds}.txt"))
    (CACHE / "fetched.txt").write_text(datetime.now().isoformat(timespec="seconds"))


def run_job(hlq):
    """Dien RISKJOB in, wacht op de uitvoer, geef (jobid, retcode)."""
    out = zowe("jobs", "submit", "data-set", f"{hlq}.RISK.JCL(RISKJOB)",
               "--wait-for-output", "--rfj", timeout=600)
    data = json.loads(out)["data"]
    return data.get("jobid"), data.get("retcode")


# ------------------------------------------------------------- parsers
def parse_report(text):
    """Leest het vaste-kolomrapport van de engine."""
    lines = [l.rstrip() for l in text.splitlines()]
    rep = {"asof": lines[0].split()[-1], "rc": None, "accepted": 0,
           "rejected": 0, "rejects": [], "measures": [], "backtest": []}
    book, section = None, "head"
    for l in lines:
        w = l.split()
        if not w:
            continue
        if l.startswith("INPUT VALIDATION"):
            rep["accepted"], rep["rejected"] = int(w[4]), int(w[6])
            section = "rejects"
        elif section == "rejects" and l.startswith("  "):
            rep["rejects"].append({"record": l[2:33].rstrip(),
                                   "reason": l[35:].strip()})
        elif len(w) > 2 and w[1] == "GROSS":
            book, section = w[0], "measures"
        elif section == "measures" and w[0] in ("VAR99", "ES975"):
            rep["measures"].append({
                "book": book, "measure": w[0], "method": w[1],
                "value": float(w[2]),
                "limit": float(w[3]) if len(w) > 3 and w[3] != "-" else None,
                "status": w[4] if len(w) > 4 else ""})   # NORMAL/MC-T5: geen
        elif l.startswith("BACKTEST"):
            section = "backtest"
        elif section == "backtest" and len(w) == 8 and w[1] in ("HIST", "NORMAL"):
            rep["backtest"].append({
                "book": w[0], "method": w[1], "exceptions": int(w[2]),
                "expected": float(w[3]), "kupiec_lr": float(w[4]),
                "p_value": float(w[5]), "last_250": int(w[6]), "status": w[7]})
        elif l.startswith("RETURN CODE"):
            rep["rc"] = int(w[2])
    return rep


def parse_series(text):
    rows = []
    for l in text.splitlines():
        w = l.split()
        if len(w) == 5:
            rows.append((w[0], pd.to_datetime(w[1]), float(w[2]),
                         float(w[3]), float(w[4])))
    return pd.DataFrame(rows, columns=["book", "date", "pnl",
                                       "var_hist", "var_normal"])


# ------------------------------------------------------------- grafieken
def base_layout(fig, title, height=360):
    fig.update_layout(
        title=dict(text=title, font=dict(size=15, color=INK), x=0, xanchor="left"),
        height=height, margin=dict(l=64, r=16, t=56, b=40),
        paper_bgcolor="#ffffff", plot_bgcolor="#ffffff",
        font=dict(color=INK2, size=12),
        legend=dict(orientation="h", y=1.02, yanchor="bottom", x=1,
                    xanchor="right", font=dict(color=INK2)),
        hoverlabel=dict(bgcolor="#ffffff", font_color=INK))
    fig.update_xaxes(showgrid=False, linecolor=AXIS, ticks="outside",
                     tickcolor=AXIS)
    fig.update_yaxes(gridcolor=GRID, zeroline=True, zerolinecolor=AXIS,
                     tickformat=",.0f")
    return fig


def methods_chart(m, book):
    """VaR99 en ES97.5 per methode voor een book, limiet als stippellijn."""
    df = m[m.book == book]
    fig = go.Figure()
    for method, color in METHOD_COLOR.items():
        d = df[df.method == method]
        fig.add_bar(name=method, x=d.measure, y=d.value, marker_color=color,
                    marker_cornerradius=4, text=[f"{v:,.0f}" for v in d.value],
                    textposition="inside", insidetextanchor="end",
                    textfont=dict(color="#ffffff", size=12),
                    hovertemplate=f"{method}<br>%{{x}}: %{{y:,.0f}} USD<extra></extra>")
    ticks = []
    for i, measure in enumerate(("VAR99", "ES975")):
        lim = df[(df.measure == measure) & df.limit.notna()].limit
        if len(lim):
            # limiet als stippellijn achter de staven; het bedrag staat in het
            # as-label, zodat het nooit met een waardelabel kan botsen
            fig.add_shape(type="line", xref="x", yref="y", x0=i - 0.45,
                          x1=i + 0.45, y0=lim.iloc[0], y1=lim.iloc[0],
                          line=dict(color=INK, width=2, dash="dash"),
                          layer="below")
            ticks.append(f"<b>{measure}</b><br>limit {lim.iloc[0]:,.0f} (dashed)")
        else:
            ticks.append(f"<b>{measure}</b><br>no limit")
    fig.update_xaxes(tickvals=["VAR99", "ES975"], ticktext=ticks)
    fig.update_layout(barmode="group", bargap=0.35, bargroupgap=0.06)
    base_layout(fig, f"{book}: 1-day risk by method (USD)")
    fig.update_yaxes(rangemode="tozero")
    return fig


def backtest_chart(s, book):
    """Dagelijkse P&L tegenover -VaR; overschrijdingen van HIST gemarkeerd."""
    d = s[s.book == book]
    hits = d[d.pnl < -d.var_hist]
    fig = go.Figure()
    fig.add_bar(name="Daily P&L", x=d.date, y=d.pnl, marker_color=PNL_BAR,
                marker_line_width=0,
                hovertemplate="P&L %{y:,.0f}<extra></extra>")
    fig.add_scatter(name="-VaR99 HIST", x=d.date, y=-d.var_hist, mode="lines",
                    line=dict(color=METHOD_COLOR["HIST"], width=2),
                    hovertemplate="-VaR HIST %{y:,.0f}<extra></extra>")
    fig.add_scatter(name="-VaR99 NORMAL", x=d.date, y=-d.var_normal,
                    mode="lines",
                    line=dict(color=METHOD_COLOR["NORMAL"], width=2),
                    hovertemplate="-VaR NORMAL %{y:,.0f}<extra></extra>")
    fig.add_scatter(name=f"Exception (HIST): {len(hits)}", x=hits.date,
                    y=hits.pnl, mode="markers",
                    marker=dict(color=CRITICAL, size=9,
                                line=dict(color="#ffffff", width=2)),
                    hovertemplate="Exception %{y:,.0f}<extra></extra>")
    for start, end, label in EVENTS:
        w = hits[(hits.date >= start) & (hits.date <= end)]
        if len(w):
            worst = w.loc[w.pnl.idxmin()]
            fig.add_annotation(x=worst.date, y=worst.pnl, text=label,
                               showarrow=True, arrowhead=0, arrowcolor=INK2,
                               ax=40, ay=30, font=dict(color=INK, size=11))
    base_layout(fig, f"{book}: VaR99 backtest, daily P&L vs. -VaR (USD)", 420)
    fig.update_layout(hovermode="x unified", bargap=0)
    return fig


# ------------------------------------------------------------- pagina
STATUS_ICON = {"OK": ":material/check_circle:", "GREEN": ":material/check_circle:",
               "WARN": ":material/warning:", "YELLOW": ":material/warning:",
               "BREACH": ":material/cancel:", "NOLIMIT": ":material/cancel:",
               "REJECT": ":material/cancel:", "RED": ":material/cancel:"}
STATUS_COLOR = {"OK": "green", "GREEN": "green", "WARN": "orange",
                "YELLOW": "orange"}


def badge(status):
    color = STATUS_COLOR.get(status, "red")
    return f":{color}-badge[{STATUS_ICON.get(status, '')} {status}]"


st.set_page_config(page_title="RISKBATCH", page_icon=":material/monitoring:",
                   layout="wide")

with st.sidebar:
    st.subheader("z/OS connection")
    hlq = st.text_input("High-level qualifier (user id)",
                        os.environ.get("HLQ", "Z71814")).upper()
    if st.button("Run RISKJOB on z/OS", type="primary", width="stretch"):
        with st.spinner("RISKJOB running on the mainframe..."):
            try:
                jobid, retcode = run_job(hlq)
                fetch(hlq)
                st.session_state["last_job"] = f"{jobid}: {retcode}"
            except Exception as exc:     # Zowe- of netwerkfout tonen, niet crashen
                st.error(f"Job failed: {exc}")
    if st.button("Refresh from z/OS", width="stretch"):
        with st.spinner("Downloading data sets..."):
            try:
                fetch(hlq)
            except Exception as exc:
                st.error(f"Download failed: {exc}")
    if "last_job" in st.session_state:
        st.caption(f"Last job {st.session_state['last_job']}")
    st.caption("Data sets: " + ", ".join(f"{hlq}.RISK.{d}"
                                         for d in ("REPORT", "BTSERIES")))

if not (CACHE / "REPORT.txt").exists():
    st.title("RISKBATCH")
    st.info("No data yet: press **Refresh from z/OS** in the sidebar.")
    st.stop()

rep = parse_report((CACHE / "REPORT.txt").read_text())
series = parse_series((CACHE / "BTSERIES.txt").read_text()) \
    if (CACHE / "BTSERIES.txt").exists() else pd.DataFrame()
meas = pd.DataFrame(rep["measures"])
bt = pd.DataFrame(rep["backtest"])
books = sorted(meas.book.unique())
fetched = (CACHE / "fetched.txt").read_text() if (CACHE / "fetched.txt").exists() else "?"

st.title("RISKBATCH: end-of-day market risk on z/OS")
st.caption(f"Report as of **{rep['asof']}** | downloaded {fetched} | "
           "computed on the mainframe by COBOL + Python/NumPy, "
           "return code set by REXX")

# --- kerncijfers
cols = st.columns(1 + 2 * len(books))
rc_status = "OK" if rep["rc"] == 0 else "BREACH"
cols[0].metric("Job return code", rep["rc"],
               help="0 = all within limits, 4 = limit or model alert")
cols[0].markdown(badge("OK" if rep["rc"] == 0 else "REJECT").replace(
    "REJECT", "ALERT"))
i = 1
for book in books:
    for measure in ("VAR99", "ES975"):
        r = meas[(meas.book == book) & (meas.measure == measure)
                 & (meas.method == "HIST")].iloc[0]
        use = f"{100 * r.value / r.limit:.0f}% of limit {r.limit:,.0f}" \
            if r.limit else "no limit"
        cols[i].metric(f"{book} {measure} (HIST)", f"{r.value:,.0f}")
        cols[i].markdown(f"{badge(r.status)}  \n{use}")
        i += 1

st.divider()

# --- methodes per book (kleine veelvouden: elk book zijn eigen schaal)
st.subheader("Three methods, one portfolio")
st.caption("HIST = historical simulation (250 days), NORMAL = variance-covariance, "
           "MC-T5 = 10,000 Monte Carlo scenarios with Student-t tails and "
           "Cholesky correlations. Limits are checked on HIST.")
for col, book in zip(st.columns(len(books)), books):
    col.plotly_chart(methods_chart(meas, book), width="stretch")

# --- backtest
st.subheader("Does the model hold up? Rolling backtest")
if series.empty:
    st.warning("RISK.BTSERIES not downloaded yet.")
else:
    pick = st.segmented_control("Book", books, default=books[0])
    st.plotly_chart(backtest_chart(series, pick or books[0]),
                    width="stretch")
st.dataframe(bt.style.format({"expected": "{:.1f}", "kupiec_lr": "{:.2f}",
                              "p_value": "{:.3f}"}),
             hide_index=True, width="stretch")
st.caption("Kupiec test: is the exception rate consistent with 1%? "
           "p < 0.05 rejects the model. Basel zone over the last 250 days: "
           "0-4 green, 5-9 yellow, 10+ red.")

# --- invoervalidatie
st.subheader("Input validation (COBOL RISKVAL)")
c1, c2 = st.columns(2)
c1.metric("Positions accepted", rep["accepted"])
c2.metric("Positions rejected", rep["rejected"])
if rep["rejects"]:
    st.dataframe(pd.DataFrame(rep["rejects"]), hide_index=True,
                 width="stretch")

with st.expander("Raw report from z/OS and data tables"):
    st.code((CACHE / "REPORT.txt").read_text(), language=None)
    st.dataframe(meas, hide_index=True, width="stretch")
    if not series.empty:
        st.dataframe(series, hide_index=True, width="stretch")
