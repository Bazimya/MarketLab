"""Research insights: what the experiments have taught so far, strategy by strategy and condition by condition."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from marketlab.research import catalog
from marketlab.research import conditions as cd
from marketlab.research import insights
from marketlab.research.datasets import load_research_dataset
from marketlab.ui import common as c
from marketlab.ui import data_access as da
from marketlab.ui import glossary, theme

TARGET_WIN_RATE = 0.80


@st.cache_data(show_spinner=False, max_entries=16)
def _labelled(experiment_id: str, dataset_id: str, data_root: str, report_dir: str) -> pd.DataFrame | None:
    paths = da.Paths(config_dir=da.DEFAULT_CONFIG_DIR, db_path=da.DEFAULT_DB_PATH, data_root=da.Path(data_root),
                     report_dir=da.Path(report_dir))
    trades = da.load_trades(da.find_reports(paths, experiment_id)["trades"])
    if trades is None or trades.empty:
        return None
    try:
        dataset = load_research_dataset(dataset_id, da.Path(data_root))
    except Exception:
        return None
    return cd.label_entry_conditions(trades, dataset.bars)


def _term(text: str) -> str:
    return f"<span title='{theme.esc(glossary.explain(text))}' style='border-bottom:1px dotted #94a3b8'>{text}</span>"


def page_insights(paths: da.Paths) -> None:
    theme.page_header("Research insights", "What your experiments have taught so far. Discovery uses development-period "
                                           "trades only, so the validation period stays an honest test.")
    groups = c.groups(paths)
    board = insights.scoreboard(groups)
    if not board:
        theme.empty_state("Nothing to learn from yet", "Run a full validation of a strategy; insights build up from there.")
        return
    ccy = c.currency(paths)

    # 1. the summary --------------------------------------------------------------------------------------------
    analysed = []
    all_findings: list[cd.Finding] = []
    all_proposals: list[cd.Proposal] = []
    for row in board:
        dev = insights.development_run(row.experiment)
        labelled = _labelled(dev["experiment_id"], dev["dataset_id"], str(paths.data_root),
                             str(paths.report_dir)) if dev else None
        found = cd.findings(labelled, row.strategy) if labelled is not None else []
        all_findings += found
        all_proposals += cd.proposals(labelled, found) if labelled is not None else []
        analysed.append((row, dev, labelled))
    best = max(board, key=lambda r: r.metrics.get("expectancy_r") or -9)
    with st.container(border=True):
        st.markdown("**What the research says**")
        lines = [f"{len(board)} strategies tested with full validations; "
                 f"{sum(1 for r in board if r.verdict == 'PASS')} passed the fixed criteria."]
        lines.append(f"Best on unseen data: **{best.strategy}**, {theme.num(best.metrics.get('expectancy_r'), 3)} R per "
                     f"trade over {best.metrics.get('trades')} trades (win rate {theme.pct(best.metrics.get('win_rate'), 1, True)}).")
        if all_findings:
            lines.append(f"{len(all_findings)} market condition(s) show a reliable difference; "
                         f"{len(all_proposals)} research idea(s) proposed below.")
        else:
            lines.append("No market condition shows a reliable difference yet for any strategy: every gap seen so far "
                         "could be luck. That is a finding too: no filter is justified by the evidence so far.")
        st.markdown("\n".join(f"- {line}" for line in lines))

    # 2. scoreboard ------------------------------------------------------------------------------------------------
    st.subheader("Strategy scoreboard")
    st.caption("Each strategy's latest full validation, measured on the validation period at your configured costs. "
               "That period was unseen when the strategy was fixed, so this is the fair comparison.")
    table = pd.DataFrame([{
        "Strategy": r.strategy + (" (experimental)" if r.experimental else ""), "Verdict": r.verdict, "Trades": r.metrics.get("trades"),
        "Win rate %": (r.metrics.get("win_rate") or 0) * 100,
        "Break-even win rate %": r.breakeven_win_rate * 100 if r.breakeven_win_rate else None,
        "Average win": r.metrics.get("average_win"), "Average loss": r.metrics.get("average_loss"),
        "Expectancy": r.metrics.get("expectancy"), "Expectancy (R)": r.metrics.get("expectancy_r"),
        "Profit factor": r.metrics.get("profit_factor"), "Max DD %": r.metrics.get("max_drawdown_percent"),
        "Planned reward:risk": r.metrics.get("average_planned_rr"), "Total costs": r.total_costs,
        "Net profit": r.metrics.get("net_profit"),
    } for r in board])
    money = st.column_config.NumberColumn(format="%.2f")
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        **c.NUMBER_COLUMNS, "Break-even win rate %": st.column_config.NumberColumn(format="%.1f",
            help=glossary.explain("Break-even win rate")),
        "Win rate %": st.column_config.NumberColumn(format="%.1f", help=glossary.explain("Win rate")),
        "Average win": money, "Average loss": money, "Expectancy": money, "Total costs": money,
        "Planned reward:risk": st.column_config.NumberColumn(format="%.2f", help=glossary.explain("Risk/reward")),
        "Expectancy (R)": st.column_config.NumberColumn(format="%.3f", help=glossary.explain("R")),
        "Profit factor": st.column_config.NumberColumn(format="%.2f", help=glossary.explain("Profit factor"))})
    theme.note(f"Money in {ccy}. Total costs = spread + slippage + commission − swap. Hover a column title for its meaning.")

    # 3. the win-rate objective ---------------------------------------------------------------------------------------
    st.subheader("Win rate: where each strategy stands")
    left, right = st.columns([3, 2], gap="large")
    with left:
        fig = go.Figure()
        names = [r.strategy for r in board]
        fig.add_trace(go.Bar(y=names, x=[(r.metrics.get("win_rate") or 0) * 100 for r in board], orientation="h",
                             name="Win rate", marker={"color": theme.SERIES[0], "cornerradius": 4},
                             hovertemplate="%{y}: wins %{x:.1f}% of trades<extra></extra>"))
        fig.add_trace(go.Scatter(y=names, x=[(r.breakeven_win_rate or 0) * 100 for r in board], mode="markers",
                                 name="Needed to break even", marker={"symbol": "line-ns", "size": 22,
                                                                      "line": {"width": 3, "color": theme.INK}},
                                 hovertemplate="%{y}: needs %{x:.1f}% to break even<extra></extra>"))
        fig.add_vline(x=TARGET_WIN_RATE * 100, line={"color": theme.MUTED, "dash": "dash", "width": 1},
                      annotation_text="80% research target", annotation_position="top")
        fig.update_xaxes(range=[0, 100], ticksuffix="%")
        st.plotly_chart(theme.style_figure(fig, 230, legend=True), width="stretch")
    with right:
        st.markdown(
            "A strategy makes money when its win rate is **above its break-even win rate** (the black mark), not "
            "when it reaches a particular number. Break-even depends on how big the wins are compared with the "
            "losses.\n\n"
            "An 80% win rate is an aspiration to investigate, not a test. It is easy to reach by taking tiny profits "
            "and large losses, and such a strategy can still lose money. MarketLab never removes losing trades or "
            "tunes on the final holdout to get there.")

    # 4. market conditions ------------------------------------------------------------------------------------------
    st.subheader("Market conditions")
    st.caption("How each strategy did in different market conditions during the development period. Conditions are "
               "read only from daily bars complete before each trade.")
    options = {r.strategy: (r, dev, lab) for r, dev, lab in analysed if lab is not None}
    if not options:
        theme.empty_state("No trades to analyse", "The development-period trade lists aren't available here.")
    else:
        a, b = st.columns(2)
        chosen = a.selectbox("Strategy", list(options), key="ins_strategy")
        features = [f for f in cd.FEATURES if options[chosen][2][f].nunique() > 1]
        feature = b.selectbox("Condition", features, format_func=lambda f: cd.FEATURES[f], key="ins_feature")
        labelled = options[chosen][2]
        st.markdown(f"<div class='ml-note'>{theme.esc(cd.EXPLANATIONS[feature])}</div>", unsafe_allow_html=True)
        tab = cd.condition_table(labelled, feature)
        shown = tab[tab["trades"] >= 5]
        fig = go.Figure(go.Bar(
            x=shown["condition"], y=shown["mean_r"],
            marker={"color": [theme.SERIES[0] if v >= 0 else theme.LOSS for v in shown["mean_r"]], "cornerradius": 4},
            error_y={"type": "data", "symmetric": False, "array": shown["ci_high"] - shown["mean_r"],
                     "arrayminus": shown["mean_r"] - shown["ci_low"], "color": theme.MUTED, "thickness": 1.2},
            customdata=shown[["trades", "win_rate", "ci_low", "ci_high"]].to_numpy(),
            hovertemplate="%{x}<br>%{customdata[0]} trades, win rate %{customdata[1]:.0%}<br>average %{y:+.3f} R"
                          "<br>95% range %{customdata[2]:+.2f} to %{customdata[3]:+.2f} R<extra></extra>"))
        fig.add_hline(y=0, line={"color": theme.BORDER, "width": 1})
        st.plotly_chart(theme.style_figure(fig, 300, "Average R per trade"), width="stretch")
        theme.note("Bars show the average result per trade in R; the thin lines show the 95% range. A range that "
                   "crosses zero means the difference could be luck. Conditions with fewer than 5 trades are hidden.")
        st.dataframe(pd.DataFrame({"Condition": tab["condition"], "Trades": tab["trades"],
                                   "Win rate %": tab["win_rate"] * 100, "Average R": tab["mean_r"],
                                   "95% range from": tab["ci_low"], "95% range to": tab["ci_high"],
                                   "Net profit": tab["net_profit"], "Profit factor": tab["profit_factor"]}),
                     hide_index=True, width="stretch", column_config={
                         **c.NUMBER_COLUMNS, "Average R": st.column_config.NumberColumn(format="%.3f"),
                         "95% range from": st.column_config.NumberColumn(format="%.3f"),
                         "95% range to": st.column_config.NumberColumn(format="%.3f")})
        lean = [x for x in cd.leanings(labelled) if x["feature"] == feature]
        if lean:
            st.markdown("**Leanings (not proven)**")
            for x in lean:
                st.markdown(f"- “{x['condition']}” did **{x['direction']}** ({x['mean_r']:+.3f} R over {x['trades']} "
                            f"trades vs {x['rest_mean_r']:+.3f} R for the rest), but its range "
                            f"({x['ci_low']:+.2f} to {x['ci_high']:+.2f} R) crosses zero. Not acted on.")

        # 5. winners vs losers -----------------------------------------------------------------------------------
        st.subheader("Winning versus losing trades")
        wl = insights.winners_vs_losers(labelled)
        cols = st.columns(2)
        for col, (_, row) in zip(cols, wl.iterrows()):
            with col.container(border=True):
                st.markdown(f"**{row['group']}**: {row['trades']}")
                theme.rows([
                    ("Average result", theme.money(row["average_result"], ccy)),
                    ("Average in R", theme.num(row["average_r"], 2) + " R"),
                    ("Average time in the trade", f"{theme.num(row['average_holding_hours'], 1)} hours"),
                    ("Share that were buys", theme.pct(row["share_long"], 0, True)),
                    ("Closed at take profit", theme.pct(row["exit_take_profit"], 0, True)),
                    ("Closed at stop loss", theme.pct(row["exit_stop"], 0, True)),
                    ("Closed by the time exit", theme.pct(row["exit_time_exit"], 0, True)),
                ])
        hist = go.Figure(go.Histogram(x=labelled["r_multiple"], xbins={"size": 0.25},
                                      marker={"color": theme.SERIES[0], "line": {"color": "white", "width": 2}},
                                      hovertemplate="%{x} R: %{y} trades<extra></extra>"))
        hist.add_vline(x=0, line={"color": theme.INK, "width": 1})
        st.plotly_chart(theme.style_figure(hist, 240, "Trades"), width="stretch")
        theme.note("How results were spread, in R. Left of the line lost money, right of it made money.")

    # 6. findings and proposals --------------------------------------------------------------------------------------
    st.subheader("Findings and proposed research")
    if not all_findings:
        theme.empty_state("No reliable finding yet",
                          "A finding needs at least 30 trades in a condition and a 99% range that excludes zero. "
                          "None qualifies, so no improvement is proposed: changing a strategy on weak evidence would "
                          "be fitting it to the past. More data, or new strategy ideas, are the honest next step.")
    for f in all_findings:
        st.markdown(f"{theme.badge(f.kind.capitalize(), 'blocked' if f.kind == 'weakness' else 'ok')} {theme.esc(f.text)}",
                    unsafe_allow_html=True)
    for p in all_proposals:
        with st.container(border=True):
            st.markdown(f"**Proposed experiment: {theme.esc(p.title)}**")
            st.markdown(f"{p.hypothesis} {p.change}")
            after = p.in_sample_after
            st.caption(f"Why: in the development period, the remaining {after['trades']} trades averaged "
                       f"{after['mean_r']:+.3f} R. That is in-sample, the reason for the idea, not evidence it works.")
            st.markdown("\n".join(f"{i}. {step}" for i, step in enumerate(p.test_plan, start=1)))

    c.go_button("See every improvement idea, including unproven leads", "Improvement ideas", key="ins_to_ideas")

    with st.expander("Words used on this page"):
        for term in ("Win rate", "Break-even win rate", "R", "Expectancy", "Profit factor", "Max drawdown", "ATR",
                     "Volatility", "Trend", "95% range", "In-sample", "Out-of-sample"):
            st.markdown(f"**{term}**: {glossary.explain(term)}")
    theme.note(c.DISCLAIMER)
