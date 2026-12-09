"""Pass the viewer's newest authorized Android frame to the read-only policy worker."""
import struct
import time
import zlib

HEADER = struct.Struct("<QdHH")
COMPRESSED = 1 << 15
PAYLOAD_SIZE = struct.Struct("<I")


def pipe_frames(source, stop, duration=None):
    import numpy as np

    start = time.perf_counter()
    while not stop.is_set() and (duration is None or time.perf_counter() - start < duration):
        header = source.read(HEADER.size)
        if not header:
            return
        if len(header) != HEADER.size:
            raise RuntimeError("The Android viewer frame header was truncated")
        seq, received, width, height = HEADER.unpack(header)
        compressed = width & COMPRESSED
        width &= ~COMPRESSED
        if not (0 < width <= 4096 and 0 < height <= 4096):
            raise RuntimeError("Invalid Android viewer frame dimensions")
        expected = width * height * 3
        size = expected
        if compressed:
            length = source.read(PAYLOAD_SIZE.size)
            if len(length) != PAYLOAD_SIZE.size:
                raise RuntimeError("The Android viewer frame length was truncated")
            size, = PAYLOAD_SIZE.unpack(length)
            if not 0 < size < expected:
                raise RuntimeError("Invalid compressed Android viewer frame length")
        payload = source.read(size)
        if compressed:
            decoder = zlib.decompressobj()
            payload = decoder.decompress(payload, expected + 1)
            if not decoder.eof or decoder.unused_data:
                raise RuntimeError("The compressed Android viewer frame was truncated or malformed")
        if len(payload) != expected:
            if stop.is_set():
                return
            raise RuntimeError("The Android viewer frame payload was truncated")
        rgb = np.frombuffer(payload, dtype=np.uint8).reshape(height, width, 3)
        yield np.ascontiguousarray(rgb[:, :, ::-1]), seq, received - start, received
