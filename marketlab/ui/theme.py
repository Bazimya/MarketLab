"""Look and feel of the dashboard: one stylesheet, a few display components, and the chart style.

Presentation only. Colours for charts follow the validated reference palette (dataviz skill):
series slots in fixed order, a recessive grid, text in text colours. At most three series are overlaid.
"""

from __future__ import annotations

import html
from typing import Iterable, Optional

import plotly.graph_objects as go
import streamlit as st

INK = "#0f172a"
MUTED = "#5b6474"
BORDER = "#e3e7ee"
SURFACE = "#ffffff"
GRID = "#eef1f5"
SERIES = ["#257de0", "#f47230", "#00b894"]          # validated slots 1-3 (all-pairs safe)
LOSS = "#d64545"
STATUS = {"PASS": ("#e7f5ec", "#156c36"), "FAIL": ("#fdecec", "#a32121"),
          "INCONCLUSIVE": ("#fdf4e1", "#8a5a00"), "INVALID": ("#eef0f3", "#4b5563"),
          "ok": ("#e7f5ec", "#156c36"), "warning": ("#fdf4e1", "#8a5a00"), "blocked": ("#fdecec", "#a32121"),
          "neutral": ("#eef2f8", "#334155")}
ICONS = {"PASS": "✓", "FAIL": "✕", "INCONCLUSIVE": "~", "INVALID": "!", "ok": "✓", "warning": "!", "blocked": "✕",
         "neutral": "•"}

CSS = f"""
<style>
:root {{ --ml-ink:{INK}; --ml-muted:{MUTED}; --ml-border:{BORDER}; }}
html, body, [class*="css"] {{ font-feature-settings: "tnum" 1; }}
.block-container {{ padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1280px; }}
h1, h2, h3 {{ color: var(--ml-ink); letter-spacing: -0.01em; }}
h1 {{ font-size: 1.65rem !important; font-weight: 650 !important; }}
h2 {{ font-size: 1.2rem !important; font-weight: 620 !important; margin-top: .6rem !important; }}
h3 {{ font-size: 1.02rem !important; font-weight: 600 !important; }}
.ml-eyebrow {{ text-transform: uppercase; letter-spacing: .08em; font-size: .72rem; color: var(--ml-muted);
              font-weight: 600; margin-bottom: .1rem; }}
.ml-sub {{ color: var(--ml-muted); margin-top: -.4rem; margin-bottom: 1.1rem; font-size: .95rem; }}
.ml-badge {{ display:inline-block; padding: .14rem .55rem; border-radius: 999px; font-size: .78rem;
            font-weight: 600; line-height: 1.4; white-space: nowrap; }}
.ml-verdict {{ border-radius: 10px; padding: .9rem 1.1rem; margin: .2rem 0 .8rem 0; border: 1px solid transparent; }}
.ml-verdict b {{ font-size: 1.25rem; }}
.ml-verdict p {{ margin: .25rem 0 0 0; }}
.ml-kpi {{ border: 1px solid var(--ml-border); border-radius: 10px; padding: .75rem .9rem; background: {SURFACE};
          height: 100%; }}
.ml-kpi .label {{ color: var(--ml-muted); font-size: .78rem; font-weight: 600; }}
.ml-kpi .value {{ color: var(--ml-ink); font-size: 1.45rem; font-weight: 650; margin-top: .15rem; }}
.ml-kpi .help {{ color: var(--ml-muted); font-size: .75rem; margin-top: .15rem; line-height: 1.3; }}
.ml-row {{ display:flex; justify-content:space-between; gap:1rem; padding:.45rem 0;
          border-bottom:1px solid var(--ml-border); font-size:.92rem; }}
.ml-row:last-child {{ border-bottom: none; }}
.ml-row .k {{ color: var(--ml-muted); }}
.ml-row .v {{ color: var(--ml-ink); font-weight: 550; text-align: right; }}
.ml-empty {{ border: 1px dashed #cbd3df; border-radius: 10px; padding: 1.4rem; text-align: center;
            color: var(--ml-muted); background: #fbfcfd; }}
.ml-empty b {{ color: var(--ml-ink); display:block; margin-bottom:.25rem; }}
.ml-note {{ color: var(--ml-muted); font-size: .82rem; }}
.ml-brand {{ font-weight: 700; font-size: 1.15rem; color: var(--ml-ink); letter-spacing: -0.01em; }}
.ml-brand span {{ color: {SERIES[0]}; }}
section[data-testid="stSidebar"] {{ border-right: 1px solid var(--ml-border); }}
section[data-testid="stSidebar"] [role="radiogroup"] label {{ padding: .38rem .6rem; border-radius: 8px;
    width: 100%; margin-bottom: 1px; }}
section[data-testid="stSidebar"] [role="radiogroup"] label:hover {{ background: #e9eef6; }}
section[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {{ background: #e3ecfb; }}
section[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) p {{ color: #1650a5; font-weight: 620; }}
section[data-testid="stSidebar"] [role="radiogroup"] label > div:first-child {{ display: none; }}
div[data-testid="stDataFrame"] {{ border: 1px solid var(--ml-border); border-radius: 8px; }}
div[data-testid="stMetric"] {{ border: 1px solid var(--ml-border); border-radius: 10px; padding: .6rem .85rem;
    background: {SURFACE}; }}
</style>
"""


def apply() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def esc(value: object) -> str:
    return html.escape(str(value))


def page_header(title: str, subtitle: str = "", eyebrow: str = "") -> None:
    if eyebrow:
        st.markdown(f"<div class='ml-eyebrow'>{esc(eyebrow)}</div>", unsafe_allow_html=True)
    st.title(title)
    if subtitle:
        st.markdown(f"<div class='ml-sub'>{esc(subtitle)}</div>", unsafe_allow_html=True)


def badge(text: str, status: str = "neutral") -> str:
    bg, fg = STATUS.get(status, STATUS["neutral"])
    return f"<span class='ml-badge' style='background:{bg};color:{fg}'>{esc(text)}</span>"


def verdict_banner(verdict: Optional[str], reasons: Iterable[str] = (), kind: str = "Verdict") -> None:
    if not verdict:
        st.markdown("<div class='ml-verdict' style='background:#eef2f8;color:#334155'><b>No verdict</b>"
                    "<p>Single backtests never get one. Only a full validation is judged against the fixed "
                    "criteria.</p></div>", unsafe_allow_html=True)
        return
    bg, fg = STATUS.get(verdict, STATUS["INVALID"])
    body = "".join(f"<p>{esc(r)}</p>" for r in reasons)
    st.markdown(f"<div class='ml-verdict' style='background:{bg};color:{fg};border-color:{fg}22'>"
                f"<b>{ICONS.get(verdict, '')} {esc(kind)}: {esc(verdict)}</b>{body}</div>", unsafe_allow_html=True)


def kpi(column, label: str, value: str, help_text: str = "") -> None:
    column.markdown(f"<div class='ml-kpi'><div class='label'>{esc(label)}</div><div class='value'>{esc(value)}</div>"
                    + (f"<div class='help'>{esc(help_text)}</div>" if help_text else "") + "</div>",
                    unsafe_allow_html=True)


def kpi_row(items: list[tuple[str, str, str]]) -> None:
    columns = st.columns(len(items))
    for column, (label, value, help_text) in zip(columns, items):
        kpi(column, label, value, help_text)


def rows(pairs: Iterable[tuple[str, str]]) -> None:
    st.markdown("".join(f"<div class='ml-row'><span class='k'>{esc(k)}</span><span class='v'>{v}</span></div>"
                        for k, v in pairs), unsafe_allow_html=True)


def empty_state(title: str, text: str) -> None:
    st.markdown(f"<div class='ml-empty'><b>{esc(title)}</b>{esc(text)}</div>", unsafe_allow_html=True)


def note(text: str) -> None:
    st.markdown(f"<div class='ml-note'>{esc(text)}</div>", unsafe_allow_html=True)


# --- number formats ----------------------------------------------------------------------------------------


def money(value, currency: str = "USD") -> str:
    if value is None:
        return "—"
    sign = "−" if value < 0 else ""
    return f"{sign}{abs(value):,.2f} {currency}"


def pct(value, digits: int = 1, ratio: bool = False) -> str:
    if value is None:
        return "—"
    return f"{value * 100 if ratio else value:.{digits}f}%"


def num(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    if isinstance(value, int):
        return f"{value:,}"
    return f"{value:,.{digits}f}"


# --- charts --------------------------------------------------------------------------------------------------


def style_figure(fig: go.Figure, height: int = 320, y_title: str = "", legend: bool = False) -> go.Figure:
    fig.update_layout(
        height=height, margin={"l": 8, "r": 8, "t": 12, "b": 8}, plot_bgcolor=SURFACE, paper_bgcolor=SURFACE,
        font={"color": MUTED, "size": 12}, hovermode="x unified", showlegend=legend,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0, "font": {"color": INK}},
        yaxis_title=y_title, xaxis_title=None,
    )
    fig.update_xaxes(showgrid=False, linecolor=BORDER, ticks="outside", tickcolor=BORDER)
    fig.update_yaxes(showgrid=True, gridcolor=GRID, zeroline=False, linecolor=BORDER)
    return fig
