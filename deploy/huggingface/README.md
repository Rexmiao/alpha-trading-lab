---
title: Alpha Lab Simulator
emoji: 📈
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: Bilingual, bounded AI alpha learning simulations
---

# Alpha Lab Simulator

[Launch Research Lab](https://alphalab.levyquant.ai/) ·
[Hugging Face project](https://huggingface.co/spaces/Rexymiao/alpha-trading-lab) ·
[Research index](https://github.com/Rexmiao/alpha-trading-lab/blob/main/docs/research/README.md)

Related: [Research Desk](https://research.levyquant.ai/) ·
[Equity Research](https://github.com/Rexmiao/equity-research) ·
[Lévy Quant research section](https://levyquant.ai/#invest)

These are two entrypoints to the same application. The standalone app URL opens
the research interface directly; the project page also provides Files and the
Space's deployment information.

The interface starts in English. A manual English/中文 choice is saved only in
this browser and restored on later visits. If browser storage is blocked, the
choice still works for the current session. Changing language does not train
models, fetch prices or submit trades.

A Chinese/English Streamlit teaching app for the path from historical features
and future-return labels to model training, held-out evaluation and constrained
portfolio weights. Synthetic teaching observations are explicitly labeled.
The primary input is a bounded OHLCV CSV supplied by a visitor. An optional
online mode retrieves public Yahoo daily history for 3–8 US stocks/ETFs and a
benchmark, with explicit source and adjustment metadata.

Deployment status and verified public entrypoints are recorded in the
[project deployment guide](https://github.com/Rexmiao/alpha-trading-lab/blob/main/docs/HUGGINGFACE_DEPLOYMENT.md).
The package manifest verifies source integrity; container startup and successful
page interactions are checked separately. The container build checks NumPy,
pandas and PyArrow table conversion before publishing the image.

## Scope

- Run bounded simulations and public history requests only after an explicit user action.
- Study frozen QQQ, SPY and DIA premarket gains and first-30-minute opening
  downside using audited, dimensionless daily statistics derived from moomoo
  one-minute history. The reference covers 2025-11-27 through 2026-11-26 and is
  not a live feed. Choose ETFs, enter a custom gain cutoff such as 1.25%, and
  explicitly compare sample counts, downside distributions, every event date
  and a baseline using the same eligible days. Only derived research JSON is
  downloadable; no original minute OHLCV or absolute prices are included.
  Missing coverage and zero-event cases remain unavailable, not zero-probability
  forecasts. Threshold comparisons are exploratory, not a profitable strategy.
- Download a session-only online price CSV snapshot and source JSON for repeatability; provider errors are explicit and never replaced with synthetic data.
- Compare Ridge, MLP, resampling and conditional-DDPM augmentation.
- Study three independent 5-minute support/resistance rules: support bounce,
  resistance breakout and breakout-retest confirmation. Frozen zones come from
  the immediately preceding complete XNYS RTH session, never today's final range
  or future pivots. Confirm on completed bars, execute at a later open, charge
  costs and flatten at the scheduled final-bar open; no intrabar stops or OCO.
  Published private moomoo snapshots, visitor CSV and explicit teaching inputs
  are separated. The initial session forms levels and is excluded from returns;
  short samples suppress annualized statistics.
- Study options structure through a point-in-time data audit, full-chain BSM
  GEX scenarios and an independent exact Max Pain calculator. Only explicit,
  fictional TOY inputs run in this first version. Unknown dealer inventory,
  missing historical OI clocks and unavailable predictive results remain visible;
  no actual dealer positions or GEX/Max Pain strategy performance are claimed.
- Compare nine inventory-direction methods and their data gates. A separate
  local-only Cboe sample audit checks observed MM buy/sell accounting; those
  exchange samples and derived contract flows are not part of this public
  package. The page offers a fictional initial-inventory sensitivity example,
  with no calibrated MM probabilities or inferred real positions.
- Language selection and all nine study links appear above the main content;
  data and execution parameters stay in the collapsible sidebar, with less-used
  settings grouped under Advanced settings. Language changes retain report bytes.
- Read a frozen one-year, 5-minute backtest of a three-bar fractal entry with
  EMA20/50/100 pullbacks on six symbols at four reward multiples. Choose the
  direction and costs, type a position per trade (or a risk per trade with a
  position limit), and the page recomputes return, maximum drawdown, volatility,
  Sharpe, Sortino and Calmar from the frozen trades. The packaged reference holds
  per-trade derived values only (stop distance, result in R, daily returns), with
  no prices or volumes. These are offline backtest figures, not account results.
- Measure daily market Beta with a predeclared 126- or 252-return OLS window.
  Compare high/low Beta, eligible-universe equal weight, 80% SPY/cash and 100%
  SPY over one common evaluation window, with next-open integer-share execution
  and per-side costs. Stock baskets target 80% stocks/20% cash; Beta ranks are
  relative to this thematic universe, not official indices or BAB replication.
  A bilingual mathematics tab separates Beta, total volatility and alpha.
- The Beta page reads published daily bars from the independent `daily/`
  namespace of the same private dataset, with the same dataset-only read secret;
  visitors can alternatively upload a bounded daily CSV. Original private daily
  OHLCV is not downloadable. Derived research JSON includes provenance, settings,
  measurements, holdings and curves, with no brokerage or order interface.
- Explore four daily rules or a separate 5-minute momentum/trend page with
  UTC bar-start CSV inputs, exchange-calendar RTH validation, daily aggregation
  and bilingual mathematical explanations. Intraday fills are OHLC proxies;
  synthetic and uploaded data remain explicitly separated.
- Optionally read a published moomoo 5-minute snapshot from the fixed private
  dataset `Rexymiao/alpha-trading-snapshots`. Configure the server-only variable
  `ALPHA_SNAPSHOT_DATASET` and dedicated read secret `ALPHA_SNAPSHOT_READ_TOKEN`.
  No broker credentials are used. Missing configuration fails explicitly;
  raw snapshot CSV download is unavailable, while research JSON is downloadable.
  The dataset and local publisher being ready does not configure the Space:
  add both entries in this Space's Settings → Variables and secrets, save and
  restart it. Use a dataset-only read token, separate from the local write token
  and the GitHub source-deployment token.
- Keep uploaded CSV and results in the current session; the package contains no
  saved market data, local research results, models, credentials or account data.
- No connection to a desktop broker, no account access and no order submission.
  A cloud container cannot reach a user's desktop loopback service.

Uploading a CSV sends it to the Space's Python process for analysis. It is not
browser-only computation. Supply only standard daily or 5-minute OHLCV content that you
intend the service to process; do not include accounts or credentials.

## Hugging Face setup

Create a **Docker** Space, then upload all files from the generated bundle at
the Space repository root, preserving `hf_space/` and `research/` directories.
Do not upload the parent research repository or a ZIP as a single runtime file.
The Dockerfile runs Streamlit on `0.0.0.0:7860` as non-root UID 1000, with CPU
math-library threads limited to one. CSV, teaching and public daily-history modes
need no broker key or HF token. The private snapshot source requires only its
dedicated dataset read secret; the GitHub deployment token is never reused.

Current Hugging Face documentation requires a paid personal PRO plan to create
a new Docker Space on CPU Basic. CPU Basic itself has no hourly hardware charge;
that does not make new Docker Space creation available to every free account.
Account eligibility and billing choices must be checked before creation.
No account login, payment or Space creation is performed by this package.

CPU Basic can sleep after inactivity. Runtime disk is ephemeral: restarts can
lose files and sessions. This demo does not require persistent storage and must
not treat local container files as a durable research archive.

## Optional local Docker check

Run these commands inside the generated bundle, if Docker is installed:

```sh
docker build -t alpha-lab-simulator .
docker run --rm -p 7860:7860 alpha-lab-simulator
```

Then visit `http://localhost:7860`. A successful local container check still
does not constitute a Hugging Face deployment.

## Sources and deployment requirements

- [Docker Spaces](https://huggingface.co/docs/hub/spaces-sdks-docker)
- [Streamlit Docker recommendation](https://huggingface.co/docs/hub/spaces-sdks-streamlit)
- [Account and hardware requirements](https://huggingface.co/docs/hub/spaces-overview)
- [Ephemeral storage](https://huggingface.co/docs/hub/spaces-storage)
- [Source project](https://github.com/Rexmiao/alpha-trading-lab)

The GitHub Pages teaching website remains independent of this optional Python
app. Neither synthetic results nor one historical test establish a trading edge.
