"""Pass the viewer's newest authorized Android frame to the read-only policy worker."""
import struct
import time

HEADER = struct.Struct("<QdHH")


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
        if not (0 < width <= 4096 and 0 < height <= 4096):
            raise RuntimeError("Invalid Android viewer frame dimensions")
        payload = source.read(width * height * 3)
        if len(payload) != width * height * 3:
            return
        rgb = np.frombuffer(payload, dtype=np.uint8).reshape(height, width, 3)
        yield np.ascontiguousarray(rgb[:, :, ::-1]), seq, received - start, received
