from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PushDeviceRegistration(BaseModel):
    """[installation_id] is the Firebase Installation ID, not a registration token."""

    installation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{20,200}$")
    platform: Literal["android"]

    model_config = ConfigDict(extra="forbid")
