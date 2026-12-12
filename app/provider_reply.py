"""An adapter-attested reply. Parsed model content cannot set these attributes."""


def reported_identifier(value: object) -> str | None:
    """Keep printable transport identifiers and avoid persisting arbitrary envelopes."""
    if isinstance(value, str) and 0 < len(value) <= 256 and value.isprintable() and value.strip():
        return value
    return None


class AdapterReply(dict):
    def __init__(self, content: dict, *, provider: str, model: str, digest: str | None = None,
                 requested_model: str | None = None, reported_model: str | None = None,
                 observed_model: str | None = None, observed_model_digest: str | None = None,
                 model_digest_source: str | None = None, model_identity: str | None = None):
        super().__init__(content)
        self.provider = provider
        self.model = model
        self.digest = digest
        self.requested_model = requested_model
        self.reported_model = reported_model
        self.observed_model = observed_model
        self.observed_model_digest = observed_model_digest
        self.model_digest_source = model_digest_source
        self.model_identity = model_identity

    def provenance(self) -> dict:
        """Only transport and adapter metadata may populate these fields."""
        return {
            "provider": self.provider,
            "reported_model": self.reported_model,
            "observed_model": self.observed_model,
            "observed_model_digest": self.observed_model_digest,
            "model_digest_source": self.model_digest_source,
            "model_identity": self.model_identity,
            "model_digest": self.digest,
        }
