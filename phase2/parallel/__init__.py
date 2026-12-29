"""Separate Phase 2 campaigns for parallel downloads and user-level fairness."""

MIB = 1 << 20
PARTS = 8
PART_SIZE = 4 * MIB
NEIGHBOR_SIZE = 2 * MIB
BLOCK = 16 * 1024


def part(index: int) -> bytes:
    """One numbered 4 MiB part. Every 16 KiB block identifies its exact offset."""
    if index not in range(PARTS):
        raise ValueError(f"Unknown part {index}")
    start = index * PART_SIZE
    return b"".join((start + n).to_bytes(4, "big") * (BLOCK // 4)
                    for n in range(0, PART_SIZE, BLOCK))
