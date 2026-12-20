"""EA RefPack codec and the SAGE compression container.

A compressed .map file is an 8 byte container header followed by a compressed
stream (CompressionManager.cpp in the game source):

    tag     4 bytes   "EAR\\0" for RefPack, "ZL1\\0".."ZL9\\0" for zlib
    size    i32 LE    length of the data after decompression
    stream            the compressed data

The game recognises a compressed file by the tag only. A bare RefPack stream
without the tag is read as an uncompressed file and rejected.

``refpack_decode`` and ``refpack_encode`` are ports of REF_decode and
REF_encode (EAC/refdecode.cpp, EAC/refencode.cpp). The encoder makes the same
choices as the original, so its output is byte-identical to the output of
WorldBuilder for the same input.
"""

from __future__ import annotations

import struct
import zlib

REFPACK_TAG = b"EAR\x00"
# How many earlier positions the encoder tries for each byte. The original
# tries all of them, which takes minutes in Python on a flat map. A bounded
# search gives a slightly larger stream that decodes to the same data.
DEFAULT_MAX_CHAIN = 48
_ZLIB_TAGS = tuple(b"ZL%d\x00" % level for level in range(1, 10))
# Containers the game knows but this library cannot unpack.
_UNSUPPORTED_TAGS = {
    b"NOX\x00": "NoxLZH",
    b"EAB\x00": "BTree",
    b"EAH\x00": "Huffman",
}


class CompressionError(ValueError):
    """The data is not a valid compressed stream."""


# ── Container ──────────────────────────────────────────────────────────────

def compression_tag(data: bytes) -> bytes | None:
    """Return the container tag of ``data``, or None if it is not compressed."""
    if len(data) < 8:
        return None
    tag = bytes(data[:4])
    if tag == REFPACK_TAG or tag in _ZLIB_TAGS or tag in _UNSUPPORTED_TAGS:
        return tag
    return None


def is_compressed(data: bytes) -> bool:
    """True if the game would treat ``data`` as a compressed file."""
    return compression_tag(data) is not None


def decompress(data: bytes) -> bytes:
    """Unpack a compression container. Uncompressed data is returned as is."""
    tag = compression_tag(data)
    if tag is None:
        return bytes(data)
    (size,) = struct.unpack_from("<i", data, 4)
    if size < 0:
        raise CompressionError(f"negative uncompressed size {size}")
    if tag == REFPACK_TAG:
        out = refpack_decode(data[8:])
    elif tag in _ZLIB_TAGS:
        try:
            stream = zlib.decompressobj()
            out = stream.decompress(data[8:], size + 1)
            if not stream.eof and len(out) <= size:
                raise zlib.error("incomplete stream")
        except zlib.error as exc:
            raise CompressionError(f"zlib stream is corrupt: {exc}") from exc
    else:
        raise CompressionError(
            f"{_UNSUPPORTED_TAGS[tag]} compression is not supported"
        )
    if len(out) != size:
        raise CompressionError(
            f"container says {size} bytes but the stream holds {len(out)}"
        )
    return out


def compress(data: bytes, max_chain: int = DEFAULT_MAX_CHAIN) -> bytes:
    """Pack ``data`` in a RefPack container, as WorldBuilder does."""
    return REFPACK_TAG + struct.pack("<i", len(data)) + refpack_encode(data, max_chain)


# ── RefPack decode ─────────────────────────────────────────────────────────

def refpack_decode(stream: bytes) -> bytes:
    """Decode a raw RefPack stream (port of REF_decode)."""
    src = memoryview(bytes(stream))
    n = len(src)
    if n < 2:
        raise CompressionError("RefPack stream is too short")
    kind = (src[0] << 8) | src[1]
    if (kind & 0xFF) != 0xFB:
        raise CompressionError(f"not a RefPack stream (header 0x{kind:04X})")
    pos = 2
    size_bytes = 4 if kind & 0x8000 else 3
    if kind & 0x100:
        pos += size_bytes  # skip the compressed size field
    if pos + size_bytes > n:
        raise CompressionError("RefPack header is truncated")
    ulen = int.from_bytes(src[pos:pos + size_bytes], "big")
    pos += size_bytes

    out = bytearray()
    try:
        while True:
            first = src[pos]
            pos += 1
            if not first & 0x80:  # short form
                second = src[pos]
                pos += 1
                run = first & 3
                if run:
                    out += src[pos:pos + run]
                    pos += run
                offset = ((first & 0x60) << 3) + second + 1
                length = ((first & 0x1C) >> 2) + 3
            elif not first & 0x40:  # int form
                second = src[pos]
                third = src[pos + 1]
                pos += 2
                run = second >> 6
                if run:
                    out += src[pos:pos + run]
                    pos += run
                offset = ((second & 0x3F) << 8) + third + 1
                length = (first & 0x3F) + 4
            elif not first & 0x20:  # very int form
                second = src[pos]
                third = src[pos + 1]
                forth = src[pos + 2]
                pos += 3
                run = first & 3
                if run:
                    out += src[pos:pos + run]
                    pos += run
                offset = (((first & 0x10) >> 4) << 16) + (second << 8) + third + 1
                length = (((first & 0x0C) >> 2) << 8) + forth + 5
            else:
                run = ((first & 0x1F) << 2) + 4
                if run <= 112:  # literal block
                    out += src[pos:pos + run]
                    pos += run
                    continue
                run = first & 3  # end of stream, with 0..3 literals
                out += src[pos:pos + run]
                break

            start = len(out) - offset
            if start < 0:
                raise CompressionError("RefPack reference before start of data")
            if offset >= length:
                out += out[start:start + length]
            else:
                # The reference overlaps the bytes it produces.
                chunk = bytes(out[start:])
                repeats = -(-length // offset)
                out += (chunk * repeats)[:length]
    except IndexError as exc:
        raise CompressionError("RefPack stream is truncated") from exc

    if len(out) != ulen:
        raise CompressionError(
            f"RefPack header says {ulen} bytes but the stream holds {len(out)}"
        )
    return bytes(out)


# ── RefPack encode ─────────────────────────────────────────────────────────

_MAX_BACK = 131071
_MAX_MATCH = 1028


def _match_length(data: bytes, a: int, b: int, limit: int) -> int:
    """Count equal bytes at ``a`` and ``b``, up to ``limit`` (port of matchlen)."""
    if data[a:a + limit] == data[b:b + limit]:
        return limit
    lo, hi = 0, limit
    # Largest n with data[a:a+n] == data[b:b+n], found by bisection.
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if data[a:a + mid] == data[b:b + mid]:
            lo = mid
        else:
            hi = mid
    return lo


def refpack_encode(data: bytes, max_chain: int = DEFAULT_MAX_CHAIN) -> bytes:
    """Encode ``data`` as a raw RefPack stream (port of REF_encode).

    ``max_chain`` limits the match search. Use 0 for the unlimited search of
    the original, which gives byte-identical output to WorldBuilder.
    """
    data = bytes(data)
    size = len(data)
    out = bytearray()
    if size > 0xFFFFFF:
        out += b"\x90\xfb" + size.to_bytes(4, "big")
    else:
        out += b"\x10\xfb" + size.to_bytes(3, "big")

    # The original reads up to 3 bytes past the end while it hashes. Pad so
    # that the same reads are valid here; the padding is never encoded.
    padded = data + b"\x00\x00\x00\x00"
    hashtbl = [-1] * 65536
    link = [0] * 131072

    run = 0
    cptr = 0
    rptr = 0
    remaining = size - 4

    while remaining >= 0:
        boffset = 0
        blen = 2
        bcost = 2
        mlen = remaining if remaining < _MAX_MATCH else _MAX_MATCH
        h = ((padded[cptr] << 8) | padded[cptr + 2]) ^ (padded[cptr + 1] << 4)
        hoffset = hashtbl[h]
        minhoffset = cptr - _MAX_BACK
        if minhoffset < 0:
            minhoffset = 0

        if hoffset >= minhoffset:
            tries = max_chain
            while True:
                if padded[cptr + blen] == padded[hoffset + blen]:
                    tlen = _match_length(padded, cptr, hoffset, mlen)
                    if tlen > blen:
                        toffset = cptr - 1 - hoffset
                        if toffset < 1024 and tlen <= 10:
                            tcost = 2
                        elif toffset < 16384 and tlen <= 67:
                            tcost = 3
                        else:
                            tcost = 4
                        if tlen - tcost > blen - bcost:
                            blen = tlen
                            bcost = tcost
                            boffset = toffset
                            if blen >= _MAX_MATCH:
                                break
                hoffset = link[hoffset & 131071]
                if hoffset < minhoffset:
                    break
                tries -= 1
                if tries == 0:
                    break

        if bcost >= blen or remaining < 4:
            link[cptr & 131071] = hashtbl[h]
            hashtbl[h] = cptr
            run += 1
            cptr += 1
            remaining -= 1
            continue

        while run > 3:  # literal block
            tlen = run & ~3
            if tlen > 112:
                tlen = 112
            run -= tlen
            out.append(0xE0 + (tlen >> 2) - 1)
            out += data[rptr:rptr + tlen]
            rptr += tlen
        if bcost == 2:
            out.append((((boffset >> 8) << 5) + ((blen - 3) << 2) + run) & 0xFF)
            out.append(boffset & 0xFF)
        elif bcost == 3:
            out.append(0x80 + (blen - 4))
            out.append(((run << 6) + (boffset >> 8)) & 0xFF)
            out.append(boffset & 0xFF)
        else:
            out.append(
                (0xC0 + ((boffset >> 16) << 4) + (((blen - 5) >> 8) << 2) + run) & 0xFF
            )
            out.append((boffset >> 8) & 0xFF)
            out.append(boffset & 0xFF)
            out.append((blen - 5) & 0xFF)
        if run:
            out += data[rptr:rptr + run]
            run = 0

        for _ in range(blen):
            h = ((padded[cptr] << 8) | padded[cptr + 2]) ^ (padded[cptr + 1] << 4)
            link[cptr & 131071] = hashtbl[h]
            hashtbl[h] = cptr
            cptr += 1
        rptr = cptr
        remaining -= blen

    remaining += 4
    run += remaining
    while run > 3:  # no match at the end, use literals
        tlen = run & ~3
        if tlen > 112:
            tlen = 112
        run -= tlen
        out.append(0xE0 + (tlen >> 2) - 1)
        out += data[rptr:rptr + tlen]
        rptr += tlen
    out.append(0xFC + run)  # end of stream command with 0..3 literals
    if run:
        out += data[rptr:rptr + run]
    return bytes(out)
