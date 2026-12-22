from dataclasses import dataclass

from web3 import Web3

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


@dataclass(frozen=True)
class TokenInfo:
    symbol: str
    address: str  # EIP-55 checksum address
    decimals: int


_RAW_MAINNET_TOKENS = (
    ("USDC", "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48", 6),
    ("USDT", "0xdac17f958d2ee523a2206206994597c13d831ec7", 6),
    ("DAI", "0x6b175474e89094c44da98b954eedeac495271d0f", 18),
    ("WETH", "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2", 18),
)

MAINNET_TOKENS: dict[str, TokenInfo] = {
    addr.lower(): TokenInfo(
        symbol=symbol,
        address=Web3.to_checksum_address(addr),
        decimals=decimals,
    )
    for symbol, addr, decimals in _RAW_MAINNET_TOKENS
}
