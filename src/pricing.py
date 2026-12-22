from decimal import Decimal, InvalidOperation
import logging
import time

import requests
from web3 import Web3

logger = logging.getLogger(__name__)

CHAINLINK_ETH_USD_MAINNET = Web3.to_checksum_address(
    "0x5f4eC3Df9cbd43714FE2740f5E3616155c5b8419"
)
WETH_MAINNET_LOWER = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"

AGGREGATOR_V3_ABI = [
    {
        "inputs": [],
        "name": "decimals",
        "outputs": [{"internalType": "uint8", "name": "", "type": "uint8"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [],
        "name": "latestRoundData",
        "outputs": [
            {"internalType": "uint80", "name": "roundId", "type": "uint80"},
            {"internalType": "int256", "name": "answer", "type": "int256"},
            {"internalType": "uint256", "name": "startedAt", "type": "uint256"},
            {"internalType": "uint256", "name": "updatedAt", "type": "uint256"},
            {"internalType": "uint80", "name": "answeredInRound", "type": "uint80"},
        ],
        "stateMutability": "view",
        "type": "function",
    },
]

DEFILLAMA_PRICES_URL = "https://coins.llama.fi/prices/current"


class PriceOracle:
    def __init__(
        self,
        w3: Web3,
        chain_id: int,
        tracked_token_addresses: list[str],
        cache_ttl_seconds: int = 60,
    ) -> None:
        self._w3 = w3
        self._chain_id = chain_id
        self._tracked_tokens = sorted({addr.lower() for addr in tracked_token_addresses})
        self._cache_ttl = cache_ttl_seconds

        self._eth_price_cache: tuple[Decimal, float] | None = None
        self._token_price_cache: dict[str, tuple[Decimal, float]] = {}
        self._chainlink_decimals: int | None = None

        self._chainlink_contract = (
            w3.eth.contract(address=CHAINLINK_ETH_USD_MAINNET, abi=AGGREGATOR_V3_ABI)
            if chain_id == 1
            else None
        )

    def _is_fresh(self, timestamp: float) -> bool:
        return (time.monotonic() - timestamp) < self._cache_ttl

    def _fetch_chainlink_eth_usd(self) -> Decimal | None:
        if self._chainlink_contract is None:
            return None
        try:
            if self._chainlink_decimals is None:
                self._chainlink_decimals = int(
                    self._chainlink_contract.functions.decimals().call()
                )
            _, answer, _, updated_at, _ = (
                self._chainlink_contract.functions.latestRoundData().call()
            )
            if answer <= 0 or updated_at == 0:
                logger.warning("Chainlink returned invalid ETH/USD answer=%s", answer)
                return None
            return Decimal(answer) / (Decimal(10) ** self._chainlink_decimals)
        except Exception as exc:
            logger.warning("Chainlink ETH/USD read failed: %s", exc)
            return None

    def _refresh_defillama_batch(self, extra_address: str | None = None) -> None:
        if self._chain_id != 1:
            return

        targets = set(self._tracked_tokens)
        if extra_address:
            targets.add(extra_address.lower())
        if not targets:
            return

        coin_ids = ",".join(f"ethereum:{addr}" for addr in sorted(targets))
        url = f"{DEFILLAMA_PRICES_URL}/{coin_ids}"
        try:
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            coins = response.json().get("coins", {})
            now = time.monotonic()
            for coin_key, meta in coins.items():
                if ":" not in coin_key:
                    continue
                _, addr = coin_key.split(":", 1)
                raw_price = meta.get("price")
                if raw_price is None:
                    continue
                price = Decimal(str(raw_price))
                if price.is_finite() and price > 0:
                    self._token_price_cache[addr.lower()] = (price, now)
        except (requests.RequestException, ValueError, InvalidOperation, KeyError) as exc:
            logger.warning("DefiLlama price batch fetch failed: %s", exc)

    def get_eth_price_usd(self) -> Decimal | None:
        if self._eth_price_cache and self._is_fresh(self._eth_price_cache[1]):
            return self._eth_price_cache[0]

        price = self._fetch_chainlink_eth_usd()
        if price is None:
            logger.info("Falling back to DefiLlama WETH price for ETH valuation.")
            price = self.get_token_price_usd(WETH_MAINNET_LOWER, allow_eth_fallback=False)

        if price is not None:
            self._eth_price_cache = (price, time.monotonic())
        return price

    def get_token_price_usd(
        self,
        token_address: str,
        allow_eth_fallback: bool = True,
    ) -> Decimal | None:
        addr = token_address.lower()
        cached = self._token_price_cache.get(addr)
        if cached and self._is_fresh(cached[1]):
            return cached[0]

        self._refresh_defillama_batch(extra_address=addr)
        cached = self._token_price_cache.get(addr)
        if cached and self._is_fresh(cached[1]):
            return cached[0]

        if allow_eth_fallback and addr == WETH_MAINNET_LOWER:
            return self.get_eth_price_usd()
        return None
