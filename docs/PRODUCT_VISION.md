# MarketLab — Permanent Product Vision and Development Direction

> Supplied by the owner on 2026-12-26 and kept below in its own words (only headings and list formatting were added). It sets the permanent product direction and extends the project scope (see `docs/DECISIONS.md`, "Permanent product vision adopted"). The research integrity rules in `CLAUDE.md` section 6 still apply in full; this document says so itself (section 4).

---

MARKETLAB — PERMANENT PRODUCT VISION AND DEVELOPMENT DIRECTION

## 1. WHAT MARKETLAB IS SUPPOSED TO BECOME

MarketLab is intended to become my personal, continuously operating trading research, market analysis and trade-preparation system.

I do not want a tool that only imports data, backtests a strategy, produces a report and stops.

I want MarketLab to perform the complex work involved in researching, analysing and preparing trades.

My role should primarily be to review its findings and approve or reject proposed trades.

MarketLab must progressively take responsibility for:

* Collecting and organising market data.
* Analysing market conditions.
* Researching trading strategies.
* Discovering new strategy ideas.
* Backtesting strategies.
* Comparing and improving strategies.
* Monitoring live markets.
* Identifying trading opportunities.
* Calculating entries, stop losses and take profits.
* Calculating position sizes.
* Managing risk.
* Preparing trade proposals.
* Recording trading outcomes.
* Learning from historical research and actual trade results.

The application should become more capable as its research history and available data grow.

This is the permanent product direction, not a one-time development milestone.

## 2. CURRENT STATE MUST BE PRESERVED

As of 26 December 2026:

* Historical XAUUSD data covers 2020–2026.
* Data import and validation work.
* Backtesting includes spread, commission, slippage and swap.
* Walk-forward validation and cost stress testing work.
* A protected final holdout exists.
* An older-data out-of-sample check exists.
* Experiments are permanently recorded.
* The online dashboard has research results, opportunities, trade preparation, journal and execution quality sections.
* MT5 on the Mac supplies live prices to the server.
* The server scans for opportunities every minute.
* Daily backups exist.
* 491 automated tests pass.

However, MLH-1, MLH-2 and MLH-3 have not demonstrated a reliable edge.

MLH-2's earlier validation pass did not survive testing on older unseen data.

The original Blackswan's EDGE Strategy v2.1 could not be verified. MLH strategies are our own reconstructions.

Do not present any of these strategies as proven profitable.

Do not use real-money trading with strategies that have not passed the complete research requirements.

## 3. CONTINUOUS RESEARCH ENGINE

This is one of the most important missing capabilities.

MarketLab must not wait for me to manually request another backtest or another strategy idea.

Build a research engine that can continuously investigate possible improvements.

It should operate through a repeatable cycle:

1. Examine available historical market data.
2. Review previous experiments.
3. Identify weaknesses in existing strategies.
4. Analyse different market conditions.
5. Identify research questions.
6. Generate new strategy hypotheses.
7. Define exact rules for each hypothesis.
8. Test the hypotheses.
9. Compare their results.
10. Reject weak candidates.
11. Investigate promising candidates further.
12. Record the findings.
13. Decide which research question should be investigated next.

The research engine should work independently of the live trading signal engine.

### Learning from research

MarketLab should learn from:

* Winning trades.
* Losing trades.
* Failed experiments.
* Profitable periods.
* Unprofitable periods.
* Trending markets.
* Sideways markets.
* High-volatility periods.
* Low-volatility periods.
* Different trading sessions.
* Different entry conditions.
* Different exit conditions.
* Different risk/reward configurations.

For example:

"Research across previous experiments suggests that breakout setups have struggled during low-volatility conditions. Investigate whether a volatility filter improves performance."

This must lead to a measurable research experiment, not just a written observation.

### Strategy discovery

Do not restrict MarketLab to endlessly modifying MLH-1, MLH-2 and MLH-3.

It should be capable of investigating genuinely different strategy approaches.

Research possibilities include:

* Trend following.
* Breakouts.
* Pullbacks.
* Reversals.
* Market structure.
* Momentum.
* Volatility-based approaches.
* Session-based approaches.
* Combinations of independently tested conditions.

These are research directions, not assumed profitable strategies.

MarketLab must formulate exact rules before testing each candidate.

It must explain what makes a strategy different from existing candidates.

### Research automation

Build an actual research job system.

It should support:

* Scheduled research cycles.
* Research queues.
* Background jobs.
* Experiment tracking.
* Failed job recovery.
* Progress monitoring.
* Research history.
* Research priorities.
* Duplicate experiment prevention.

I want to see what MarketLab is researching, what it has completed, what it rejected and what it intends to investigate next.

Do not implement a fake background process that only changes a status label.

## 4. LEARNING MUST NOT COMPROMISE RESEARCH INTEGRITY

Continuous research does not mean using every available result for every purpose.

Keep separate:

* Research/training data.
* Validation data.
* Final holdout data.
* Sealed forward-test data.
* Actual live-trading observations.

The current forward test must remain sealed until 30 June 2027.

Do not inspect its protected results or use them to modify strategies before the scheduled evaluation.

Do not change the strategies participating in that forward test.

New research must use a separate development branch and eligible research datasets.

If a protected dataset has been inspected or used to influence a strategy, record that fact and do not continue calling it untouched.

Every strategy change must have a new version.

MarketLab must never optimise repeatedly against its final holdout.

## 5. RESEARCH OBJECTIVE: FIND A GENUINE TRADING EDGE

I want MarketLab to investigate whether it can discover a substantially better strategy, with an aspirational target of an 80% win rate.

This is a research objective, not a promise.

Never manipulate the research to achieve the target.

Evaluate strategies using:

* Win rate.
* Trade count.
* Net profit.
* Profit factor.
* Expectancy.
* Average win.
* Average loss.
* Maximum drawdown.
* Risk/reward.
* Transaction costs.
* Consistency across market periods.
* Performance on unseen data.

A strategy must be evaluated after realistic trading costs.

A high win rate alone is not sufficient.

A candidate that fails must be rejected or investigated further. Do not promote it because it looks promising on one historical period.

If no strategy demonstrates an edge, report that honestly and continue researching eligible hypotheses.

## 6. LIVE MARKET INTELLIGENCE

MarketLab must eventually operate as a live market analyst.

Initial instrument: XAUUSD.

Primary broker reference: JustMarkets.

Investigate and implement a reliable integration for market data, using the existing MT5-to-server architecture where appropriate.

The system should:

* Receive live market prices.
* Update market candles.
* Monitor multiple timeframes.
* Identify market direction.
* Analyse market structure.
* Measure volatility.
* Identify relevant support and resistance.
* Understand trading sessions.
* Detect relevant market events where reliable data is available.
* Evaluate approved strategies.
* Identify qualifying opportunities.

The system must distinguish live prices from delayed, stale or historical data.

If the market is closed, the feed is unavailable or the data is stale, communicate that clearly.

Do not invent live opportunities when the data connection is unavailable.

### Continuous operation

The server should manage background research and market-monitoring jobs.

Do not make all important functionality dependent on my Mac remaining awake.

Investigate which tasks can run on the existing VPS and which require MT5 or another external data source.

Keep the existing feed architecture functional while designing a more reliable long-term solution.

## 7. TRADE OPPORTUNITY ENGINE

MarketLab must not simply display market analysis. It must translate qualifying analysis into understandable trade proposals.

For every valid opportunity, prepare:

* BUY or SELL.
* Instrument.
* Strategy and version.
* Timeframe.
* Entry price or entry zone.
* Stop loss.
* Take profit.
* Risk/reward.
* Position size.
* Estimated financial risk.
* Expected trading costs.
* Reason for entry.
* Conditions that invalidate the setup.
* Signal creation time.
* Market-data freshness.
* Strategy validation status.

Explain why the opportunity exists.

If no valid setup exists, say so.

Do not manufacture signals to keep the application active.

A failed or unvalidated strategy must not generate a trade presented as approved.

## 8. RISK MANAGEMENT

MarketLab should act as a serious risk-management assistant.

Use JustMarkets specifications verified for my actual account.

Support configurable:

* Account balance.
* Account currency.
* Risk per trade.
* Daily loss limit.
* Maximum open risk.
* Maximum simultaneous positions.
* Maximum exposure.
* Position sizing.
* Stop-loss distance.
* Risk/reward.
* Trading costs.

Explain the calculations in simple language.

Warn me when a proposed trade exceeds configured risk limits.

Do not recommend increasing risk to recover previous losses.

The system must clearly distinguish planned risk from actual realised loss, since execution can differ from the proposal.

## 9. MY ROLE: APPROVE OR REJECT TRADES

This is a critical product requirement.

MarketLab should do the analysis and preparation.

I should make the final decision.

Create a trade approval workflow:

1. MarketLab identifies a qualifying opportunity.
2. It prepares the complete trade proposal.
3. It explains the reasoning and risks.
4. I review the proposal.
5. I approve or reject it.
6. If approved, I execute through my broker manually.
7. I can record the actual execution.
8. MarketLab tracks the outcome.

Do not automatically place trades.

An approval must not silently trigger broker execution.

Build the system so that future broker integration cannot bypass this approval requirement without a separate explicit change to the project scope.

## 10. LEARN FROM ACTUAL TRADING OUTCOMES

MarketLab must compare its proposals with actual executed trades.

Record:

* Original proposed entry.
* Actual entry.
* Original stop loss.
* Actual exit.
* Original take profit.
* Actual profit or loss.
* Trading costs.
* Slippage.
* Whether the trade followed the proposal.
* Reasons for deviations.

Analyse the differences between simulated performance and actual execution.

Use these observations to improve research assumptions and identify weaknesses.

Keep actual trades separate from simulated trades.

Do not treat one or two successful trades as proof of an edge.

## 11. THE USER INTERFACE IS A CORE PRODUCT REQUIREMENT

MarketLab must be visually appealing, professional, intentional and informative.

I want a complete application, not a technical research dashboard.

The interface should make the following areas easy to understand:

* Dashboard.
* Live Market.
* Market Analysis.
* Research Centre.
* Strategy Library.
* Backtesting.
* Datasets.
* Experiments.
* Trade Opportunities.
* Risk Management.
* Trade Journal.
* Reports.
* Settings.

Organise information around the user's workflow.

The dashboard should tell me:

* What is happening in the market?
* Is the live feed working?
* What is MarketLab researching?
* What has it discovered?
* Which strategies are currently eligible?
* Are there qualifying opportunities?
* What risks or warnings require attention?
* What should I review next?

The Research Centre should show ongoing research activity.

The Live Market section should clearly separate market conditions, analysis and trade proposals.

The Trade Opportunities section should make it easy to review and approve or reject a proposal.

The Strategy Library should show strategy rules, versions, research history and validation status.

The Reports section should explain what the results mean.

### Simple terminology

I am still learning trading.

Use simple English and explain unfamiliar terms.

Do not fill the application with complicated terminology without explanations.

Use short descriptions, tooltips and contextual help.

The application should help me become more knowledgeable while I use it.

## 12. AUTOMATION AND SCHEDULING

MarketLab should keep working without me having to manually start every research task.

Implement controlled background scheduling.

Examples:

* Check data-feed health regularly.
* Monitor live prices while the market is open.
* Scan for opportunities on configured timeframes.
* Schedule research jobs.
* Analyse completed experiments.
* Generate research summaries.
* Identify stale data.
* Back up important records.
* Notify me when a meaningful event requires attention.

Make job frequency configurable.

Do not run endless duplicate backtests or consume unnecessary resources.

Provide a visible activity history showing what the system actually did.

## 13. DEVELOPMENT PRIORITIES

Do not attempt to build every capability at once.

Start by auditing the current application and then implement in this order:

### Priority 1: Make the current system trustworthy

* Rotate the exposed feed key.
* Restore and verify the live feed when the market reopens.
* Verify data freshness.
* Verify JustMarkets costs and specifications using demo trading.
* Update DECISIONS.md to the 26 December 2026 status.
* Preserve the sealed forward test.
* Verify backups and restore procedures.

### Priority 2: Build continuous research

* Research job queue.
* Strategy hypothesis generation.
* Automated candidate testing.
* Research history.
* Strategy comparison.
* Improvement proposals.
* Scheduled research cycles.

### Priority 3: Improve live intelligence

* Reliable market data.
* Multi-timeframe analysis.
* Market condition classification.
* Opportunity detection.
* Clear explanations.

### Priority 4: Complete trade assistance

* Entry and exit planning.
* Position sizing.
* Risk checks.
* Trade approval workflow.
* Actual execution recording.
* Trade outcome analysis.

### Priority 5: Product experience

* Improve the dashboard.
* Build a proper Research Centre.
* Improve the Live Market experience.
* Improve trade proposal presentation.
* Improve reports and explanations.
* Ensure the application works reliably on the deployed server.

## 14. HOW YOU MUST WORK

I want working software, not endless technical explanations.

For each milestone:

1. Inspect the existing implementation.
2. Explain briefly what you are changing.
3. Implement the feature.
4. Run tests.
5. Fix failures.
6. Update documentation.
7. Deploy where appropriate.
8. Tell me what I can actually use.

Do not claim a feature is complete when it is only a mockup.

Do not build buttons that do nothing.

Do not display invented research progress or fake market activity.

Use actual stored records and real job execution.

Make sensible engineering decisions without repeatedly asking me to approve ordinary technical choices.

Ask me only when an important decision genuinely requires my input.

## 15. FINAL PRODUCT EXPECTATION

I want to open MarketLab and find that it is actively doing useful work.

It should not wait for me to tell it to research a strategy.

It should not stop after concluding that three strategies failed.

It should continue investigating eligible market data, generating new hypotheses, testing them, learning from the outcomes and improving its understanding.

When a properly validated opportunity appears in the live market, it should prepare the trade and explain it to me.

I should be responsible for the final approval.

The goal is a continuously improving, evidence-driven trading assistant.

MarketLab must become a system that does the complex work and helps me understand and approve the decisions.

---

| Priority | Work | Why |
|---|---|---|
| 1 | Secure and restore the live feed | No live data means no live market intelligence. |
| 2 | Build the continuous research engine | This addresses your biggest frustration: research stopping after a conclusion. |
| 3 | Build the Research Centre UI | You need to see what MarketLab is doing, learning and investigating. |

One more important point: continuous research does not mean continuously changing the strategy used for live opportunities. Keep experimental strategies separate from approved ones. Only promote a strategy after it passes the required evidence and you approve the change.

I would also keep real-money execution disabled while no strategy has demonstrated a reliable edge.

The end goal is that you open MarketLab and can see something like:

* Currently monitoring: XAUUSD.
* Research jobs running: 3.
* New strategy hypotheses: 2.
* Experiments completed today: 5.
* Candidates rejected: 4.
* Candidates awaiting further validation: 1.
* Approved strategies: 0.
* Qualified live opportunities: 0.

Those numbers should come from actual work, never be manufactured to make the application look busy.
