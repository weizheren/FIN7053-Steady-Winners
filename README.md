# Steady Winners

**FIN 7053 · Algorithmic Trading**  
**Weizhe Ren · University of Cincinnati**

[GitHub repository](https://github.com/weizheren/FIN7053-Steady-Winners) · [Presentation](FIN7053_Steady_Winners.pptx) · [Backtest notebook](FIN7053_Steady_Winners_Backtest.ipynb) · [Illustrative examples](Illustrative_Examples.ipynb)

## Strategy

Steady Winners is a long-only strategy that combines **smooth momentum** and **low volatility**. Each year, it selects the 100 most recently listed stocks among the 500 largest eligible U.S. stocks. Each trading day, it screens for positive 6–1 momentum and ranks the remaining stocks by how frequently they rose and how much their daily returns varied.

The strategy considers new positions in the **top 20** and keeps existing positions through **rank 40**, with up to 20 holdings. It forms signals after the close and simulates trades at **10:30 a.m. Eastern time** on the next trading day using Alpaca SIP quotes. Net returns reflect bid–ask spreads and modeled market impact.

## Run the notebooks

Use Python 3.11 with Jupyter. Install the project dependencies with `python -m pip install numpy==1.26.4 pandas==2.2.3 pyarrow==20.0.0 matplotlib==3.8.4 statsmodels==0.14.4 requests==2.32.3`.

- **[Illustrative examples](Illustrative_Examples.ipynb)** runs on its own. It shows two synthetic price paths with the same cumulative return and daily volatility, followed by a six-stock ranking example. Both examples use synthetic inputs embedded in the notebook.
- **[Backtest notebook](FIN7053_Steady_Winners_Backtest.ipynb)** contains the historical analysis, including weight selection, execution, performance comparisons, and standard OLS regression summaries with Newey–West standard errors. The saved outputs can be viewed on GitHub.

## Data needed to rerun the backtest

The historical data are not hosted in this repository. To reproduce the reported results, place the original local data bundle in a `data/` folder beside the backtest notebook and both Python helpers.

| Local path | Contents |
| --- | --- |
| `data/crsp/` | CRSP and CRSP-based JKP inputs for annual stock selection. |
| `data/alpaca/` | Daily stock and ETF bars and historical SIP quotes. |
| `data/ff6/` | Daily Fama–French five factors, momentum, and the risk-free rate. |
| `data/project_inputs/settlements.parquet` | Reviewed corporate-action settlement records used by the replay. |

Section 1 of the backtest notebook defaults to reading local data. Set `ALPACA_SOURCE` or `FF6_SOURCE` to `"download"` to retrieve that source separately. Alpaca downloads require the `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY` environment variables and historical SIP access. The CRSP/JKP inputs and settlement records are required locally in either mode. Fresh downloads may produce different results from the original snapshots.

[`market_data.py`](market_data.py) handles data loading, downloads, and preparation. [`execution.py`](execution.py) handles quote validation, transaction costs, and portfolio accounting. The backtest notebook calls both helpers when you select **Run All**.

## Backtest results

The **75% smoothness / 25% low volatility** weights were selected in **2022–2023** and held fixed for the **January 2024–November 2026** evaluation. Each portfolio starts with **$1 million**.

| Portfolio | Cumulative net return | Annualized Sharpe | Maximum drawdown |
| --- | ---: | ---: | ---: |
| **75/25 strategy** | **120.30%** | **0.978** | 30.06% |
| 100/0 smoothness only | 101.88% | 0.813 | 32.78% |
| 0/100 low volatility only | 44.68% | 0.535 | 26.28% |
| SPY buy and hold | 60.46% | 0.827 | 18.75% |

The 75/25 strategy led all three benchmarks on net return and Sharpe in this backtest and experienced a deeper drawdown than SPY. The daily Fama–French five-factor plus momentum regression uses **689 trading days through September 30, 2026**. Estimated annualized alpha was **4.17%** (*p* = 0.578), leaving substantial uncertainty about risk-adjusted outperformance.
