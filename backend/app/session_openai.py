"""Short-lived, tab-specific credentials for image and intent calls only."""

from threading import Lock
from time import monotonic
from uuid import UUID, uuid4

from .providers import Providers, ProviderUnavailable
from .schemas import Capabilities, Model, OpenAISettings, OpenAIStatus


class SessionProvider(Providers):
    def __init__(self, settings: OpenAISettings, ttl: int) -> None:
        # Do not load environment credentials, voice settings or Whisper weights.
        # Providers._request checks _cloud_ready and debits this budget under _lock.
        self._lock = Lock()
        self._key = settings.api_key.get_secret_value()
        self._calls = 0
        self.usage = []
        self.enabled = True
        self.model = settings.model
        self.effort = "low"
        self.budget = settings.budget
        self.config_id = uuid4()
        self.expires = monotonic() + ttl

    def _cloud_ready(self) -> bool:
        return monotonic() < self.expires and super()._cloud_ready()

    def capabilities(self) -> Capabilities:
        ready = self.remaining() > 0
        return Capabilities(
            local_ocr=False, vision_provider=ready, intent_provider=ready,
            transcription="unavailable", speech="browser",
        )

    def _json(self, prompt: str, data: dict, output: type[Model], image: bytes | None = None) -> Model:
        if prompt not in {"candidates", "intent"}:
            raise ProviderUnavailable()
        try:
            result = super()._json(prompt, data, output, image)
        except (AttributeError, TypeError, ValueError):
            # A malformed provider envelope must not turn into a traceback or a public response.
            raise ProviderUnavailable() from None
        if not self._key or self._key in result.model_dump_json():
            raise ProviderUnavailable()
        return result

    def revoke(self) -> None:
        with self._lock:
            self.enabled = False
            self._key = ""

    def remaining(self) -> int:
        with self._lock:
            return self.budget - self._calls if self._cloud_ready() else 0


class OpenAISessions:
    def __init__(self, ttl: int, capacity: int = 16) -> None:
        self.ttl = ttl
        self.capacity = capacity
        self._lock = Lock()
        self._entries: dict[tuple[UUID, str], SessionProvider] = {}

    def _purge(self) -> None:
        now = monotonic()
        for key in [key for key, provider in self._entries.items() if provider.expires <= now]:
            self._entries.pop(key).revoke()

    def purge(self) -> None:
        with self._lock:
            self._purge()

    def close(self) -> None:
        with self._lock:
            for provider in self._entries.values():
                provider.revoke()
            self._entries.clear()

    def configure(self, session: UUID, origin: str, settings: OpenAISettings) -> OpenAIStatus | None:
        with self._lock:
            self._purge()
            key = (session, origin)
            if previous := self._entries.pop(key, None):
                previous.revoke()
            if len(self._entries) >= self.capacity:
                return None
            provider = SessionProvider(settings, self.ttl)
            self._entries[key] = provider
            return OpenAIStatus(
                config_id=provider.config_id, model=settings.model, budget=settings.budget, ttl_seconds=self.ttl
            )

    def get(self, session: UUID, origin: str, config_id: UUID) -> SessionProvider | None:
        with self._lock:
            self._purge()
            provider = self._entries.get((session, origin))
            if provider and provider.config_id == config_id and provider.remaining():
                return provider
            return None

    def delete(self, session: UUID, origin: str) -> None:
        with self._lock:
            if provider := self._entries.pop((session, origin), None):
                provider.revoke()
