"""One buyer's negotiation over one product."""

import secrets
import uuid
from dataclasses import asdict, dataclass, field


@dataclass
class Session:
    product_id: str
    code_prefix: str = "DEAL"
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: str = "open"  # open -> agreed -> finalized, or closed
    standing_price: int | None = None  # what the buyer may finalize at
    last_offer: int | None = None
    history: list = field(default_factory=list)
    # Chosen once per session, so retrying finalize can never create two codes.
    discount_code: str = ""
    result: dict | None = None
    refused_offers: int = 0  # invalid offers; they don't use up max_offers

    def __post_init__(self):
        if not self.discount_code:
            self.discount_code = f"{self.code_prefix}-{secrets.token_hex(4).upper()}"

    def offers_left(self, policy):
        return policy.max_offers - len(self.history)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(**data)
