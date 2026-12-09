# Steady Winners

**FIN 7053 · Algorithmic Trading**  
**Weizhe Ren · University of Cincinnati**

[Presentation](FIN7053_Steady_Winners.pptx) · [Backtest notebook](FIN7053_Steady_Winners_Backtest.ipynb)

## Strategy

Steady Winners is a long-only strategy that combines **smooth momentum** and **low volatility**. Each year, it takes the 100 most recently listed stocks among the 500 largest eligible U.S. stocks. Each trading day, it screens for positive 6–1 momentum and ranks the remaining stocks by how often they rose and how much their daily returns varied.

The strategy considers new positions in the **top 20** and keeps existing positions through **rank 40**, with up to 20 holdings. It forms signals after the close and simulates trades at **10:30 a.m. New York time** the next trading day using Alpaca SIP quotes. Returns include bid–ask spread and modeled market impact.

## Run the backtest

1. Download and extract the repository. Keep the notebook, both helper files, and `data/` in the same folder.
2. Use a Python 3.11 environment with Jupyter. Install the dependencies with `python -m pip install numpy==1.26.4 pandas==2.2.3 pyarrow==20.0.0 matplotlib==3.8.4 statsmodels==0.14.4 requests==2.32.3`.
3. Open [FIN7053_Steady_Winners_Backtest.ipynb](FIN7053_Steady_Winners_Backtest.ipynb) and select **Run All**.

The default run uses the included data without internet access or an API key. In Section 1, `ALPACA_SOURCE` and `FF6_SOURCE` can each be set to `"download"` to refresh that source. Alpaca downloads require API credentials and historical SIP access.

## Files and data

| Path | Purpose |
| --- | --- |
| [`market_data.py`](market_data.py) | Loads data, handles optional downloads, and prepares daily market data. |
| [`execution.py`](execution.py) | Simulates trades, calculates execution costs, and tracks cash and holdings. |
| [`data/crsp/`](data/crsp/) | CRSP and CRSP-based JKP inputs for the annual stock pools. |
| [`data/alpaca/`](data/alpaca/) | Daily stock and ETF bars and historical SIP quotes. |
| [`data/ff6/`](data/ff6/) | Daily Fama–French five factors, momentum, and the risk-free rate. |
| [`data/project_inputs/`](data/project_inputs/) | Reviewed corporate-action settlements and illustrative price paths. |

## Backtest results

The **75% smoothness / 25% low volatility** weights were selected in **2022–2023** and held fixed for the **January 2024–November 2026** evaluation. Each portfolio starts with **$1 million**.

| Portfolio | Cumulative net return | Annualized Sharpe | Maximum drawdown |
| --- | ---: | ---: | ---: |
| **75/25 strategy** | **120.30%** | **0.978** | 30.06% |
| 100/0 smoothness only | 101.88% | 0.813 | 32.78% |
| 0/100 low volatility only | 44.68% | 0.535 | 26.28% |
| SPY buy and hold | 60.46% | 0.827 | 18.75% |

The 75/25 strategy led all three benchmarks on net return and Sharpe in this backtest, with a deeper drawdown than SPY. The daily Fama–French five-factor plus momentum regression through September 2026 estimates **4.17% annualized alpha** (*p* = 0.578), leaving substantial uncertainty about risk-adjusted outperformance.
