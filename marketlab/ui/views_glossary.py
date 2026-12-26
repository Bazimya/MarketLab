"""Glossary page: every trading and research word the application uses, in plain English (glossary.py)."""

from __future__ import annotations

import streamlit as st

from marketlab.ui import data_access as da
from marketlab.ui import glossary, theme


def page_glossary(paths: da.Paths) -> None:
    theme.page_header("Glossary", "The words MarketLab uses, explained simply. Search for one, or read them all.")
    query = st.text_input("Search", key="glossary_search", placeholder="for example: spread, R, entry window")
    q = query.strip().lower()
    terms = sorted((t for t in glossary.TERMS.items() if not q or q in t[0].lower() or q in t[1].lower()),
                   key=lambda t: t[0].lower())
    if not terms:
        theme.empty_state("No word matches", "Try a shorter search.")
        return
    for term, meaning in terms:
        st.markdown(f"**{theme.esc(term)}**: {theme.esc(meaning)}")
