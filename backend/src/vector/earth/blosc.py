"""Pure-Python decoders for Blosc-compressed Zarr chunks (stdlib only, no native codecs).

The WeatherBench 2 copy of ERA5 on Google Cloud Storage is stored as Zarr v2 arrays whose chunks
are compressed with Blosc 1 (LZ4 codec, byte shuffle). This module decodes exactly that:

* the Blosc 1 frame: a 16-byte header (version, flags, type size, uncompressed size, block size,
  compressed size), the block-start table, and per block one stream (or ``typesize`` streams
  when the block is split; the short last block never is), each prefixed by its compressed
  length; a stream whose compressed length equals its raw length is stored raw (c-blosc 1.x,
  ``blosc/blosc.c``; format notes in ``README_CHUNK_FORMAT.rst``);
* the LZ4 block format (lz4 ``doc/lz4_Block_format.md``): sequences of a token, literals, a
  2-byte little-endian offset and a match (overlapping copies allowed);
* the byte-shuffle filter (bytes of the same significance grouped together per block).

Anything else (bit shuffle, other codecs, Blosc 2 frames) is refused with :class:`BloscError`;
nothing is guessed. Output sizes are bounded by the caller's ``max_bytes``.
"""

from __future__ import annotations

import struct

MAX_OUT = 64 * 1_048_576
MIN_BLOCK = 128  # c-blosc MIN_BUFFERSIZE: smaller blocks occur only as the whole buffer

_DOSHUFFLE = 0x01
_MEMCPYED = 0x02
_DOBITSHUFFLE = 0x04
_DONT_SPLIT = 0x10
_LZ4 = 1  # compressor code in bits 5-7 of the flags


class BloscError(ValueError):
    pass


def lz4_block(src: bytes | memoryview, size: int) -> bytes:
    """Decompress one LZ4 block whose decompressed length is exactly ``size``."""
    out = bytearray()
    n = len(src)
    i = 0
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                if i >= n:
                    raise BloscError("lz4: truncated literal length")
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        if i + lit > n:
            raise BloscError("lz4: literal run past the end of the input")
        out += src[i : i + lit]
        i += lit
        if i >= n:
            break  # the last sequence carries literals only
        if i + 2 > n:
            raise BloscError("lz4: truncated match offset")
        off = src[i] | (src[i + 1] << 8)
        i += 2
        if off == 0 or off > len(out):
            raise BloscError("lz4: match offset outside the decoded data")
        mlen = (token & 15) + 4
        if mlen == 19:
            while True:
                if i >= n:
                    raise BloscError("lz4: truncated match length")
                b = src[i]
                i += 1
                mlen += b
                if b != 255:
                    break
        if len(out) + mlen > size:
            raise BloscError("lz4: output larger than declared")
        start = len(out) - off
        if mlen <= off:
            out += out[start : start + mlen]
        else:  # overlapping copy: repeat the last `off` bytes
            pattern = bytes(out[start:])
            reps, rest = divmod(mlen, off)
            out += pattern * reps + pattern[:rest]
    if len(out) != size:
        raise BloscError(f"lz4: decoded {len(out)} bytes, expected {size}")
    return bytes(out)


def unshuffle(data: bytes, typesize: int) -> bytes:
    """Undo Blosc's byte shuffle over one block (trailing partial element left as is)."""
    if typesize <= 1:
        return data
    nelem = len(data) // typesize
    body = nelem * typesize
    out = bytearray(len(data))
    for j in range(typesize):
        out[j:body:typesize] = data[j * nelem : (j + 1) * nelem]
    out[body:] = data[body:]
    return bytes(out)


def decompress(chunk: bytes, *, max_bytes: int = MAX_OUT) -> bytes:
    """Decode one Blosc 1 frame (LZ4 or stored, byte shuffle or none)."""
    if len(chunk) < 16:
        raise BloscError("blosc: shorter than its 16-byte header")
    version, _vlz, flags, typesize = chunk[0], chunk[1], chunk[2], chunk[3]
    nbytes, blocksize, cbytes = struct.unpack_from("<III", chunk, 4)
    if version not in (1, 2):
        raise BloscError(f"blosc: unsupported format version {version}")
    if cbytes != len(chunk):
        raise BloscError(f"blosc: header says {cbytes} bytes, chunk has {len(chunk)}")
    if nbytes > max_bytes:
        raise BloscError(f"blosc: {nbytes} bytes uncompressed exceeds the limit {max_bytes}")
    if flags & _DOBITSHUFFLE:
        raise BloscError("blosc: bit shuffle is not supported")
    if typesize < 1:
        raise BloscError("blosc: type size 0")
    if flags & _MEMCPYED:
        if 16 + nbytes != len(chunk):
            raise BloscError("blosc: stored chunk has the wrong size")
        return bytes(chunk[16:])
    codec = flags >> 5
    if codec != _LZ4:
        raise BloscError(f"blosc: codec {codec} is not supported (only LZ4)")
    if blocksize < 1:
        raise BloscError("blosc: block size 0")
    if blocksize > nbytes:
        raise BloscError(f"blosc: block size {blocksize} exceeds the {nbytes} bytes it holds")
    if blocksize % typesize:
        raise BloscError(f"blosc: block size {blocksize} is not a multiple of type size {typesize}")
    if blocksize < MIN_BLOCK and blocksize != nbytes:
        # c-blosc clamps blocks to at least MIN_BLOCK unless one block holds the whole buffer;
        # tiny blocks would only multiply the per-block work an untrusted frame can demand
        raise BloscError(f"blosc: block size {blocksize} below the c-blosc minimum {MIN_BLOCK}")
    nblocks = -(-nbytes // blocksize)
    table_end = 16 + 4 * nblocks
    if table_end > len(chunk):
        raise BloscError("blosc: truncated block table")
    starts = struct.unpack_from(f"<{nblocks}i", chunk, 16)
    previous = table_end - 1
    for start in starts:
        if start <= previous:
            raise BloscError("blosc: block starts must lie after the table and strictly increase")
        previous = start
    view = memoryview(chunk)
    out = bytearray()
    for k, start in enumerate(starts):
        leftover = k == nblocks - 1 and nbytes % blocksize != 0
        bsize = nbytes % blocksize if leftover else blocksize
        # c-blosc never splits the leftover (short) last block
        split = not (flags & _DONT_SPLIT) and not leftover and typesize > 1
        nstreams = typesize if split else 1
        ssize = bsize // nstreams
        pos = start
        block = bytearray()
        for _ in range(nstreams):
            if pos < 0 or pos + 4 > len(chunk):
                raise BloscError("blosc: block offset outside the chunk")
            (csize,) = struct.unpack_from("<i", chunk, pos)
            pos += 4
            if csize <= 0 or pos + csize > len(chunk):
                raise BloscError("blosc: stream length outside the chunk")
            src = view[pos : pos + csize]
            block += bytes(src) if csize == ssize else lz4_block(src, ssize)
            pos += csize
        out += unshuffle(bytes(block), typesize) if flags & _DOSHUFFLE else block
    if len(out) != nbytes:
        raise BloscError(f"blosc: decoded {len(out)} bytes, expected {nbytes}")
    return bytes(out)
