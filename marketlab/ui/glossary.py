"""Plain-English meanings of the trading words used in the application (shown as tooltips and in lists)."""

TERMS: dict[str, str] = {
    "Win rate": "The share of trades that made money after costs.",
    "Drawdown": "How far the account fell from its previous highest value.",
    "Max drawdown": "The biggest fall from a previous high in the whole test.",
    "Expectancy": "What a trade makes or loses on average, over many trades.",
    "R": "One R is the amount risked on a trade (entry to stop loss). +0.5 R means the trade made half of what "
         "it risked; −1 R means it lost the full planned risk.",
    "Profit factor": "Money won by winning trades divided by money lost by losing trades. Above 1 means the "
                     "winners outweighed the losers.",
    "Spread": "The difference between the buying (ask) and selling (bid) price. You pay it on every trade.",
    "Slippage": "The difference between the price you expected and the price you actually got.",
    "Commission": "A fee the broker charges per trade.",
    "Swap": "A fee or credit for holding a position overnight. Your swap-free account pays none.",
    "Stop loss": "The price where a trade is closed to limit the loss.",
    "Take profit": "The price where a trade is closed to secure the planned profit.",
    "Risk/reward": "How much a trade aims to make compared with how much it risks. 1.5 : 1 aims for 1.5 times "
                   "the risk.",
    "Break-even win rate": "The win rate at which wins and losses cancel out, given the strategy's average win "
                           "and average loss. Winning more often than this makes money.",
    "ATR": "Average True Range: how far gold typically moves in a day. Used to measure trends and volatility "
           "in comparable units.",
    "Volatility": "How much the price is moving. High volatility means big daily swings.",
    "Trend": "The general direction over recent weeks. Here: is the last daily close above or below the "
             "20-day average?",
    "Out-of-sample": "Data the strategy was not designed or tuned on. Results there are the honest test.",
    "In-sample": "Data that was used to find or tune an idea. Results there look better than they really are.",
    "Holdout": "A final slice of data kept untouched for one last test.",
    "95% range": "If the test were repeated on similar data, the true average would usually fall in this range. "
                 "If it includes zero, the result could be luck.",
    # --- prices and orders -------------------------------------------------------------------------------------------
    "Bid": "The price you can sell at right now. A buy position is closed at the bid.",
    "Ask": "The price you can buy at right now. It is a little above the bid; the gap is the spread.",
    "Lot": "The size of a trade. On this XAUUSD.m contract 1 lot is 100 ounces of gold, so a 1.00 USD move is worth "
           "100 USD per lot; 0.01 lots is the smallest trade.",
    "Market order": "An order filled at once at the current price (ask for a buy, bid for a sell).",
    "Position size": "How many lots to trade so that hitting the stop loses the chosen share of the balance.",
    "Margin": "Money the broker sets aside while a trade is open. MT5 shows it in the order window.",
    # --- timeframes and the market ---------------------------------------------------------------------------------
    "M15": "15-minute bars: each bar is 15 minutes of prices (open, high, low, close).",
    "H1": "1-hour bars.",
    "H4": "4-hour bars.",
    "D1": "Daily bars. Here a gold day ends at 17:00 New York time, as at most brokers.",
    "Session": "A part of the trading day named after the city whose traders are most active: Asia, London, "
               "New York.",
    "Swing high / low": "A bar whose high (or low) is beyond the bars on both sides of it. It is only known once the "
                        "later bars have closed, so it is shown with that delay.",
    "Market condition": "A plain label for now: Trending, Ranging, Volatile or Mixed, from fixed rules on trend, "
                        "volatility and swings. A description, not a forecast.",
    "Key level": "A price where the market turned before, like yesterday's high or a recent swing low. Prices often "
                 "pause or turn near them.",
    "Economic calendar": "Scheduled news such as US jobs or inflation figures. High-importance releases often move "
                         "gold sharply within minutes.",
    "Live feed": "The prices your MT5 terminal sends to MarketLab every few seconds. Without it there are no live "
                 "opportunities.",
    # --- opportunities and trading ---------------------------------------------------------------------------------
    "Opportunity": "A moment when an approved strategy's frozen rules signal a trade on live prices. Not advice: "
                   "only a strategy with research support would make it a recommendation.",
    "Entry window": "The 15 minutes after a signal bar closes. The research entered at the start of the next bar, so "
                    "only this window matches what was tested.",
    "Ticket": "The exact order for MT5 that MarketLab prepares: volume, stop loss, take profit and when to close.",
    "Approve / reject": "Your decision on an opportunity. Approving saves the ticket and places no order; you enter "
                        "the trade in MT5 yourself. The first decision is final.",
    "Open risk": "The money you would lose if every open trade hit its stop loss at once.",
    "Daily loss limit": "The most you allow yourself to lose in one day, counting losses already closed, every open "
                        "stop and the new trade.",
    "Time exit": "The time a strategy closes a trade that has hit neither its stop nor its target.",
    # --- research --------------------------------------------------------------------------------------------------
    "Backtest": "Running a strategy's rules over past prices, with costs, to see what its trades would have done.",
    "Strategy": "A complete, written set of trading rules: when to enter, where the stop and target go, when to "
                "exit. Here they are frozen once approved; a change is a new version.",
    "Candidate": "A new idea for a strategy that the research engine writes down and tests. Most are rejected.",
    "Screening": "The research engine's first, cheaper test of a candidate on older data.",
    "Validation": "A stricter test on data the strategy was not built on. Passing it is required before anything "
                  "else.",
    "Forward test": "Testing on new prices that did not exist when the strategy was fixed. The most honest test.",
    "Multiple testing": "When many ideas are tested, some look good by luck. The research engine raises the bar to "
                        "pass for every extra idea it tries.",
    "Verdict": "PASS: met every fixed rule. FAIL: did not. INCONCLUSIVE: too little evidence either way. INVALID: "
               "the test itself could not be trusted. A PASS is not a promise of future profit.",
    "Research support": "A strategy has it only when its latest research verdict is PASS.",
    "Look-ahead bias": "Using information that was not available yet at the time of a decision. MarketLab's tests "
                       "check every rule for it.",
}


def explain(term: str) -> str:
    return TERMS.get(term, "")
