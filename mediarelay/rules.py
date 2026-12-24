from dataclasses import dataclass
from datetime import date, datetime
from pathlib import PurePosixPath

from .connectors import remote_path


@dataclass(frozen=True)
class Decision:
    destination: str
    action: str
    target: str | None
    priority: int
    error: str | None = None


def matches(conditions, asset, extension, imported):
    metadata = asset.get("metadata", {})
    captured = metadata.get("capture_date")
    capture = date.fromisoformat(captured) if captured else None
    return (
        (not conditions.extensions or extension in conditions.extensions)
        and (not conditions.sources or asset["source"] in conditions.sources)
        and (not conditions.devices or asset["device_id"] in conditions.devices)
        and (
            not conditions.camera_models
            or metadata.get("camera_model") in conditions.camera_models
        )
        and (conditions.min_bytes is None or asset["size"] >= conditions.min_bytes)
        and (conditions.max_bytes is None or asset["size"] <= conditions.max_bytes)
        and (conditions.imported_from is None or imported >= conditions.imported_from)
        and (
            conditions.imported_before is None or imported < conditions.imported_before
        )
        and (
            conditions.captured_from is None
            or (capture is not None and capture >= conditions.captured_from)
        )
        and (
            conditions.captured_before is None
            or (capture is not None and capture < conditions.captured_before)
        )
    )


def decisions(rules, asset):
    extension = PurePosixPath(asset["name"]).suffix[1:].lower()
    imported = datetime.fromisoformat(asset["imported_at"])
    selected = set()
    for rule in sorted(rules, key=lambda rule: -rule.priority):
        if not rule.enabled or rule.destination in selected:
            continue
        if rule.extensions and extension not in rule.extensions:
            continue
        if rule.sources and asset["source"] not in rule.sources:
            continue
        if rule.any_of and not any(
            matches(group, asset, extension, imported) for group in rule.any_of
        ):
            continue
        selected.add(rule.destination)
        if rule.action == "ignore":
            yield Decision(rule.destination, rule.action, None, rule.priority)
            continue
        try:
            target = remote_path(rule.path, asset)
        except ValueError:
            yield Decision(
                rule.destination,
                rule.action,
                None,
                rule.priority,
                "invalid_destination_path",
            )
        else:
            yield Decision(rule.destination, rule.action, target, rule.priority)
