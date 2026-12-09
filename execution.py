"""Quote validation, execution costs, and portfolio replay for the notebook."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from market_data import QUOTE_COLUMNS


MAX_HOLDINGS = 20
NEW_POSITION_WEIGHT = 0.05
IMPACT_COEFFICIENT = 0.5
MARKET_TIMEZONE = "America/New_York"
FILL_COLUMNS = [
    "date", "cohort", "ticker", "side", "dollars", "adjusted_mid",
    "half", "sigma", "adv", "spread", "impact",
]


@dataclass
class Holding:
    units: float
    mark: float
    cohort: int


class ExecutionMarket:
    """Use local SIP quotes or request them when the replay needs them."""

    def __init__(self, stocks, etfs, quotes, settlements, alpaca=None):
        self.stocks = stocks
        self.etfs = etfs
        self.settlements = settlements
        self.alpaca = alpaca
        self.panels = {panel["asof"]: panel for panel in stocks.values()}
        self.quotes = {}
        self.requested = set()
        self.downloaded = []
        self._add_quotes(quotes)

    def _add_quotes(self, quotes):
        if quotes.empty:
            return
        quotes = quotes.copy()
        quotes["date"] = pd.to_datetime(quotes["date"]).dt.normalize()
        quotes["time"] = pd.to_datetime(quotes["time"], format="mixed", utc=True)
        quotes["asof"] = quotes["asof"].fillna("ETF").replace({"": "ETF", "etf": "ETF"})
        deadline = (
            (quotes["date"] + pd.Timedelta(hours=10, minutes=30))
            .dt.tz_localize(MARKET_TIMEZONE)
            .dt.tz_convert("UTC")
        )
        lag = (deadline - quotes["time"]).dt.total_seconds()
        for q in quotes.loc[lag.between(0, 90)].itertuples(index=False):
            if q.asof == "ETF":
                etf = self.etfs.get(q.ticker)
                opening = etf.at[q.date, "opening"] if etf is not None and q.date in etf.index else np.nan
            else:
                panel = self.panels.get(q.asof)
                if panel is None or q.date not in panel["days"] or q.ticker not in panel["tickers"]:
                    continue
                opening = panel["opening"].at[q.date, q.ticker]
            # Guard against adjusted and unadjusted quotes being on different share bases.
            if np.isfinite(opening) and opening > 0 and q.mid > 0 and abs(np.log(q.mid / opening)) < 0.20:
                key = (q.date, q.asof, q.ticker)
                if key in self.quotes:
                    raise ValueError(f"Duplicate eligible SIP snapshot for {key}")
                self.quotes[key] = (q.mid, q.half)

    def prepare_quotes(self, day, cohort, tickers):
        """Download unseen names together and remember requests that returned no quote."""
        if self.alpaca is None:
            return
        asof = "ETF" if cohort == "ETF" else self.stocks[cohort]["asof"]
        names = [ticker for ticker in tickers if (day, asof, ticker) not in self.requested]
        if names:
            rows = self.alpaca.quotes_at_1030(day, asof, names)
            self._add_quotes(pd.DataFrame(rows, columns=QUOTE_COLUMNS))
            self.downloaded.extend(rows)
            self.requested.update((day, asof, ticker) for ticker in names)

    def downloaded_quotes(self):
        """Return the SIP snapshots collected during the online replay."""
        return pd.DataFrame(self.downloaded, columns=QUOTE_COLUMNS)

    def equity_fill(self, day, ticker, cohort):
        panel = self.stocks.get(cohort)
        if panel is None or day not in panel["days"] or ticker not in panel["tickers"]:
            return None
        quote = self.quotes.get((day, panel["asof"], ticker))
        if quote is None:
            return None
        factor = panel["factor"].at[day, ticker]
        sigma = panel["sigma"].at[day, ticker]
        adv = panel["adv"].at[day, ticker]
        return _adjust_fill(quote, factor, sigma, adv)

    def spy_fill(self, day):
        quote = self.quotes.get((day, "ETF", "SPY"))
        if quote is None:
            return None
        factor, adv, sigma = self.etfs["SPY"].loc[day, ["factor", "adv", "sigma"]]
        return _adjust_fill(quote, factor, sigma, adv)


def _adjust_fill(quote, factor, sigma, adv):
    if not np.isfinite([factor, sigma, adv]).all() or factor <= 0 or adv <= 0:
        return None
    mid, half = quote
    return mid * factor, half, sigma, adv


def detailed_cost(dollars, half, sigma, adv):
    """Return dollar half-spread and square-root participation impact."""
    return dollars * half, dollars * IMPACT_COEFFICIENT * sigma * np.sqrt(dollars / adv)


def _fit_purchase(wanted, cash, half, sigma, adv):
    budget = max(0.0, min(cash, wanted))
    for _ in range(3):
        fees = sum(detailed_cost(budget, half, sigma, adv))
        budget = max(0.0, min(wanted, cash - fees))
    return budget


def _daily_row(day, cash, holdings, previous_nav, orders, spread, impact, missing):
    equity = sum(position.units * position.mark for position in holdings.values())
    nav = cash + equity
    return {
        "date": day, "nav": nav, "return": nav / previous_nav - 1,
        "equity_weight": equity / nav, "orders": orders, "spread": spread,
        "impact": impact, "missing": missing,
    }


def replay_equities(sessions, ranks, market, cash_returns, capital=1_000_000.0, hold_limit=40):
    """Return daily portfolio results and one row per simulated trade."""
    sessions = pd.DatetimeIndex(sessions)
    annual_closes = set(sessions.to_series().groupby(sessions.year).last().iloc[:-1])
    holdings = {}
    records, fills = [], []
    cash = previous_nav = capital

    for day in sessions:
        cash *= 1 + cash_returns.at[day]
        orders = missing = 0
        spread = impact = dollars_traded = 0.0
        ranking = () if day in annual_closes else ranks[day]
        retain = set(ranking[:hold_limit])

        # Process corporate actions and exits before making new purchases.
        if market.alpaca is not None:
            exits = []
            for ticker, position in holdings.items():
                settlement = market.settlements.get((position.cohort, ticker))
                if settlement is not None and day >= settlement[0]:
                    continue
                if position.cohort != day.year:
                    raise RuntimeError(
                        f"The year-end exit for {ticker} did not fill. The downloaded prior-year "
                        "panel cannot price that position in the next year."
                    )
                if ticker not in retain:
                    exits.append(ticker)
            market.prepare_quotes(day, day.year, exits)

        for ticker, position in list(holdings.items()):
            settlement = market.settlements.get((position.cohort, ticker))
            if settlement is not None and day >= settlement[0]:
                cash += position.units * settlement[1]
                del holdings[ticker]
                continue
            if ticker in retain and position.cohort == day.year:
                continue
            quote = market.equity_fill(day, ticker, position.cohort)
            if quote is None:
                # An unsuccessful exit stays in the portfolio for subsequent checks.
                missing += 1
                continue
            size = quote[0] * position.units
            spread_cost, impact_cost = detailed_cost(size, *quote[1:])
            cash += size - spread_cost - impact_cost
            spread += spread_cost
            impact += impact_cost
            orders += 1
            dollars_traded += size
            fills.append((day, position.cohort, ticker, "sell", size, *quote, spread_cost, impact_cost))
            del holdings[ticker]

        entries = [ticker for ticker in ranking[:MAX_HOLDINGS] if ticker not in holdings]
        if len(holdings) < MAX_HOLDINGS and cash > 1.0:
            market.prepare_quotes(day, day.year, entries)
        for ticker in entries:
            if len(holdings) >= MAX_HOLDINGS or cash <= 1.0:
                break
            quote = market.equity_fill(day, ticker, day.year)
            if quote is None:
                missing += 1
                continue
            size = _fit_purchase(NEW_POSITION_WEIGHT * previous_nav, cash, *quote[1:])
            if size <= 1.0:
                continue
            spread_cost, impact_cost = detailed_cost(size, *quote[1:])
            cash -= size + spread_cost + impact_cost
            spread += spread_cost
            impact += impact_cost
            orders += 1
            dollars_traded += size
            holdings[ticker] = Holding(size / quote[0], quote[0], day.year)
            fills.append((day, day.year, ticker, "buy", size, *quote, spread_cost, impact_cost))

        for ticker, position in holdings.items():
            if position.cohort == day.year:
                close = market.stocks[day.year]["close"].at[day, ticker]
                if np.isfinite(close):
                    position.mark = close
        row = _daily_row(day, cash, holdings, previous_nav, orders, spread, impact, missing)
        row["dollars_traded"] = dollars_traded
        row["holdings"] = len(holdings)
        assert row["nav"] > 0 and len(holdings) <= MAX_HOLDINGS
        records.append(row)
        previous_nav = row["nav"]

    return pd.DataFrame(records).set_index("date"), pd.DataFrame(fills, columns=FILL_COLUMNS)


def replay_spy(sessions, market, cash_returns, capital=1_000_000.0):
    """Buy SPY once at the first session's SIP quote, then hold it."""
    sessions = pd.DatetimeIndex(sessions)
    cash = previous_nav = capital
    holdings, records = {}, []
    for day in sessions:
        cash *= 1 + cash_returns.at[day]
        orders = missing = 0
        spread = impact = 0.0
        if day == sessions[0]:
            market.prepare_quotes(day, "ETF", ["SPY"])
            quote = market.spy_fill(day)
            if quote is None:
                missing += 1
            elif cash > 0.01:
                size = _fit_purchase(cash, cash, *quote[1:])
                if size > 0.01:
                    spread, impact = detailed_cost(size, *quote[1:])
                    holdings["SPY"] = Holding(size / quote[0], quote[0], day.year)
                    cash -= size + spread + impact
                    orders += 1
        if "SPY" in holdings:
            position = holdings["SPY"]
            if position.units <= 1e-8:
                del holdings["SPY"]
            else:
                close = market.etfs["SPY"].at[day, "close"]
                if np.isfinite(close):
                    position.mark = close
        row = _daily_row(day, cash, holdings, previous_nav, orders, spread, impact, missing)
        records.append(row)
        previous_nav = row["nav"]
    return pd.DataFrame(records).set_index("date")
