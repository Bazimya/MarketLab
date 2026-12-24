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
}


def explain(term: str) -> str:
    return TERMS.get(term, "")
