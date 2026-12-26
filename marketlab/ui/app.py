"""MarketLab dashboard (Streamlit). Presentation only: it shows what the research engine recorded, and its
buttons call the same engine code as the command line (see marketlab/ui/actions.py). No calculations here.

Pages live in views_workspace.py (dashboard, datasets, import, settings, holdout log) and views_research.py
(strategies, backtest, validation, results, experiments), views_versions.py (experimental strategy
versions), views_insights.py (research intelligence) and views_proposals.py (improvement ideas); shared pieces in common.py, styling in theme.py.

Run locally:   .venv/bin/python -m marketlab ui
Password:      set once with  .venv/bin/python -m marketlab ui-password
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # `streamlit run` puts this file's folder on the path, not the project
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from marketlab.ui import auth  # noqa: E402
from marketlab.ui import data_access as da  # noqa: E402
from marketlab.ui import theme  # noqa: E402
from marketlab.ui import views_activity, views_analysis, views_glossary, views_home, views_insights, views_journal, views_live, views_opportunities, views_outcomes, views_proposals, views_research, views_research_centre, views_risk, views_versions, views_workspace  # noqa: E402
from marketlab.ui.common import DISCLAIMER  # noqa: E402

# Settings file (default: the project's .env). The server's own environment always wins over the file.
load_dotenv(os.environ.get("MARKETLAB_ENV_FILE", str(ROOT / ".env")), override=False)

MAX_ATTEMPTS = 5
LOCK_SECONDS = 60


# --- sign-in --------------------------------------------------------------------------------------------


def login_gate() -> bool:
    state = st.session_state
    if state.get("authenticated"):
        return True
    st.markdown("<div class='ml-brand'>Market<span>Lab</span></div>", unsafe_allow_html=True)
    st.caption("XAUUSD strategy research. Sign in to continue.")
    stored = auth.configured_hash()
    if stored is None:
        st.error("No dashboard password is set, so the dashboard stays locked.\n\n"
                 "On the computer running it, run: `.venv/bin/python -m marketlab ui-password`")
        return False
    if time.time() < state.get("locked_until", 0.0):
        st.error(f"Too many wrong passwords. Try again in {int(state['locked_until'] - time.time()) + 1} seconds.")
        return False
    with st.form("login"):
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        if auth.verify_password(password, stored):
            state["authenticated"] = True
            state["failures"] = 0
            st.rerun()
        state["failures"] = state.get("failures", 0) + 1
        if state["failures"] >= MAX_ATTEMPTS:
            state["locked_until"] = time.time() + LOCK_SECONDS
            state["failures"] = 0
            st.error(f"Too many wrong passwords. Try again in {LOCK_SECONDS} seconds.")
        else:
            st.error("Wrong password.")
    return False


# --- pages --------------------------------------------------------------------------------------------------

# Ordered by the owner's workflow (PRODUCT_VISION.md section 11). Each group has its own icon in the menu.
GROUPS = {
    "Today": (":material/home:", ["Dashboard", "Activity"]),
    "Market": (":material/candlestick_chart:", ["Live market", "Market analysis"]),
    "Trading": (":material/swap_vert:", ["Trade opportunities", "Risk management", "My trades", "Trading results"]),
    "Research": (":material/science:", ["Research Centre", "Research overview", "Strategies", "Strategy versions",
                                        "Insights", "Improvement ideas", "Backtest", "Validation", "Results",
                                        "Experiments"]),
    "Data": (":material/database:", ["Datasets", "Import data"]),
    "Help and settings": (":material/tune:", ["Glossary", "Settings", "Holdout log"]),
}
PAGES = {
    "Dashboard": views_home.page_home,
    "Activity": views_activity.page_activity,
    "Live market": views_live.page_live,
    "Market analysis": views_analysis.page_analysis,
    "Trade opportunities": views_opportunities.page_opportunities,
    "Risk management": views_risk.page_risk,
    "My trades": views_journal.page_journal,
    "Trading results": views_outcomes.page_outcomes,
    "Research Centre": views_research_centre.page_research_centre,
    "Research overview": views_workspace.page_dashboard,
    "Strategies": views_research.page_strategies,
    "Strategy versions": views_versions.page_versions,
    "Insights": views_insights.page_insights,
    "Improvement ideas": views_proposals.page_proposals,
    "Backtest": views_research.page_backtest,
    "Validation": views_research.page_validation,
    "Results": views_research.page_results,
    "Experiments": views_research.page_experiments,
    "Datasets": views_workspace.page_datasets,
    "Import data": views_workspace.page_import,
    "Glossary": views_glossary.page_glossary,
    "Settings": views_workspace.page_settings,
    "Holdout log": views_workspace.page_holdout,
}
ICON = {page: icon for icon, pages in GROUPS.values() for page in pages}
GROUP_OF = {page: group for group, (_, pages) in GROUPS.items() for page in pages}


def _label(page: str) -> str:
    return f"{ICON[page]} {page}"


def main() -> None:
    st.set_page_config(page_title="MarketLab", page_icon=":material/monitoring:", layout="wide")
    theme.apply()
    if not login_gate():
        return
    paths = da.Paths.from_environment()
    if st.session_state.get("page") not in PAGES:
        st.session_state["page"] = "Dashboard"
    with st.sidebar:
        st.markdown("<div class='ml-brand'>Market<span>Lab</span></div>", unsafe_allow_html=True)
        st.caption("XAUUSD strategy research")
        page = st.radio("Go to", list(PAGES), key="page", label_visibility="collapsed", format_func=_label)
        st.divider()
        if st.button("Sign out"):
            st.session_state.clear()
            st.rerun()
        st.caption(DISCLAIMER)
    PAGES[page](paths)


main()
