"""Read saved inputs or download Alpaca and French data for the research notebook."""

from pathlib import Path
import os
import shutil
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile

import pandas as pd
import requests


NEW_YORK = "America/New_York"
ALPACA_DATA = "https://data.alpaca.markets/v2/stocks/"
FRENCH_DATA = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
FRENCH_ARCHIVES = {
    "ff5_daily.zip": "F-F_Research_Data_5_Factors_2x3_daily_CSV.zip",
    "momentum_daily.zip": "F-F_Momentum_Factor_daily_CSV.zip",
}
TEST_END = pd.Timestamp("2026-11-30")
BAR_LOOKBACK_DAYS = 385
QUOTE_COLUMNS = ("date", "asof", "ticker", "time", "mid", "half")


def read_crsp(directory):
    """Read the licensed annual CRSP/JKP screening inputs."""
    annual = pd.read_parquet(Path(directory) / "annual_inputs.parquet")
    return annual.assign(asof=pd.to_datetime(annual["asof"]),
                         listing_start=pd.to_datetime(annual["listing_start"]))


def read_alpaca(directory):
    """Read the saved daily bars and valid SIP snapshots for offline replay."""
    directory = Path(directory)
    equities = pd.read_parquet(directory / "equity_bars.parquet")
    etfs = pd.read_parquet(directory / "etf_bars.parquet")
    quotes = pd.read_parquet(directory / "sip_quotes.parquet", columns=list(QUOTE_COLUMNS))
    equities = equities.assign(date=pd.to_datetime(equities["date"]))
    etfs = etfs.assign(date=pd.to_datetime(etfs["date"]))
    quotes = quotes.assign(date=pd.to_datetime(quotes["date"]),
                           asof=quotes["asof"].fillna("ETF").astype(str))
    for frame, key in ((equities, ["year", "date", "ticker"]), (etfs, ["date", "ticker"]),
                       (quotes, ["date", "asof", "ticker"])):
        if frame.duplicated(key).any():
            raise ValueError(f"Duplicate records for {key}.")
    return equities, etfs, quotes


def ny_time(day, clock):
    return pd.Timestamp(f"{pd.Timestamp(day):%Y-%m-%d} {clock}", tz=NEW_YORK)


class AlpacaHistory:
    """Optional Alpaca historical data client. Credentials come from the environment."""

    def __init__(self):
        key = os.environ.get("APCA_API_KEY_ID")
        secret = os.environ.get("APCA_API_SECRET_KEY")
        if not key or not secret:
            raise RuntimeError("Set APCA_API_KEY_ID and APCA_API_SECRET_KEY before refreshing Alpaca data.")
        self.session = requests.Session()
        self.session.headers.update({"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})

    def pages(self, endpoint, **params):
        """Use API pagination and retry transient rate limits and server errors."""
        while True:
            for attempt in range(4):
                response = self.session.get(ALPACA_DATA + endpoint, params=params, timeout=60)
                if response.status_code not in (429, 500, 502, 503, 504):
                    break
                if attempt < 3:
                    time.sleep(2**attempt)
            response.raise_for_status()
            page = response.json()
            yield page
            token = page.get("next_page_token")
            if not token:
                break
            params["page_token"] = token

    def bars(self, tickers, first, last, adjustment, asof=None):
        names = sorted(set(tickers))
        params = dict(symbols=",".join(names), start=ny_time(first, "00:00").isoformat(),
                      end=ny_time(last, "23:59").isoformat(), feed="sip", timeframe="1Day",
                      adjustment=adjustment, limit=10000)
        rows = []
        for i in range(0, len(names), 100):
            params["symbols"] = ",".join(names[i:i + 100])
            if asof is not None:
                params["asof"] = asof
            for page in self.pages("bars", **params):
                for ticker, bars in (page.get("bars") or {}).items():
                    rows.extend({"ticker": ticker, **bar} for bar in bars)
        if not rows:
            raise ValueError(f"Alpaca returned no {adjustment} SIP bars for {first} to {last}.")
        frame = pd.DataFrame(rows)
        frame["date"] = (pd.to_datetime(frame.pop("t"), format="mixed", utc=True)
                         .dt.tz_convert(NEW_YORK).dt.tz_localize(None).dt.normalize())
        return frame.drop_duplicates(["date", "ticker"])

    def quotes_at_1030(self, day, asof, tickers):
        """Take the most recent valid two-sided quote in a 12s, then 90s window."""
        day = pd.Timestamp(day).normalize()
        end = ny_time(day, "10:30")
        missing = set(tickers)
        result = {}
        for seconds in (12, 90):
            start = end - pd.Timedelta(seconds=seconds)
            names = sorted(missing)
            for i in range(0, len(names), 75):
                pending = set(names[i:i + 75])
                params = dict(symbols=",".join(sorted(pending)), sort="desc", feed="sip",
                              start=start.isoformat(), end=end.isoformat(), limit=10000)
                if asof not in (None, "ETF"):
                    params["asof"] = asof
                for page in self.pages("quotes", **params):
                    for ticker, entries in (page.get("quotes") or {}).items():
                        if ticker not in pending:
                            continue
                        for row in entries:
                            bid, ask = row.get("bp"), row.get("ap")
                            if not (bid and ask and 0 < bid <= ask and
                                    (row.get("bs") or 0) > 0 and (row.get("as") or 0) > 0):
                                continue
                            timestamp = pd.to_datetime(row.get("t"), utc=True, errors="coerce")
                            if pd.notna(timestamp) and start <= timestamp <= end:
                                result[ticker] = {
                                    "date": day, "asof": asof or "ETF", "ticker": ticker, "time": timestamp,
                                    "mid": (bid + ask) / 2, "half": (ask - bid) / (ask + bid),
                                }
                                pending.remove(ticker)
                                missing.remove(ticker)
                                break
                    if not pending:
                        break
            if not missing:
                break
        return list(result.values())


def _download_bars(api, names, first, last, asof=None):
    raw = api.bars(names, first, last, "raw", asof)[["date", "ticker", "o", "c", "v"]]
    adj = api.bars(names, first, last, "all", asof)[["date", "ticker", "c"]]
    keys = ["date", "ticker"]
    raw = raw.rename(columns={"o": "raw_open", "c": "raw_close", "v": "volume"})
    return raw.merge(adj.rename(columns={"c": "adj_close"}), on=keys, how="outer", validate="one_to_one")


def download_alpaca_bars(api, pools, dev_start, test_end):
    """Download daily bars from November memberships and explicit research dates."""
    dev_start, test_end = pd.Timestamp(dev_start), pd.Timestamp(test_end)
    if dev_start > test_end:
        raise ValueError("The development start must be on or before the test end.")
    lookback = pd.Timedelta(days=BAR_LOOKBACK_DAYS)
    stock_frames = []
    for year in range(dev_start.year, test_end.year + 1):
        _, members = pools[(year, 11)]
        names = members["ticker"].tolist()
        start = pd.Timestamp(year, 1, 1) - lookback
        end = min(pd.Timestamp(year, 12, 31), test_end)
        anchor = str(pd.Timestamp(year - 1, 12, 31).date())
        stock_frames.append(_download_bars(api, names, start, end, anchor).assign(year=year))
    etf_start = pd.Timestamp(dev_start.year, 1, 1) - lookback
    etfs = _download_bars(api, ("SPY", "BIL"), etf_start, test_end)
    return pd.concat(stock_frames, ignore_index=True), etfs


def download_french(target):
    """Download and validate both public French archives before writing the target files."""
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target) as temporary:
        staging = Path(temporary)
        for name, remote in FRENCH_ARCHIVES.items():
            with requests.get(FRENCH_DATA + remote, stream=True, timeout=60) as response:
                response.raise_for_status()
                with (staging / name).open("wb") as archive:
                    shutil.copyfileobj(response.raw, archive)
            with ZipFile(staging / name) as archive:
                if not any(item.lower().endswith(".csv") for item in archive.namelist()) or archive.testzip():
                    raise ValueError(f"Invalid French factor ZIP: {name}")
        for name in FRENCH_ARCHIVES:
            (staging / name).replace(target / name)
    return target


def annual_universes(source):
    """Apply the screens before the 500-stock and youngest-fifth ranks."""
    pools, funnel = {}, []
    for (year, month), month_end in source.groupby(["year", "month"], sort=True):
        date = month_end["asof"].iloc[0]
        flag = (
            month_end["ticker"].notna()
            & month_end["raw_close"].gt(5)
            & month_end["market_equity"].gt(0)
            & month_end["listing_start"].le(date - pd.DateOffset(years=1))
        )
        eligible = (month_end.loc[flag].sort_values(["market_equity", "permno"], ascending=[False, True])
                    .drop_duplicates("ticker"))
        large = eligible.head(500)
        youngest = (large.sort_values(["listing_start", "market_equity"], ascending=[False, False])
                    .head(len(large) // 5).set_index("permno"))
        pools[(int(year), int(month))] = date, youngest
        funnel.append((year, month, date, len(month_end), len(eligible), len(large), len(youngest)))
    columns = ["Trading year", "Formation month", "Reference date", "Monthly records",
               "Eligible stocks", "Largest stocks", "Youngest stocks"]
    return pools, pd.DataFrame(funnel, columns=columns)


def market_panels(equities, etfs, pools):
    """Align on the SPY calendar and compute lagged, point-in-time cost features."""
    etfs = etfs.set_index(["ticker", "date"]).sort_index()
    calendar = etfs.loc["SPY", "raw_close"].dropna().index
    benchmarks = {}
    for name in ("SPY", "BIL"):
        frame = etfs.loc[name].reindex(calendar)
        close = frame["adj_close"]
        returns = close.pct_change(fill_method=None)
        benchmarks[name] = pd.DataFrame({
            "close": close,
            "opening": frame["raw_open"],
            "factor": close / frame["raw_close"],
            "sigma": returns.rolling(20, min_periods=15).std().shift(1),
            "adv": (frame["raw_close"] * frame["volume"]).rolling(20, min_periods=15).mean().shift(1),
        })
    assert benchmarks["SPY"]["close"].notna().all() and benchmarks["BIL"]["close"].notna().all()
    stocks = {}
    for year, frame in equities.groupby("year", sort=True):
        date, members = pools[(int(year), 11)]
        names = members["ticker"].tolist()
        days = calendar[(calendar >= frame["date"].min()) & (calendar <= min(pd.Timestamp(year, 12, 31), TEST_END))]

        def wide(field):
            return frame.pivot(index="date", columns="ticker", values=field).reindex(index=days, columns=names)

        raw, close, opening = (wide(name).where(lambda x: x.gt(0)) for name in ["raw_close", "adj_close", "raw_open"])
        returns = close.pct_change(fill_method=None)
        stocks[int(year)] = {
            "asof": str(date.date()), "tickers": names, "days": days, "raw": raw, "close": close,
            "opening": opening, "factor": close / raw,
            "sigma": returns.rolling(20, min_periods=15).std().shift(1),
            "adv": (raw * wide("volume")).rolling(20, min_periods=15).mean().shift(1),
        }
    return calendar, stocks, benchmarks
