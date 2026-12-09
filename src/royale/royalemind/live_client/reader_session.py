"""Own one host-RAM observer for an automatic session, independently of match controllers."""


class ReaderSession:
    def __init__(self):
        self.reader = None
        self.key = None

    def owns(self, reader):
        return reader is not None and self.reader is reader

    def discard(self):
        old, self.reader, self.key = self.reader, None, None
        if old is not None:
            old.close()

    def acquire(self, key, factory, *, current=None):
        reader = self.reader
        if reader is not None:
            try:
                valid = self.key == key and not reader._closed
                if valid and current is not None:
                    valid = current(reader)
                if valid:
                    reader.phys.refresh_regions()
                    reader.proc.clear_cache()
                    valid = reader.proc.verify_alive()
            except Exception:
                valid = False
            if not valid:
                self.discard()
                reader = None
        if reader is None:
            reader = factory()
            # Register ownership before the Run constructor performs its remaining checks.
            self.reader, self.key = reader, key
        reader.proc.clear_cache()
        reader.own = 1
        reader.fast = None
        reader.discovery_report = {}
        reader._discover_runs = None
        reader._discover_stripes = None
        reader._cache_discover_runs = False
        return reader

    def close(self):
        self.discard()
