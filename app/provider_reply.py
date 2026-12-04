"""An adapter-attested reply. Parsed model content cannot set these attributes."""


class AdapterReply(dict):
    def __init__(self, content: dict, *, provider: str, model: str, digest: str | None = None):
        super().__init__(content)
        self.provider = provider
        self.model = model
        self.digest = digest
