from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from web3 import Web3

from src.tokens import TokenInfo, TRANSFER_TOPIC


@dataclass(frozen=True)
class DecodedERC20Transfer:
    token: TokenInfo
    from_address: str
    to_address: str
    amount: Decimal
    tx_hash: str
    block_number: int
    log_index: int


def pad_address_topic(address: str) -> str:
    clean = address.lower().removeprefix("0x")
    if len(clean) != 40:
        raise ValueError(f"Expected 20-byte hex address, got: {address}")
    return "0x" + clean.rjust(64, "0")


def _to_bytes(value: Any) -> bytes:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if isinstance(value, str):
        return bytes.fromhex(value.removeprefix("0x"))
    raise TypeError(f"Unsupported hex/bytes type: {type(value).__name__}")


def _to_0x_hex(value: Any) -> str:
    if hasattr(value, "to_0x_hex"):
        return value.to_0x_hex()
    if isinstance(value, (bytes, bytearray)):
        return "0x" + bytes(value).hex()
    s = str(value)
    return s if s.startswith("0x") else "0x" + s


def _unpad_address(topic: Any) -> str:
    raw = _to_bytes(topic)
    if len(raw) != 32:
        raise ValueError(f"Expected 32-byte indexed topic, got {len(raw)} bytes")
    return Web3.to_checksum_address("0x" + raw[-20:].hex())


def decode_erc20_transfer(
    log: dict[str, Any],
    known_tokens: dict[str, TokenInfo],
) -> DecodedERC20Transfer | None:
    if log.get("removed", False):
        return None

    token_addr = str(log.get("address", "")).lower()
    token = known_tokens.get(token_addr)
    if token is None:
        return None

    topics = log.get("topics") or []
    # ERC-20 Transfer has 3 topics (sig, from, to) and 32-byte data.
    # ERC-721 Transfer shares the same topic[0] but puts tokenId in topics[3].
    if len(topics) != 3:
        return None
    if _to_0x_hex(topics[0]).lower() != TRANSFER_TOPIC:
        return None

    data_bytes = _to_bytes(log.get("data", b""))
    if len(data_bytes) != 32:
        return None

    raw_amount = int.from_bytes(data_bytes, byteorder="big")
    amount = Decimal(raw_amount) / (Decimal(10) ** token.decimals)

    return DecodedERC20Transfer(
        token=token,
        from_address=_unpad_address(topics[1]),
        to_address=_unpad_address(topics[2]),
        amount=amount,
        tx_hash=_to_0x_hex(log["transactionHash"]),
        block_number=int(log["blockNumber"]),
        log_index=int(log["logIndex"]),
    )
