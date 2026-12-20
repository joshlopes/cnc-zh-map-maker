"""The SAGE "data chunk" container that every .map file uses.

This is a port of DataChunkInput / DataChunkOutput from the game source
(GameEngine/Source/Common/System/DataChunk.cpp).

File layout:

    "CkMp"                      4 byte tag
    count                       i32, number of names in the table of contents
    count * { len u8, name, id u32 }
    chunks...

Chunk layout:

    id        u32   index into the table of contents (the chunk label)
    version   u16
    size      i32   number of payload bytes that follow
    payload         raw values and/or nested chunks

All values are little-endian. Strings are length-prefixed with a u16:
AsciiString is one byte per character, UnicodeString is UTF-16LE.

A Dict is a u16 pair count followed by pairs. Each pair starts with an i32
that packs the key and the type: ``(name_id << 8) | type``.
"""

from __future__ import annotations

import enum
import struct
from typing import Iterator

MAGIC = b"CkMp"
CHUNK_HEADER_BYTES = 10

_I32 = struct.Struct("<i")
_U32 = struct.Struct("<I")
_F32 = struct.Struct("<f")
_U16 = struct.Struct("<H")
_HEADER = struct.Struct("<IHi")


class MapFormatError(ValueError):
    """The data does not follow the .map file format."""


class RawFloat(float):
    """A float that remembers its 32 bit pattern.

    Only used for NaN values, so that a file is written back byte for byte.
    """

    bits: int

    def __new__(cls, bits: int) -> "RawFloat":
        self = super().__new__(cls, _F32.unpack(_U32.pack(bits))[0])
        self.bits = bits
        return self


class DictType(enum.IntEnum):
    """Value types of a Dict pair (Dict::DataType in the game source)."""

    BOOL = 0
    INT = 1
    REAL = 2
    ASCII = 3
    UNICODE = 4


class PropertyDict:
    """Ordered, typed key/value pairs. This is the engine ``Dict``.

    The engine keeps the pairs sorted by an internal key number, so the order
    in a file has no meaning. This class keeps the order as read, which makes
    it possible to write a file back byte for byte.
    """

    __slots__ = ("_items",)

    def __init__(self, items: list[tuple[str, DictType, object]] | None = None):
        self._items: list[tuple[str, DictType, object]] = []
        for key, kind, value in items or []:
            self.set(key, DictType(kind), value)

    # -- typed setters ---------------------------------------------------
    def set(self, key: str, kind: DictType, value: object) -> "PropertyDict":
        entry = (key, DictType(kind), _coerce(kind, value))
        for i, item in enumerate(self._items):
            if item[0] == key:
                self._items[i] = entry
                return self
        self._items.append(entry)
        return self

    def set_bool(self, key: str, value: bool) -> "PropertyDict":
        return self.set(key, DictType.BOOL, value)

    def set_int(self, key: str, value: int) -> "PropertyDict":
        return self.set(key, DictType.INT, value)

    def set_real(self, key: str, value: float) -> "PropertyDict":
        return self.set(key, DictType.REAL, value)

    def set_ascii(self, key: str, value: str) -> "PropertyDict":
        return self.set(key, DictType.ASCII, value)

    def set_unicode(self, key: str, value: str) -> "PropertyDict":
        return self.set(key, DictType.UNICODE, value)

    # -- access ----------------------------------------------------------
    def get(self, key: str, default: object = None) -> object:
        for item in self._items:
            if item[0] == key:
                return item[2]
        return default

    def get_type(self, key: str) -> DictType | None:
        for item in self._items:
            if item[0] == key:
                return item[1]
        return None

    def remove(self, key: str) -> None:
        self._items = [item for item in self._items if item[0] != key]

    def items(self) -> list[tuple[str, DictType, object]]:
        return list(self._items)

    def keys(self) -> list[str]:
        return [item[0] for item in self._items]

    def to_plain(self) -> dict[str, object]:
        """Plain ``{key: value}`` dict, for printing and JSON."""
        return {key: value for key, _, value in self._items}

    def copy(self) -> "PropertyDict":
        clone = PropertyDict()
        clone._items = list(self._items)
        return clone

    def __contains__(self, key: object) -> bool:
        return any(item[0] == key for item in self._items)

    def __getitem__(self, key: str) -> object:
        for item in self._items:
            if item[0] == key:
                return item[2]
        raise KeyError(key)

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self) -> Iterator[str]:
        return iter(self.keys())

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, PropertyDict):
            return NotImplemented
        return self._items == other._items

    def __repr__(self) -> str:
        inner = ", ".join(f"{k}={v!r}" for k, _, v in self._items)
        return f"PropertyDict({inner})"


def _coerce(kind: DictType, value: object) -> object:
    if kind == DictType.BOOL:
        return bool(value)
    if kind == DictType.INT:
        return int(value)  # type: ignore[arg-type]
    if kind == DictType.REAL:
        return float(value)  # type: ignore[arg-type]
    if not isinstance(value, str):
        raise TypeError(f"string property needs a str, got {type(value).__name__}")
    return value


class ChunkInfo:
    """Header of an open chunk."""

    __slots__ = ("name", "version", "size", "start", "end")

    def __init__(self, name: str, version: int, size: int, start: int):
        self.name = name
        self.version = version
        self.size = size
        self.start = start
        self.end = start + size

    def __repr__(self) -> str:
        return f"ChunkInfo({self.name!r}, v{self.version}, {self.size} bytes @{self.start})"


class ChunkReader:
    """Reads the table of contents and then chunks, with bounds checks.

    The game reads past the end of a chunk without a check in release builds.
    This reader raises MapFormatError, so that a bad file is found here and
    not in the game.
    """

    def __init__(self, data: bytes):
        self._data = bytes(data)
        self._pos = 0
        self._stack: list[ChunkInfo] = []
        self.names: dict[int, str] = {}
        self.toc_ids: list[int] = []
        self._read_table_of_contents()

    # -- table of contents -------------------------------------------------
    def _read_table_of_contents(self) -> None:
        if self._data[:4] != MAGIC:
            raise MapFormatError(
                f"file does not start with {MAGIC!r} (found {self._data[:4]!r})"
            )
        self._pos = 4
        count = self._raw(_I32)
        if count < 0:
            raise MapFormatError(f"table of contents count is negative ({count})")
        for _ in range(count):
            if self._pos >= len(self._data):
                raise MapFormatError("table of contents is truncated")
            length = self._data[self._pos]
            self._pos += 1
            name = self._take(length).decode("latin-1")
            ident = self._raw(_U32)
            if ident in self.names:
                raise MapFormatError(f"table of contents repeats id {ident}")
            self.names[ident] = name
            self.toc_ids.append(ident)

    def name_of(self, ident: int) -> str:
        try:
            return self.names[ident]
        except KeyError:
            raise MapFormatError(
                f"id {ident} is not in the table of contents (offset {self._pos})"
            ) from None

    # -- low level ---------------------------------------------------------
    def _take(self, count: int) -> bytes:
        end = self._pos + count
        if count < 0 or end > len(self._data):
            raise MapFormatError(
                f"read of {count} bytes at offset {self._pos} passes the end of the file"
            )
        chunk = self._data[self._pos:end]
        self._pos = end
        return chunk

    def _raw(self, fmt: struct.Struct):
        end = self._pos + fmt.size
        if end > len(self._data):
            raise MapFormatError(
                f"read at offset {self._pos} passes the end of the file"
            )
        (value,) = fmt.unpack_from(self._data, self._pos)
        self._pos = end
        return value

    def _check(self, count: int) -> None:
        if self._stack and self._pos + count > self._stack[-1].end:
            top = self._stack[-1]
            raise MapFormatError(
                f"read of {count} bytes at offset {self._pos} passes the end of "
                f"chunk {top.name!r} (ends at {top.end})"
            )

    # -- chunks ------------------------------------------------------------
    @property
    def position(self) -> int:
        return self._pos

    @property
    def depth(self) -> int:
        return len(self._stack)

    def at_end_of_file(self) -> bool:
        return self._pos >= len(self._data)

    def at_end_of_chunk(self) -> bool:
        if not self._stack:
            return True
        return self._pos >= self._stack[-1].end

    def chunk_left(self) -> int:
        """Number of unread bytes in the open chunk (or in the file)."""
        end = self._stack[-1].end if self._stack else len(self._data)
        return end - self._pos

    def has_child_chunk(self) -> bool:
        """True if a nested chunk header fits in what is left of this scope."""
        return self.chunk_left() >= CHUNK_HEADER_BYTES

    def open_chunk(self) -> ChunkInfo:
        self._check(CHUNK_HEADER_BYTES)
        if self._pos + CHUNK_HEADER_BYTES > len(self._data):
            raise MapFormatError(f"chunk header at offset {self._pos} is truncated")
        ident, version, size = _HEADER.unpack_from(self._data, self._pos)
        self._pos += CHUNK_HEADER_BYTES
        name = self.name_of(ident)
        if size < 0:
            raise MapFormatError(f"chunk {name!r} has negative size {size}")
        info = ChunkInfo(name, version, size, self._pos)
        limit = self._stack[-1].end if self._stack else len(self._data)
        if info.end > limit:
            raise MapFormatError(
                f"chunk {name!r} at offset {info.start} has size {size}, which "
                f"passes the end of its parent ({limit})"
            )
        self._stack.append(info)
        return info

    def close_chunk(self, strict: bool = True) -> None:
        info = self._stack.pop()
        if strict and self._pos != info.end:
            raise MapFormatError(
                f"chunk {info.name!r} has {info.end - self._pos} unread bytes"
            )
        self._pos = info.end

    def skip_chunk(self) -> bytes:
        """Close the open chunk and return the bytes that were not read."""
        info = self._stack.pop()
        rest = self._data[self._pos:info.end]
        self._pos = info.end
        return rest

    # -- values ------------------------------------------------------------
    def read_int(self) -> int:
        self._check(4)
        return self._raw(_I32)

    def read_real(self) -> float:
        self._check(4)
        value = self._raw(_F32)
        if value != value:  # NaN: keep the exact bit pattern
            return RawFloat(_U32.unpack_from(self._data, self._pos - 4)[0])
        return value

    def read_byte(self) -> int:
        self._check(1)
        return self._take(1)[0]

    def read_bytes(self, count: int) -> bytes:
        self._check(count)
        return self._take(count)

    def read_ascii_string(self) -> str:
        self._check(2)
        length = self._raw(_U16)
        self._check(length)
        return self._take(length).decode("latin-1")

    def read_unicode_string(self) -> str:
        self._check(2)
        length = self._raw(_U16)
        self._check(length * 2)
        return self._take(length * 2).decode("utf-16-le", errors="surrogatepass")

    def read_name_key(self) -> str:
        key_and_type = self.read_int()
        kind = key_and_type & 0xFF
        if kind != DictType.ASCII:
            raise MapFormatError(f"name key has type {kind}, expected {int(DictType.ASCII)}")
        return self.name_of(key_and_type >> 8)

    def read_dict(self) -> PropertyDict:
        self._check(2)
        count = self._raw(_U16)
        props = PropertyDict()
        seen: set = set()
        for _ in range(count):
            key_and_type = self.read_int()
            kind = key_and_type & 0xFF
            key = self.name_of((key_and_type >> 8) & 0xFFFFFF)
            if kind == DictType.BOOL:
                value: object = self.read_byte() != 0
            elif kind == DictType.INT:
                value = self.read_int()
            elif kind == DictType.REAL:
                value = self.read_real()
            elif kind == DictType.ASCII:
                value = self.read_ascii_string()
            elif kind == DictType.UNICODE:
                value = self.read_unicode_string()
            else:
                raise MapFormatError(f"dict pair {key!r} has unknown type {kind}")
            if key in seen:
                raise MapFormatError(f"dict repeats key {key!r}")
            seen.add(key)
            props._items.append((key, DictType(kind), value))
        return props


class ChunkWriter:
    """Writes chunks and builds the table of contents, as DataChunkOutput does.

    Names get ids in the order of first use. The table of contents lists the
    newest name first, which is the order the game writes.
    """

    def __init__(self) -> None:
        self._body = bytearray()
        self._ids: dict[str, int] = {}
        self._stack: list[int] = []

    def allocate_id(self, name: str) -> int:
        ident = self._ids.get(name)
        if ident is None:
            encoded = name.encode("latin-1")
            if len(encoded) > 255:
                raise MapFormatError(f"name is longer than 255 bytes: {name[:40]!r}...")
            ident = len(self._ids) + 1
            self._ids[name] = ident
        return ident

    # -- chunks ------------------------------------------------------------
    def open_chunk(self, name: str, version: int) -> None:
        ident = self.allocate_id(name)
        self._body += _HEADER.pack(ident, version, 0xFFFF)
        self._stack.append(len(self._body))

    def close_chunk(self) -> None:
        start = self._stack.pop()
        _I32.pack_into(self._body, start - 4, len(self._body) - start)

    # -- values ------------------------------------------------------------
    def write_int(self, value: int) -> None:
        if not -0x80000000 <= value <= 0xFFFFFFFF:
            raise MapFormatError(f"integer {value} does not fit in 32 bits")
        if value > 0x7FFFFFFF:
            self._body += _U32.pack(value)
        else:
            self._body += _I32.pack(value)

    def write_real(self, value: float) -> None:
        if isinstance(value, RawFloat):
            self._body += _U32.pack(value.bits)
            return
        try:
            self._body += _F32.pack(value)
        except OverflowError as exc:
            raise MapFormatError(f"{value!r} does not fit in a 32 bit float") from exc

    def write_byte(self, value: int) -> None:
        self._body.append(int(value) & 0xFF)

    def write_bytes(self, data: bytes) -> None:
        self._body += data

    def write_ascii_string(self, text: str) -> None:
        try:
            encoded = text.encode("latin-1")
        except UnicodeEncodeError as exc:
            raise MapFormatError(
                f"AsciiString may only hold single-byte characters: {text!r}"
            ) from exc
        if len(encoded) > 0xFFFF:
            raise MapFormatError("AsciiString is longer than 65535 bytes")
        self._body += _U16.pack(len(encoded))
        self._body += encoded

    def write_unicode_string(self, text: str) -> None:
        encoded = text.encode("utf-16-le", errors="surrogatepass")
        units = len(encoded) // 2
        if units > 0xFFFF:
            raise MapFormatError("UnicodeString is longer than 65535 characters")
        self._body += _U16.pack(units)
        self._body += encoded

    def write_name_key(self, name: str) -> None:
        self.write_int((self.allocate_id(name) << 8) | DictType.ASCII)

    def write_dict(self, props: PropertyDict) -> None:
        items = props.items()
        if len(items) > 0xFFFF:
            raise MapFormatError("dict has more than 65535 pairs")
        self._body += _U16.pack(len(items))
        for key, kind, value in items:
            self.write_int((self.allocate_id(key) << 8) | int(kind))
            if kind == DictType.BOOL:
                self.write_byte(1 if value else 0)
            elif kind == DictType.INT:
                self.write_int(value)  # type: ignore[arg-type]
            elif kind == DictType.REAL:
                self.write_real(value)  # type: ignore[arg-type]
            elif kind == DictType.ASCII:
                self.write_ascii_string(value)  # type: ignore[arg-type]
            else:
                self.write_unicode_string(value)  # type: ignore[arg-type]

    # -- output ------------------------------------------------------------
    def get_bytes(self) -> bytes:
        if self._stack:
            raise MapFormatError("a chunk is still open")
        out = bytearray(MAGIC)
        out += _I32.pack(len(self._ids))
        # Newest name first: the game prepends each new name to a linked list.
        for name, ident in sorted(self._ids.items(), key=lambda kv: -kv[1]):
            encoded = name.encode("latin-1")
            out.append(len(encoded))
            out += encoded
            out += _U32.pack(ident)
        out += self._body
        return bytes(out)
