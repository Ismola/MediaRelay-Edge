from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}$")]
Checksum = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Credential = Annotated[str, Field(min_length=32, max_length=128)]
HotspotMode = Literal["no_internet", "always"]
JobCount = Annotated[int, Field(ge=0, le=1_000_000_000)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Policy(Contract):
    automatic_import: bool = True
    poll_seconds: int = Field(default=30, ge=5, le=3600)
    min_free_mib: int = Field(default=256, ge=32, le=1_000_000)
    max_asset_mib: int = Field(default=16384, ge=1, le=1_000_000)
    extensions: list[str] = Field(
        default_factory=lambda: [
            "jpg",
            "jpeg",
            "nef",
            "cr2",
            "cr3",
            "arw",
            "dng",
            "png",
            "heic",
            "mp4",
            "mov",
        ],
        max_length=64,
    )

    @field_validator("extensions")
    @classmethod
    def validate_extensions(cls, values):
        if any(
            not value.isascii() or not value.isalnum() or len(value) > 12
            for value in values
        ):
            raise ValueError("extensions must be ASCII alphanumeric")
        return [value.lower() for value in values]


class Destination(Contract):
    id: Identifier
    kind: Literal["opencloud", "webdav", "immich", "s3"]
    url: str = Field(max_length=1024)
    username: str = Field(default="", max_length=256)
    secret: SecretStr
    mode: Literal["PUSH_ONLY", "PUSH_WITH_VERIFICATION"] = "PUSH_WITH_VERIFICATION"
    bucket: str = Field(default="", max_length=63)
    region: str = Field(default="us-east-1", pattern=r"^[a-z0-9-]{1,32}$")
    timeout_seconds: int = Field(default=90, ge=5, le=900)
    multipart_threshold_mib: int = Field(default=128, ge=8, le=4096)


class Conditions(Contract):
    extensions: list[str] = Field(default_factory=list, max_length=64)
    sources: list[Identifier] = Field(default_factory=list, max_length=64)
    devices: list[Identifier] = Field(default_factory=list, max_length=64)
    camera_models: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        default_factory=list, max_length=64
    )
    min_bytes: int | None = Field(default=None, ge=0)
    max_bytes: int | None = Field(default=None, ge=1)
    imported_from: datetime | None = None
    imported_before: datetime | None = None
    captured_from: date | None = None
    captured_before: date | None = None

    @model_validator(mode="after")
    def ranges(self):
        if self.min_bytes is not None and self.max_bytes is not None:
            if self.min_bytes > self.max_bytes:
                raise ValueError("Invalid size interval")
        for timestamp in (self.imported_from, self.imported_before):
            if timestamp is not None and timestamp.utcoffset() is None:
                raise ValueError("Import dates require a timezone")
        if self.imported_from and self.imported_before:
            if self.imported_from >= self.imported_before:
                raise ValueError("Invalid import date interval")
        if self.captured_from and self.captured_before:
            if self.captured_from >= self.captured_before:
                raise ValueError("Invalid capture date interval")
        return self


class Rule(Contract):
    destination: Identifier
    extensions: list[str] = Field(default_factory=list, max_length=64)
    sources: list[Identifier] = Field(default_factory=list, max_length=64)
    path: str = Field(
        default="{year}/{month}/{checksum}/{original_filename}", max_length=512
    )
    priority: int = Field(default=0, ge=-100, le=100)
    enabled: bool = True
    action: Literal["upload", "ignore", "confirm"] = "upload"
    any_of: list[Conditions] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def require_conditions(self):
        if any(not item.model_dump(exclude_defaults=True) for item in self.any_of):
            raise ValueError("An alternative needs at least one condition")
        return self


class EdgeConfig(Contract):
    version: Literal[1] = 1
    policy: Policy = Field(default_factory=Policy)
    destinations: list[Destination] = Field(default_factory=list, max_length=32)
    rules: list[Rule] = Field(default_factory=list, max_length=100)
    enable_ptp: bool = False
    storage_quota_mib: int = Field(default=0, ge=0, le=1_000_000)
    hotspot_mode: HotspotMode | None = None
    allow_original_delete: bool = False


class DeviceSettings(Contract):
    enable_ptp: bool | None = None
    storage_quota_mib: int | None = Field(default=None, ge=0, le=1_000_000)
    hotspot_mode: HotspotMode | None = None


class DevicePolicy(Policy):
    edge: DeviceSettings | None = None


class DeviceActivity(Contract):
    transferring: JobCount
    waiting: JobCount
    paused: JobCount
    failed: JobCount
    completed: JobCount
    storage_total: int = Field(ge=0)
    hotspot_active: bool | None = None
    hotspot_mode: HotspotMode | None = None
    internet: bool | None = None


class Peripheral(Contract):
    kind: Literal["camera", "storage", "usb"]
    name: str = Field(min_length=1, max_length=128)


class DeviceHardware(Contract):
    model: str = Field(min_length=1, max_length=128)
    peripherals: list[Peripheral] = Field(default_factory=list, max_length=24)


class PairRequest(Contract):
    device_id: Identifier
    name: str = Field(min_length=1, max_length=64)
    proof: Credential


class Telemetry(Contract):
    protocol: Literal[1] = 1
    version: str = Field(max_length=32)
    revision: int = Field(ge=0)
    local_changes: bool = False
    policy: Policy
    queue: int = Field(ge=0, le=1_000_000_000)
    cameras: int = Field(ge=0, le=1000)
    free_bytes: int = Field(ge=0)
    settings: DeviceSettings | None = None
    activity: DeviceActivity | None = None
    hardware: DeviceHardware | None = None
