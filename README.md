# ChainPulse

A modular, real-time Ethereum wallet and whale transaction alert bot built with Python and `web3.py`. ChainPulse polls new blocks over JSON-RPC, filters native ETH transfers involving a tracked address at or above a configurable threshold, and delivers formatted HTML alerts with Etherscan links straight to Telegram.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![web3.py](https://img.shields.io/badge/web3.py-8.0.0-F16822)
![Ethereum](https://img.shields.io/badge/Ethereum-Mainnet%20%2F%20Sepolia-3C3C3D?logo=ethereum&logoColor=white)
![Telegram](https://img.shields.io/badge/Alerts-Telegram%20Bot%20API-26A5E4?logo=telegram&logoColor=white)

## Why I Built This

Monitoring high-value on-chain wallet activity is a core building block for Web3 security, treasury operations, and trading desks. Rather than putting everything in a single script, ChainPulse separates configuration validation, block monitoring, and notification formatting into focused modules with `Decimal` arithmetic, transaction deduplication, and secret isolation via `.env`.

## Architecture

```mermaid
flowchart TD
    A["Ethereum Node<br/>(Alchemy JSON-RPC)"] -->|"Poll new blocks"| B["src/monitor.py<br/>WalletMonitor"]
    C[".env Config"] --> D["src/config.py<br/>Settings Validation"]
    D --> B
    B -->|"Filter >= threshold & dedupe"| E["src/notifier.py<br/>TelegramNotifier"]
    E -->|"HTTPS sendMessage"| F["Telegram Chat<br/>Alert + Etherscan Link"]
```

### Project Structure

```text
chainpulse/
├── assets/              # Screenshots for documentation
├── src/
│   ├── __init__.py      # Package marker
│   ├── config.py        # Loads & validates .env settings
│   ├── notifier.py      # Formats HTML alerts and calls Telegram Bot API
│   ├── monitor.py       # Polls blocks, filters native ETH transfers, deduplicates tx hashes
│   └── main.py          # Entry point, logging setup, graceful Ctrl+C shutdown
├── .env.example         # Safe configuration template (no real keys)
├── .gitignore           # Excludes .env, venv/, and bytecode
├── requirements.txt     # Pinned Python dependencies
└── README.md
```

## Key Features

* **Real-time block polling:** Tracks Ethereum Mainnet or Sepolia (configurable via `RPC_URL` and `EXPLORER_BASE_URL`) without running a local node.
* **Precision-safe filtering:** Converts Wei to ETH with `Decimal` to prevent binary floating-point rounding drift and catches `INCOMING`, `OUTGOING`, and `SELF-TRANSFER` events.
* **Duplicate & crash protection:** Maintains a bounded sliding window (`deque(maxlen=500)`) of alerted transaction hashes, handles `to: None` contract-creation transactions, caps catch-up scans (`MAX_BLOCKS_PER_POLL = 10`), and normalizes hashes with `to_0x_hex()` for `web3.py` 8.0.0 compatibility.
* **Fail-fast config validation:** Verifies checksum addresses, API placeholder leaks, positive polling intervals, and numeric thresholds before starting the polling loop.
* **Rate-limit resilient delivery:** Throttles Telegram sends and retries HTTP `429` responses using `retry_after` so burst alerts are not dropped.
* **Secret hygiene:** Loads credentials strictly from `.env`, excluded from Git via `.gitignore`.

## Demo Screenshots

<!-- Replace these files in assets/ with your cropped screenshots (never capture .env or API keys). -->

| Telegram Alert Feed | Live Terminal Scanner |
| :---: | :---: |
| <img src="assets/telegram-alerts.jpg" alt="ChainPulse Telegram Alerts" width="240" /> | <img src="assets/terminal-logs.png" alt="ChainPulse Terminal Output" width="580" /> |

### Verified Live Test Run (Ethereum Mainnet)

* **Chain ID:** `1` (Ethereum Mainnet)
* **Sample target:** Public exchange hot wallet (`0x46340b20830761efd32832A74d7169B29FEB9758`)
* **Test threshold:** `0.001 ETH` at a `12s` poll interval
* **Result:** Scanned blocks `26684084`–`26684099` with zero errors; delivered 1 startup message and 2 live outgoing alerts (`0.509493 ETH` in block `26684084` and `0.014416 ETH` in block `26684096`), matching the demo screenshots above.

## Quick Start (Ubuntu Linux)

### 1. Prerequisites

* Python 3.10 or newer (`python3 --version`; verified on Python 3.14.4)
* `git`, `python3-venv`, and `pip`
* A free [Alchemy](https://www.alchemy.com/) Ethereum RPC URL (Mainnet or Sepolia)
* A Telegram bot token from [`@BotFather`](https://t.me/BotFather) and your numeric Chat ID

### 2. Clone and Install

```bash
git clone https://github.com/indravarshithyadav/chainpulse.git
cd chainpulse
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Configure Environment Variables

```bash
cp .env.example .env
nano .env
```

Fill in `.env` with your credentials and target wallet:

| Variable | Description | Example |
| :--- | :--- | :--- |
| `RPC_URL` | Alchemy HTTPS endpoint (Mainnet or Sepolia) | `https://eth-mainnet.g.alchemy.com/v2/YOUR_KEY` |
| `TELEGRAM_BOT_TOKEN` | Token issued by `@BotFather` | `123456789:ABC...` |
| `TELEGRAM_CHAT_ID` | Your personal or group Chat ID | `123456789` |
| `WATCH_ADDRESS` | Checksum or lowercase EVM wallet address | `0x4634...9758` |
| `ALERT_THRESHOLD_ETH` | Minimum native ETH value to trigger an alert | `1.0` |
| `POLL_INTERVAL_SECONDS` | Seconds between block checks | `12` |
| `EXPLORER_BASE_URL` | Block explorer link prefix | `https://etherscan.io` |

*(For Sepolia testnet, switch `RPC_URL` to `eth-sepolia.g.alchemy.com` and `EXPLORER_BASE_URL` to `https://sepolia.etherscan.io`.)*

### 4. Run the Bot

```bash
python -m src.main
```

Always run with `-m src.main` from the repository root so Python resolves `src.*` package imports properly. Press `Ctrl + C` to stop cleanly.

## RPC Cost Breakdown

With `POLL_INTERVAL_SECONDS=12` on Ethereum Mainnet (~1 block every 12 seconds), each cycle calls `eth_blockNumber` (10 CU) and `eth_getBlockByNumber` (20 CU) — roughly **30 CU per 12 seconds**, or about **6.5M CU/month** running 24/7, staying well within Alchemy's 30M CU/month Free tier.

## Current Limitations & Roadmap

* **Current scope:** Monitors native ETH transfers for a single wallet over HTTP polling. ERC-20 token transfers carrying `0 ETH` native value are not yet decoded.
* **Planned upgrades:**
  * ERC-20 `Transfer(address,address,uint256)` event log decoding (USDC, USDT, WETH)
  * Multi-wallet watchlist configured via YAML/JSON with wallet labels
  * WebSocket `newHeads` subscriptions to cut polling latency and idle RPC calls
  * Dockerfile and systemd service unit for 24/7 deployment

## Security Notes

* Never commit `.env`, API keys, bot tokens, or terminal screenshots showing secrets.
* Rotate any bot token via `@BotFather` (`/revoke`) and rotate RPC keys immediately if exposed.

## License

MIT License — feel free to fork and adapt for your own monitoring stack.

## Author

Built by **Indravarshith Yadav** — [github.com/indravarshithyadav](https://github.com/indravarshithyadav)
