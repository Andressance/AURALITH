"""Storage fan-out across several backends.

Three modes, chosen with ``AURALITH_STORAGE_MODE``:

``mirror``
    Every upload is written to every provider (a replica per backend); reads try
    them in turn, so one dead or full backend does not take the library down.
``failover``
    Uploads go to the first provider that accepts and the rest are only a
    fallback for later reads (the old ``AURALITH_STORAGE_MIRROR=false``).
``balance``
    Every upload goes to a single provider: the one holding the fewest objects.
    Songs are spread across the backends instead of duplicated, so storage and
    playback bandwidth are split between quotas. When the chosen backend is full
    or down the next least-loaded one takes the write.

Reads always try the provider that last served a key first, then the others, so a
key stored by any backend can be streamed without touching the database and a
quota-exhausted backend is skipped automatically.
"""

import logging
import mimetypes
import threading

logger = logging.getLogger(__name__)

MODES = {"mirror", "failover", "balance"}


class MultiStorageProvider:
    def __init__(self, providers, mode: str | None = None, labels=None):
        providers = list(providers)
        if not providers:
            raise RuntimeError("MultiStorageProvider needs at least one provider")
        self.providers = providers
        self.mode = (mode or "mirror").strip().lower()
        if self.mode not in MODES:
            raise RuntimeError(
                f"Unknown storage mode '{self.mode}'; use one of: {', '.join(sorted(MODES))}"
            )
        self.labels = self._unique_labels(labels or [type(p).__name__ for p in providers])
        self._load = {label: 0 for label in self.labels}
        self._hints: dict[str, int] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _unique_labels(candidates) -> list[str]:
        labels = []
        for index, value in enumerate(candidates):
            label = str(value or f"provider-{index + 1}").strip().lower()
            if label in labels:
                label = f"{label}-{index + 1}"
            labels.append(label)
        return labels

    # -- load accounting ---------------------------------------------------
    def seed(self, loads: dict[str, int]) -> None:
        """Start the balance counters from what is already stored in the database."""
        with self._lock:
            for label, count in (loads or {}).items():
                if label in self._load:
                    self._load[label] = max(0, int(count))
                    continue
                # A label stored by an old configuration (provider removed or renamed)
                # still counts towards the busiest backend so it can be rebalanced.
                self._load.setdefault(label, max(0, int(count)))

    def usage(self) -> dict[str, int]:
        with self._lock:
            return dict(self._load)

    def least_loaded_index(self) -> int:
        with self._lock:
            return min(
                range(len(self.providers)),
                key=lambda index: (self._load.get(self.labels[index], 0), index),
            )

    def set_mode(self, mode: str) -> str:
        """Switch between copies and a split library without a restart."""
        mode = (mode or "").strip().lower()
        if mode not in MODES:
            raise RuntimeError(
                f"Unknown storage mode '{mode}'; use one of: {', '.join(sorted(MODES))}"
            )
        with self._lock:
            self.mode = mode
        return mode

    def index_for_label(self, label: str) -> int | None:
        label = (label or "").strip().lower()
        return self.labels.index(label) if label in self.labels else None

    def locate(self, key: str) -> str | None:
        """Label of the backend that stored (or last served) this key, if known."""
        with self._lock:
            index = self._hints.get(key)
            if index is None or not 0 <= index < len(self.providers):
                return None
            return self.labels[index]

    def prefer(self, key: str, label: str | None) -> None:
        """Start the next read of a key at the backend recorded in the database.

        Without it, a cold read of a song kept on the second quota costs a failed
        request on the first one. An unknown label is ignored.
        """
        index = self.index_for_label(label) if label else None
        if index is None:
            return
        with self._lock:
            self._hints[key] = index

    # -- ordering ----------------------------------------------------------
    def _ordered(self, key: str):
        with self._lock:
            hint = self._hints.get(key, 0)
        if not 0 <= hint < len(self.providers):
            hint = 0
        preferred = self.providers[hint]
        return [preferred] + [
            provider for index, provider in enumerate(self.providers) if index != hint
        ]

    def _remember(self, key: str, provider) -> None:
        try:
            index = self.providers.index(provider)
        except ValueError:
            return
        with self._lock:
            self._hints[key] = index

    def _count(self, index: int, delta: int = 1) -> None:
        with self._lock:
            label = self.labels[index]
            self._load[label] = max(0, self._load.get(label, 0) + delta)

    # -- writes ------------------------------------------------------------
    def upload(self, key: str, content: bytes, content_type: str) -> str:
        if self.mode == "balance":
            with self._lock:
                order = sorted(
                    range(len(self.providers)),
                    key=lambda index: (self._load.get(self.labels[index], 0), index),
                )
            single = True
        else:
            order = list(range(len(self.providers)))
            single = self.mode != "mirror"
        failures = []
        written = 0
        for index in order:
            provider = self.providers[index]
            try:
                provider.upload(key, content, content_type)
            except Exception as error:  # noqa: BLE001 - one backend must not block the rest
                failures.append(error)
                logger.warning(
                    "Storage provider %s (%s) could not store %s: %s",
                    self.labels[index],
                    type(provider).__name__,
                    key,
                    error,
                )
                continue
            written += 1
            self._count(index)
            self._remember(key, provider)
            if single:
                break
        if not written:
            if failures:
                raise failures[0]
            raise RuntimeError(f"No storage provider accepted {key}")
        return key

    def open(self, key: str, start: int | None = None, end: int | None = None):
        last_error = None
        for provider in self._ordered(key):
            try:
                stream = provider.open(key, start=start, end=end)
            except FileNotFoundError:
                continue
            except Exception as error:  # noqa: BLE001 - try the replica
                last_error = error
                logger.warning(
                    "Storage provider %s failed to open %s: %s",
                    type(provider).__name__,
                    key,
                    error,
                )
                continue
            self._remember(key, provider)
            return stream
        if last_error is not None:
            raise last_error
        raise FileNotFoundError(key)

    def signed_url(self, key: str, expires_in: int = 3600) -> str | None:
        """A direct-download URL from the backend that actually holds the key.

        Signing does not touch the object, so the copy is confirmed first: a stale
        hint, a paused backend or an exhausted quota falls through to the next
        provider, and ``None`` leaves the caller streaming through the API.
        """
        for provider in self._ordered(key):
            sign = getattr(provider, "signed_url", None)
            if not callable(sign):
                continue
            try:
                if not provider.exists(key):
                    continue
            except Exception as error:  # noqa: BLE001 - try the next backend
                logger.warning(
                    "Storage provider %s could not confirm %s: %s",
                    type(provider).__name__,
                    key,
                    error,
                )
                continue
            url = sign(key, expires_in)
            if url:
                self._remember(key, provider)
                return url
        return None

    def size(self, key: str) -> int:
        last_error = None
        for provider in self._ordered(key):
            try:
                size = provider.size(key)
            except FileNotFoundError:
                continue
            except Exception as error:  # noqa: BLE001 - try the replica
                last_error = error
                continue
            self._remember(key, provider)
            return size
        if last_error is not None:
            raise last_error
        raise FileNotFoundError(key)

    def exists(self, key: str) -> bool:
        last_error = None
        for provider in self._ordered(key):
            try:
                if provider.exists(key):
                    self._remember(key, provider)
                    return True
            except Exception as error:  # noqa: BLE001 - try the replica
                last_error = error
        if last_error is not None:
            raise last_error
        return False

    def delete(self, key: str) -> None:
        first_error = None
        for provider in self.providers:
            try:
                provider.delete(key)
            except FileNotFoundError:
                continue
            except Exception as error:  # noqa: BLE001 - delete everywhere we can
                if first_error is None:
                    first_error = error
                logger.warning(
                    "Storage provider %s could not delete %s: %s",
                    type(provider).__name__,
                    key,
                    error,
                )
        with self._lock:
            index = self._hints.pop(key, None)
        if index is not None and 0 <= index < len(self.providers):
            self._count(index, -1)
        if first_error is not None:
            raise first_error

    # -- moves -------------------------------------------------------------
    def move(self, key: str, target_index: int) -> str:
        """Copy one object to a single backend, verify it and drop the other copies.

        Used to rebalance a library between quotas. The object is read through the
        normal fallback, so it works whether the current copy is on one backend or
        on several.
        """
        if not 0 <= target_index < len(self.providers):
            raise RuntimeError(f"Invalid storage target {target_index}")
        target = self.providers[target_index]
        size = self.size(key)
        with self.open(key) as source:
            content = source.read(size + 1)
        if len(content) != size:
            raise RuntimeError(f"Incomplete read while moving {key}")
        content_type = mimetypes.guess_type(key)[0] or "application/octet-stream"
        target.upload(key, content, content_type)
        if target.size(key) != size:
            raise RuntimeError(f"Size mismatch after moving {key}")
        with self._lock:
            previous = self._hints.get(key)
        for index, provider in enumerate(self.providers):
            if index == target_index:
                continue
            try:
                provider.delete(key)
            except FileNotFoundError:
                continue
            except Exception as error:  # noqa: BLE001 - the copy on target is safe
                logger.warning(
                    "Could not remove %s from %s after moving it: %s",
                    key,
                    self.labels[index],
                    error,
                )
        with self._lock:
            self._hints[key] = target_index
        if previous is not None and previous != target_index and 0 <= previous < len(self.providers):
            self._count(previous, -1)
        self._count(target_index)
        return self.labels[target_index]
