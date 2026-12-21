"""Pure-Python ISO/IEC 18004 QR code encoder and UTF-8 terminal renderer.

Supports Model 2 byte-mode encoding for versions 1-9 at error correction levels L and M,
with zero external dependencies (design D30, D51). Sufficient for pairing URIs of the form
``kinevium-pair://v1?fp=<64hex>&tok=<token>`` (~123 bytes fits in Version 6-L or Version 8-M).

Never logs encoded payloads because pairing URIs contain one-time secrets.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

# GF(256) primitive polynomial: x^8 + x^4 + x^3 + x^2 + 1 (0x11D).
_GF_PRIM = 0x11D


def _build_gf_tables() -> tuple[tuple[int, ...], tuple[int, ...]]:
    exp = [0] * 512
    log = [0] * 256
    value = 1
    for idx in range(255):
        exp[idx] = value
        log[value] = idx
        value <<= 1
        if value & 0x100:
            value ^= _GF_PRIM
    for idx in range(255, 512):
        exp[idx] = exp[idx - 255]
    return tuple(exp), tuple(log)


_GF_EXP, _GF_LOG = _build_gf_tables()


def _gf_mul(lhs: int, rhs: int) -> int:
    if lhs == 0 or rhs == 0:
        return 0
    return _GF_EXP[_GF_LOG[lhs] + _GF_LOG[rhs]]


def _rs_generator_poly(degree: int) -> list[int]:
    poly = [1]
    for root_exp in range(degree):
        next_poly = [0] * (len(poly) + 1)
        factor = _GF_EXP[root_exp]
        for idx, coeff in enumerate(poly):
            next_poly[idx] ^= coeff
            next_poly[idx + 1] ^= _gf_mul(coeff, factor)
        poly = next_poly
    return poly


def rs_encode(data: bytes | Sequence[int], ec_len: int) -> list[int]:
    """Compute ``ec_len`` Reed-Solomon error correction bytes over GF(256)."""
    if ec_len < 1:
        raise ValueError("ec_len must be >= 1")
    generator = _rs_generator_poly(ec_len)
    remainder = [0] * ec_len
    for byte in data:
        lead = byte ^ remainder[0]
        remainder = remainder[1:] + [0]
        if lead != 0:
            for idx in range(ec_len):
                remainder[idx] ^= _gf_mul(generator[idx + 1], lead)
    return remainder


def rs_check_syndrome(codeword: Sequence[int], ec_len: int) -> bool:
    """Return True when all Reed-Solomon syndromes of ``codeword`` are zero."""
    if ec_len < 1:
        raise ValueError("ec_len must be >= 1")
    for root_exp in range(ec_len):
        alpha = _GF_EXP[root_exp]
        acc = 0
        for byte in codeword:
            acc = _gf_mul(acc, alpha) ^ byte
        if acc != 0:
            return False
    return True


@dataclass(frozen=True)
class _VersionSpec:
    ec_per_block: int
    g1_blocks: int
    g1_data: int
    g2_blocks: int
    g2_data: int

    @property
    def total_data_codewords(self) -> int:
        return self.g1_blocks * self.g1_data + self.g2_blocks * self.g2_data

    @property
    def max_byte_capacity(self) -> int:
        # Byte mode (4-bit indicator + 8-bit count for versions 1-9).
        return (self.total_data_codewords * 8 - 12) // 8


# ISO/IEC 18004 Table 9 — Versions 1-9, ECC levels L and M.
_VERSION_SPECS: dict[tuple[int, str], _VersionSpec] = {
    (1, "L"): _VersionSpec(7, 1, 19, 0, 0),
    (1, "M"): _VersionSpec(10, 1, 16, 0, 0),
    (2, "L"): _VersionSpec(10, 1, 34, 0, 0),
    (2, "M"): _VersionSpec(16, 1, 28, 0, 0),
    (3, "L"): _VersionSpec(15, 1, 55, 0, 0),
    (3, "M"): _VersionSpec(26, 1, 44, 0, 0),
    (4, "L"): _VersionSpec(20, 1, 80, 0, 0),
    (4, "M"): _VersionSpec(18, 2, 32, 0, 0),
    (5, "L"): _VersionSpec(26, 1, 108, 0, 0),
    (5, "M"): _VersionSpec(24, 2, 43, 0, 0),
    (6, "L"): _VersionSpec(18, 2, 68, 0, 0),
    (6, "M"): _VersionSpec(16, 4, 27, 0, 0),
    (7, "L"): _VersionSpec(20, 2, 78, 0, 0),
    (7, "M"): _VersionSpec(18, 4, 31, 0, 0),
    (8, "L"): _VersionSpec(24, 2, 97, 0, 0),
    (8, "M"): _VersionSpec(22, 2, 38, 2, 39),
    (9, "L"): _VersionSpec(30, 2, 116, 0, 0),
    (9, "M"): _VersionSpec(22, 3, 36, 2, 37),
}

# ISO/IEC 18004 Table E.1 — Alignment pattern center coordinates for versions 1-9.
_ALIGNMENT_COORDS: dict[int, tuple[int, ...]] = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
}

_FORMAT_EC_BITS: dict[str, int] = {
    "L": 0b01,
    "M": 0b00,
}

_FORMAT_BCH_POLY = 0x537
_FORMAT_MASK = 0x5412
_VERSION_BCH_POLY = 0x1F25
_MIN_VERSION = 1
_MAX_VERSION = 9


@dataclass(frozen=True)
class QrCode:
    """Encoded QR code symbol (``matrix[row][col]`` is True for dark modules)."""

    version: int
    ec_level: str
    mask: int
    size: int
    matrix: tuple[tuple[bool, ...], ...]


def _select_version(byte_len: int, ec_level: str) -> tuple[int, _VersionSpec]:
    for version in range(_MIN_VERSION, _MAX_VERSION + 1):
        spec = _VERSION_SPECS[(version, ec_level)]
        if byte_len <= spec.max_byte_capacity:
            return version, spec
    max_cap = _VERSION_SPECS[(_MAX_VERSION, ec_level)].max_byte_capacity
    raise ValueError(
        f"Payload of {byte_len} bytes exceeds version {_MAX_VERSION}-{ec_level} "
        f"capacity ({max_cap} bytes)"
    )


def _encode_data_codewords(payload: bytes, spec: _VersionSpec) -> list[int]:
    bits: list[int] = []

    def _append_bits(value: int, count: int) -> None:
        for shift in range(count - 1, -1, -1):
            bits.append((value >> shift) & 1)

    # Byte mode indicator (0100) + 8-bit length count (versions 1-9).
    _append_bits(0b0100, 4)
    _append_bits(len(payload), 8)
    for byte in payload:
        _append_bits(byte, 8)

    total_data_bits = spec.total_data_codewords * 8
    terminator_len = min(4, total_data_bits - len(bits))
    bits.extend([0] * terminator_len)

    while len(bits) % 8 != 0:
        bits.append(0)

    codewords: list[int] = []
    for idx in range(0, len(bits), 8):
        byte_val = 0
        for bit in bits[idx : idx + 8]:
            byte_val = (byte_val << 1) | bit
        codewords.append(byte_val)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(codewords) < spec.total_data_codewords:
        codewords.append(pad_bytes[pad_idx % 2])
        pad_idx += 1
    return codewords


def _build_interleaved_codewords(data_codewords: list[int], spec: _VersionSpec) -> list[int]:
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    offset = 0

    for _ in range(spec.g1_blocks):
        block = data_codewords[offset : offset + spec.g1_data]
        offset += spec.g1_data
        data_blocks.append(block)
        ec_blocks.append(rs_encode(block, spec.ec_per_block))

    for _ in range(spec.g2_blocks):
        block = data_codewords[offset : offset + spec.g2_data]
        offset += spec.g2_data
        data_blocks.append(block)
        ec_blocks.append(rs_encode(block, spec.ec_per_block))

    result: list[int] = []
    max_data_len = max(len(block) for block in data_blocks)
    for idx in range(max_data_len):
        for block in data_blocks:
            if idx < len(block):
                result.append(block[idx])
    for idx in range(spec.ec_per_block):
        for ec_block in ec_blocks:
            result.append(ec_block[idx])
    return result


def compute_format_bits(ec_level: str, mask: int) -> int:
    """Compute the 15-bit BCH-encoded, masked QR format information integer."""
    if ec_level not in _FORMAT_EC_BITS:
        raise ValueError(f"Unsupported ECC level {ec_level!r}; expected 'L' or 'M'")
    if not 0 <= mask <= 7:
        raise ValueError(f"Invalid mask pattern {mask}; expected 0-7")
    data = (_FORMAT_EC_BITS[ec_level] << 3) | mask
    rem = data << 10
    for shift in range(14, 9, -1):
        if rem & (1 << shift):
            rem ^= _FORMAT_BCH_POLY << (shift - 10)
    return ((data << 10) | rem) ^ _FORMAT_MASK


def compute_version_bits(version: int) -> int:
    """Compute the 18-bit BCH-encoded QR version information integer (versions >= 7)."""
    if not 7 <= version <= _MAX_VERSION:
        raise ValueError(f"Version info applies to versions 7-{_MAX_VERSION}, got {version}")
    rem = version << 12
    for shift in range(17, 11, -1):
        if rem & (1 << shift):
            rem ^= _VERSION_BCH_POLY << (shift - 12)
    return (version << 12) | rem


def _set_module(
    grid: list[list[bool]],
    reserved: list[list[bool]],
    row: int,
    col: int,
    dark: bool,
) -> None:
    grid[row][col] = dark
    reserved[row][col] = True


def _place_finder(
    grid: list[list[bool]],
    reserved: list[list[bool]],
    top: int,
    left: int,
    size: int,
) -> None:
    for dr in range(-1, 8):
        for dc in range(-1, 8):
            row = top + dr
            col = left + dc
            if not (0 <= row < size and 0 <= col < size):
                continue
            in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
            on_border = dr in (0, 6) or dc in (0, 6)
            in_center = 2 <= dr <= 4 and 2 <= dc <= 4
            dark = in_outer and (on_border or in_center)
            _set_module(grid, reserved, row, col, dark)


def _place_alignment(
    grid: list[list[bool]],
    reserved: list[list[bool]],
    center_row: int,
    center_col: int,
) -> None:
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            dark = max(abs(dr), abs(dc)) != 1
            _set_module(grid, reserved, center_row + dr, center_col + dc, dark)


def _build_base_matrix(version: int) -> tuple[list[list[bool]], list[list[bool]]]:
    size = 17 + 4 * version
    grid = [[False] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    # Three finder patterns with 1-module separators.
    _place_finder(grid, reserved, 0, 0, size)
    _place_finder(grid, reserved, 0, size - 7, size)
    _place_finder(grid, reserved, size - 7, 0, size)

    # Alignment patterns (skipping the three corners occupied by finders).
    coords = _ALIGNMENT_COORDS[version]
    last = size - 7
    for row_center in coords:
        for col_center in coords:
            if (row_center, col_center) in ((6, 6), (6, last), (last, 6)):
                continue
            _place_alignment(grid, reserved, row_center, col_center)

    # Timing patterns along row 6 and column 6.
    for idx in range(8, size - 8):
        if not reserved[6][idx]:
            _set_module(grid, reserved, 6, idx, idx % 2 == 0)
        if not reserved[idx][6]:
            _set_module(grid, reserved, idx, 6, idx % 2 == 0)

    # Reserve format information areas around the finders.
    for col in range(9):
        if col != 6:
            reserved[8][col] = True
    for row in range(8):
        if row != 6:
            reserved[row][8] = True
    for col in range(size - 8, size):
        reserved[8][col] = True
    for row in range(size - 7, size):
        reserved[row][8] = True

    # Mandatory dark module.
    _set_module(grid, reserved, size - 8, 8, True)

    # Version information blocks for versions >= 7.
    if version >= 7:
        version_bits = compute_version_bits(version)
        for bit_idx in range(18):
            dark = bool((version_bits >> bit_idx) & 1)
            row = size - 11 + (bit_idx % 3)
            col = bit_idx // 3
            _set_module(grid, reserved, row, col, dark)
            _set_module(grid, reserved, col, row, dark)

    return grid, reserved


def _place_format_info(grid: list[list[bool]], size: int, ec_level: str, mask: int) -> None:
    bits = compute_format_bits(ec_level, mask)

    # Copy 1: around top-left finder (bit 0 at (0, 8), bit 14 at (8, 0)).
    tl_coords = (
        (0, 8),
        (1, 8),
        (2, 8),
        (3, 8),
        (4, 8),
        (5, 8),
        (7, 8),
        (8, 8),
        (8, 7),
        (8, 5),
        (8, 4),
        (8, 3),
        (8, 2),
        (8, 1),
        (8, 0),
    )
    for bit_idx, (row, col) in enumerate(tl_coords):
        grid[row][col] = bool((bits >> bit_idx) & 1)

    # Copy 2: bottom-left column (bits 14..8) and top-right row (bits 7..0).
    for offset in range(7):
        grid[size - 1 - offset][8] = bool((bits >> (14 - offset)) & 1)
    for offset in range(8):
        grid[8][size - 8 + offset] = bool((bits >> (7 - offset)) & 1)


def _place_data_bits(
    grid: list[list[bool]],
    reserved: list[list[bool]],
    codewords: list[int],
) -> None:
    size = len(grid)
    data_bits: list[bool] = []
    for byte in codewords:
        for shift in range(7, -1, -1):
            data_bits.append(bool((byte >> shift) & 1))

    bit_idx = 0
    col = size - 1
    going_up = True
    while col > 0:
        if col == 6:
            col -= 1
        row_iter = range(size - 1, -1, -1) if going_up else range(size)
        for row in row_iter:
            for dc in (0, -1):
                cur_col = col + dc
                if not reserved[row][cur_col]:
                    grid[row][cur_col] = data_bits[bit_idx] if bit_idx < len(data_bits) else False
                    bit_idx += 1
        col -= 2
        going_up = not going_up


def _mask_condition(mask: int, row: int, col: int) -> bool:
    if mask == 0:
        return (row + col) % 2 == 0
    if mask == 1:
        return row % 2 == 0
    if mask == 2:
        return col % 3 == 0
    if mask == 3:
        return (row + col) % 3 == 0
    if mask == 4:
        return (row // 2 + col // 3) % 2 == 0
    if mask == 5:
        return (row * col) % 2 + (row * col) % 3 == 0
    if mask == 6:
        return ((row * col) % 2 + (row * col) % 3) % 2 == 0
    if mask == 7:
        return ((row + col) % 2 + (row * col) % 3) % 2 == 0
    raise ValueError(f"Invalid mask pattern {mask}")


def _apply_mask(
    base_grid: list[list[bool]],
    reserved: list[list[bool]],
    mask: int,
) -> list[list[bool]]:
    size = len(base_grid)
    masked = [row[:] for row in base_grid]
    for row in range(size):
        for col in range(size):
            if not reserved[row][col] and _mask_condition(mask, row, col):
                masked[row][col] = not masked[row][col]
    return masked


def _line_penalty(line: Sequence[bool]) -> int:
    penalty = 0
    run_len = 1
    for idx in range(1, len(line)):
        if line[idx] == line[idx - 1]:
            run_len += 1
        else:
            if run_len >= 5:
                penalty += 3 + (run_len - 5)
            run_len = 1
    if run_len >= 5:
        penalty += 3 + (run_len - 5)

    pattern_a = (True, False, True, True, True, False, True, False, False, False, False)
    pattern_b = (False, False, False, False, True, False, True, True, True, False, True)
    line_tuple = tuple(line)
    for start in range(len(line_tuple) - 10):
        window = line_tuple[start : start + 11]
        if window in (pattern_a, pattern_b):
            penalty += 40
    return penalty


def _score_matrix(grid: list[list[bool]]) -> int:
    size = len(grid)
    penalty = 0

    for row in grid:
        penalty += _line_penalty(row)
    for col in range(size):
        penalty += _line_penalty([grid[row][col] for row in range(size)])

    for row_idx in range(size - 1):
        for col in range(size - 1):
            val = grid[row_idx][col]
            if (
                grid[row_idx][col + 1] == val
                and grid[row_idx + 1][col] == val
                and grid[row_idx + 1][col + 1] == val
            ):
                penalty += 3

    dark_count = sum(1 for row in grid for cell in row if cell)
    percent = (dark_count * 100) / (size * size)
    penalty += int(abs(percent - 50) // 5) * 10
    return penalty


def encode_qr(data: str | bytes, *, ec_level: str = "L") -> QrCode:
    """Encode UTF-8 text or raw bytes into an ISO/IEC 18004 Model 2 QR symbol."""
    level = ec_level.upper()
    if level not in _FORMAT_EC_BITS:
        raise ValueError(f"Unsupported ECC level {ec_level!r}; expected 'L' or 'M'")
    payload = data.encode("utf-8") if isinstance(data, str) else bytes(data)

    version, spec = _select_version(len(payload), level)
    data_codewords = _encode_data_codewords(payload, spec)
    codewords = _build_interleaved_codewords(data_codewords, spec)

    base_grid, reserved = _build_base_matrix(version)
    size = len(base_grid)
    _place_data_bits(base_grid, reserved, codewords)

    best_mask = 0
    best_score: int | None = None
    best_grid: list[list[bool]] = base_grid
    for mask in range(8):
        candidate = _apply_mask(base_grid, reserved, mask)
        _place_format_info(candidate, size, level, mask)
        score = _score_matrix(candidate)
        if best_score is None or score < best_score:
            best_score = score
            best_mask = mask
            best_grid = candidate

    return QrCode(
        version=version,
        ec_level=level,
        mask=best_mask,
        size=size,
        matrix=tuple(tuple(row) for row in best_grid),
    )


def render_qr_terminal(
    data: str | bytes,
    *,
    ec_level: str = "L",
    quiet_zone: int = 4,
    invert: bool = False,
) -> str:
    """Render a QR code using compact UTF-8 half-block characters and a quiet zone.

    With ``invert=False`` (default for dark terminals), light modules are drawn with
    foreground block glyphs and dark modules remain blank background cells so camera
    scanners see standard dark-on-light contrast. Set ``invert=True`` for light terminals.
    """
    if quiet_zone < 0:
        raise ValueError("quiet_zone must be >= 0")

    qr = encode_qr(data, ec_level=ec_level)
    padded_size = qr.size + 2 * quiet_zone
    padded: list[list[bool]] = [[False] * padded_size for _ in range(padded_size)]
    for row in range(qr.size):
        for col in range(qr.size):
            padded[row + quiet_zone][col + quiet_zone] = qr.matrix[row][col]

    # Map (top_is_ink, bottom_is_ink) -> half-block glyph.
    # On dark terminals (invert=False), light modules (False) are drawn with white ink.
    glyphs = {
        (False, False): " ",
        (True, True): "\u2588",
        (True, False): "\u2580",
        (False, True): "\u2584",
    }

    lines: list[str] = []
    for row in range(0, padded_size, 2):
        chars: list[str] = []
        for col in range(padded_size):
            top_dark = padded[row][col]
            bottom_dark = padded[row + 1][col] if row + 1 < padded_size else False
            top_ink = top_dark if invert else not top_dark
            bottom_ink = bottom_dark if invert else not bottom_dark
            chars.append(glyphs[(top_ink, bottom_ink)])
        lines.append("".join(chars))
    return "\n".join(lines)
