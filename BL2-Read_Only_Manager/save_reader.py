"""Read-only Borderlands 2 PC save metadata, using only Python's standard library.

Format references: https://github.com/pclifford/borderlands2 (savefile.py)
and https://github.com/gibbed/Gibbed.Borderlands2 (SaveFile.cs).
No game data is written by this module.
"""

import hashlib
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

MAX_SIZE = 32 * 1024 * 1024
BLOCK_SIZE = 0x40000


class SaveFormatError(ValueError):
    """Invalid, unsupported, or incomplete save file."""


@dataclass(frozen=True)
class Character:
    name: str
    character_class: str
    level: int


CLASSES = {
    "soldier": ("Commando", "Axton"),
    "siren": ("Siren", "Maya"),
    "assassin": ("Assassin", "Zer0"),
    "mercenary": ("Gunzerker", "Salvador"),
    "mechromancer": ("Mechromancer", "Gaige"),
    "psycho": ("Psycho", "Krieg"),
}


def _lzo_decode(data: bytes, size: int) -> bytes:
    """Decode a raw LZO1X stream with an externally supplied output length."""
    if not 0 < size <= MAX_SIZE:
        raise SaveFormatError("Invalid LZO output length")
    pos = 0
    out = bytearray()

    def take():
        nonlocal pos
        if pos >= len(data):
            raise SaveFormatError("Truncated LZO stream")
        value = data[pos]
        pos += 1
        return value

    def extended(base):
        value = take()
        while value == 0:
            base += 255
            if base > size:
                raise SaveFormatError("Invalid LZO length")
            value = take()
        return base + value

    def literal(count):
        nonlocal pos
        if pos + count > len(data) or len(out) + count > size:
            raise SaveFormatError("LZO literal exceeds bounds")
        out.extend(data[pos : pos + count])
        pos += count

    def match(distance, count):
        if not 0 < distance <= len(out) or len(out) + count > size:
            raise SaveFormatError("Invalid LZO back-reference")
        start = len(out) - distance
        if count <= distance:
            out.extend(out[start : start + count])
        else:
            pattern = out[start:]
            repeats, remainder = divmod(count, distance)
            out.extend(pattern * repeats + pattern[:remainder])

    # State 0: no preceding literals; 1..3: trailing literals;
    # state 4: a full literal run (special three-byte match).
    state = 0
    opcode = take()
    if opcode > 17:
        count = opcode - 17
        literal(count)
        state = min(count, 4)
        opcode = take()

    while True:
        if opcode < 16:
            if state == 0:
                literal((opcode or extended(15)) + 3)
                state = 4
                opcode = take()
                continue
            low = take()
            distance = 1 + (opcode >> 2) + (low << 2)
            match(distance + (2048 if state == 4 else 0), 3 if state == 4 else 2)
            trailing = opcode & 3
        elif opcode >= 64:
            distance = 1 + ((opcode >> 2) & 7) + (take() << 3)
            match(distance, (opcode >> 5) + 1)
            trailing = opcode & 3
        elif opcode >= 32:
            count = (opcode & 31) or extended(31)
            lo, hi = take(), take()
            match(1 + ((lo | (hi << 8)) >> 2), count + 2)
            trailing = lo & 3
        else:
            count = (opcode & 7) or extended(7)
            lo, hi = take(), take()
            distance = ((opcode & 8) << 11) + ((lo | (hi << 8)) >> 2)
            if distance == 0:
                if count != 1 or pos != len(data) or len(out) != size:
                    raise SaveFormatError("Invalid LZO end marker or output length")
                return bytes(out)
            match(16384 + distance, count + 2)
            trailing = lo & 3
        literal(trailing)
        state = trailing
        opcode = take()


class _Bits:
    def __init__(self, data):
        self.data = data
        self.position = 0

    def bit(self):
        index, offset = divmod(self.position, 8)
        if index >= len(self.data):
            raise SaveFormatError("Truncated Huffman stream")
        self.position += 1
        return (self.data[index] >> (7 - offset)) & 1

    def byte(self):
        value = 0
        for _ in range(8):
            value = (value << 1) | self.bit()
        return value


def _huffman_decode(data, size):
    if not 0 < size <= MAX_SIZE:
        raise SaveFormatError("Invalid Huffman output length")
    bits = _Bits(data)
    symbols = set()

    def tree(depth=0):
        if depth > 255:
            raise SaveFormatError("Invalid Huffman tree depth")
        if bits.bit():
            symbol = bits.byte()
            if symbol in symbols:
                raise SaveFormatError("Duplicate Huffman symbol")
            symbols.add(symbol)
            return symbol
        return tree(depth + 1), tree(depth + 1)

    root = tree()
    if isinstance(root, int):
        return bytes([root]) * size
    result = bytearray(size)
    for i in range(size):
        node = root
        while isinstance(node, tuple):
            node = node[bits.bit()]
        result[i] = node
    return bytes(result)


def _outer_decode(data, size):
    """Decode the single-stream or block-framed PC save container."""
    if not 0 < size <= MAX_SIZE:
        raise SaveFormatError("Invalid outer output length")
    if size <= BLOCK_SIZE:
        return _lzo_decode(data, size)
    if len(data) < 4:
        raise SaveFormatError("Missing LZO block table")
    count = int.from_bytes(data[:4], "big")
    expected = (size + BLOCK_SIZE - 1) // BLOCK_SIZE
    # Gibbed can reserve one extra empty entry for exact block multiples.
    if count != expected and not (size % BLOCK_SIZE == 0 and count == expected + 1):
        # Older encoders can also emit one continuous LZO stream.
        return _lzo_decode(data, size)
    pos = 4 + count * 8
    if pos > len(data):
        raise SaveFormatError("Truncated LZO block table")
    out = bytearray()
    for i in range(count):
        packed, capacity = struct.unpack_from(">II", data, 4 + i * 8)
        if i == expected and packed == capacity == 0:
            continue
        length = min(capacity, size - len(out))
        if not 0 < length <= BLOCK_SIZE or packed == 0 or pos + packed > len(data):
            raise SaveFormatError("Invalid LZO block size")
        out.extend(_lzo_decode(data[pos : pos + packed], length))
        pos += packed
    if len(out) != size or pos != len(data):
        raise SaveFormatError("LZO block length mismatch")
    return bytes(out)


def _player_data(raw):
    if len(raw) < 27 or len(raw) > MAX_SIZE:
        raise SaveFormatError("Invalid save file length")
    payload = raw[20:]
    if hashlib.sha1(payload).digest() != raw[:20]:
        raise SaveFormatError("SHA-1 verification failed")
    size = int.from_bytes(payload[:4], "big")
    data = _outer_decode(payload[4:], size)
    if len(data) < 19 or data[4:7] != b"WSG":
        raise SaveFormatError("Missing WSG header")
    if int.from_bytes(data[:4], "big") != len(data) - 4:
        raise SaveFormatError("Invalid WSG length")
    if data[7:11] == b"\x02\x00\x00\x00":
        endian = "<"
    elif data[7:11] == b"\x00\x00\x00\x02":
        endian = ">"
    else:
        raise SaveFormatError("Unsupported WSG version")
    crc, size = struct.unpack_from(endian + "II", data, 11)
    player = _huffman_decode(data[19:], size)
    if zlib.crc32(player) != crc:
        raise SaveFormatError("CRC32 verification failed")
    return player


def _fields(data):
    """Iterate Protobuf fields without requiring a generated schema."""
    pos = 0

    def varint():
        nonlocal pos
        value = 0
        for shift in range(0, 70, 7):
            if pos >= len(data):
                raise SaveFormatError("Truncated Protobuf varint")
            byte = data[pos]
            pos += 1
            if shift == 63 and byte > 1:
                raise SaveFormatError("Protobuf varint overflow")
            value |= (byte & 127) << shift
            if byte < 128:
                return value
        raise SaveFormatError("Invalid Protobuf varint")

    while pos < len(data):
        key = varint()
        number, wire = key >> 3, key & 7
        if not 0 < number < (1 << 29):
            raise SaveFormatError("Invalid Protobuf field number")
        if wire == 0:
            value = varint()
        elif wire in (1, 2, 5):
            length = {1: 8, 5: 4}.get(wire) if wire != 2 else varint()
            if pos + length > len(data):
                raise SaveFormatError("Truncated Protobuf field")
            value = data[pos : pos + length]
            pos += length
        else:
            raise SaveFormatError(f"Unsupported Protobuf wire type {wire}")
        yield number, wire, value


def _text(value):
    return value.decode("utf-8", errors="replace").rstrip("\x00")


def decode_save(raw: bytes) -> Character:
    """Extract character name, class and level from complete save bytes."""
    class_path = None
    level = None
    name = ""
    for number, wire, value in _fields(_player_data(raw)):
        if (number, wire) == (1, 2):
            class_path = _text(value)
        elif (number, wire) == (2, 0):
            level = value
        elif (number, wire) == (19, 2):
            for child, child_wire, child_value in _fields(value):
                if (child, child_wire) == (1, 2):
                    name = _text(child_value)
    if not class_path or level is None:
        raise SaveFormatError("Character class or level missing")
    key = class_path.rsplit(".", 1)[-1].removeprefix("CharClass_").lower()
    label, default_name = CLASSES.get(key, (class_path, "(Unnamed)"))
    return Character(name or default_name, label, level)


def read_save(path: str | Path) -> Character:
    """Read a save without changing its contents or permissions."""
    with Path(path).open("rb") as stream:
        return decode_save(stream.read(MAX_SIZE + 1))
