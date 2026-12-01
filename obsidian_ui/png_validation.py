"""Bounded structural validation for ordinary Qt 8-bit RGB/RGBA PNG screenshots.
Does not certify visual quality, content, or GPU rendering.
"""
import struct
import zlib
from pathlib import Path

SIGNATURE = b'\x89PNG\r\n\x1a\n'
MAX_FILE = 64 * 1024 * 1024
MAX_RAW = 96 * 1024 * 1024

def valid_screenshot(path, min_width=960, min_height=640):
    try:
        with Path(path).open('rb') as f:
            data = f.read(MAX_FILE + 1)
        if len(data) > MAX_FILE or not data.startswith(SIGNATURE): return False
        pos = 8; header = None; payload = bytearray(); ended = False; idat_closed = False
        while pos < len(data):
            if pos + 12 > len(data): return False
            size, kind = struct.unpack_from('>I4s', data, pos)
            end = pos + 12 + size
            if end > len(data): return False
            chunk = data[pos+8:end-4]
            crc = struct.unpack_from('>I', data, end-4)[0]
            if zlib.crc32(chunk, zlib.crc32(kind)) & 0xffffffff != crc: return False
            if not all(65 <= c <= 90 or 97 <= c <= 122 for c in kind): return False
            if kind[2] & 32: return False  # reserved bit must be clear
            if header is None and kind != b'IHDR': return False
            if kind == b'IHDR':
                if header is not None or size != 13: return False
                w,h,depth,color,compression,filter_method,interlace = struct.unpack('>IIBBBBB',chunk)
                if not (min_width <= w <= 8192 and min_height <= h <= 8192): return False
                if depth != 8 or color not in (2,6) or any((compression,filter_method,interlace)): return False
                stride = w * (3 if color == 2 else 4) + 1
                expected = h * stride
                if expected > MAX_RAW: return False
                header = (stride,h,expected)
            elif kind == b'IDAT':
                if idat_closed: return False
                payload.extend(chunk)
            elif kind == b'IEND':
                if size or not payload or end != len(data): return False
                ended = True
            elif not kind[0] & 32:
                # Critical chunks beyond IHDR/IDAT/IEND are not expected for Qt screenshots.
                return False
            if payload and kind != b'IDAT': idat_closed = True
            pos = end
            if ended: break
        if not ended or header is None: return False
        stride,h,expected = header
        d = zlib.decompressobj()
        pixels = d.decompress(payload, expected + 1)
        return (len(pixels) == expected and d.eof and not d.unused_data and not d.unconsumed_tail
                and all(pixels[i*stride] <= 4 for i in range(h)))
    except (OSError, ValueError, struct.error, zlib.error, OverflowError):
        return False
