"""Serialization helpers for JSON and markdown SOR artifacts."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel

from circleai.models.adr_doc import AdrDocument
from circleai.models.approval import Approval
from circleai.models.decision import DecisionEntry
from circleai.models.manifest import Manifest
from circleai.models.pitch_doc import PitchDocument
from circleai.models.plan import Plan

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.DOTALL)
_SECTION_RE = re.compile(r"^## (.+?)\s*\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)

_PITCH_SECTIONS = {
    "Problem": "problem",
    "Approach": "approach",
    "Rabbit holes": "rabbit_holes",
    "No-gos": "no_gos",
    "Done-when": "done_when",
}

_ADR_SECTIONS = {
    "Title": "title",
    "Context": "context",
    "Decision": "decision",
    "Consequences": "consequences",
}


def dumps_json(model: BaseModel) -> str:
    return json.dumps(model.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"


def loads_json[T: BaseModel](model_type: type[T], data: str | bytes) -> T:
    payload = json.loads(data)
    return model_type.model_validate(payload)


def dump_manifest(manifest: Manifest) -> str:
    return dumps_json(manifest)


def load_manifest(data: str | bytes) -> Manifest:
    return loads_json(Manifest, data)


def dump_plan(plan: Plan) -> str:
    return dumps_json(plan)


def load_plan(data: str | bytes) -> Plan:
    return loads_json(Plan, data)


def dump_approval(approval: Approval) -> str:
    return dumps_json(approval)


def load_approval(data: str | bytes) -> Approval:
    return loads_json(Approval, data)


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    match = _FRONTMATTER_RE.match(text)
    if not match:
        raise ValueError("markdown document must start with YAML frontmatter delimited by ---")
    frontmatter_raw, body = match.group(1), match.group(2)
    frontmatter = _parse_simple_yaml(frontmatter_raw)
    return frontmatter, body.strip()


def _coerce_scalar(value: str) -> Any:
    if value == "null":
        return None
    if value == "true":
        return True
    if value == "false":
        return False
    if value.startswith('"') and value.endswith('"'):
        return value[1:-1].replace('\\"', '"')
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1]
    if value.isdigit() or (value.startswith("-") and value[1:].isdigit()):
        return int(value)
    return value


def _parse_simple_yaml(raw: str) -> dict[str, Any]:
    """Parse a minimal YAML subset sufficient for CircleAI frontmatter."""
    result: dict[str, Any] = {}
    current_key: str | None = None
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- ") and current_key is not None:
            if result.get(current_key) is None:
                result[current_key] = []
            result[current_key].append(stripped[2:].strip())
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        current_key = key
        if value == "":
            result[key] = None
            continue
        if value == "[]":
            result[key] = []
            continue
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            result[key] = [part.strip() for part in inner.split(",") if part.strip()] if inner else []
            continue
        result[key] = _coerce_scalar(value)
    return result


def _render_simple_yaml(data: dict[str, Any]) -> str:
    lines: list[str] = []
    for key, value in data.items():
        if isinstance(value, list):
            if not value:
                lines.append(f"{key}: []")
                continue
            lines.append(f"{key}:")
            for item in value:
                lines.append(f"  - {item}")
            continue
        if value is None:
            lines.append(f"{key}: null")
            continue
        if isinstance(value, bool):
            lines.append(f"{key}: {'true' if value else 'false'}")
            continue
        if isinstance(value, (int, float)):
            lines.append(f"{key}: {value}")
            continue
        escaped = str(value).replace('"', '\\"')
        lines.append(f'{key}: "{escaped}"')
    return "\n".join(lines)


def _parse_sections(body: str, mapping: dict[str, str]) -> dict[str, str]:
    sections = {field: "" for field in mapping.values()}
    for match in _SECTION_RE.finditer(body + "\n"):
        heading = match.group(1).strip()
        content = match.group(2).strip()
        field = mapping.get(heading)
        if field is not None:
            sections[field] = content
    return sections


def _render_sections(values: dict[str, str], mapping: dict[str, str]) -> str:
    parts: list[str] = []
    for heading, field in mapping.items():
        content = values.get(field, "").strip()
        parts.append(f"## {heading}\n\n{content}\n")
    return "\n".join(parts).rstrip() + "\n"


def dump_pitch_document(doc: PitchDocument) -> str:
    frontmatter = {
        "id": doc.id,
        "state": doc.state.value,
        "queue_position": doc.queue_position,
        "deps": doc.deps,
    }
    body = _render_sections(
        {
            "problem": doc.problem,
            "approach": doc.approach,
            "rabbit_holes": doc.rabbit_holes,
            "no_gos": doc.no_gos,
            "done_when": doc.done_when,
        },
        _PITCH_SECTIONS,
    )
    return f"---\n{_render_simple_yaml(frontmatter)}\n---\n\n{body}"


def load_pitch_document(text: str) -> PitchDocument:
    frontmatter, body = _parse_frontmatter(text)
    sections = _parse_sections(body, _PITCH_SECTIONS)
    return PitchDocument.model_validate(
        {
            "id": frontmatter["id"],
            "state": frontmatter["state"],
            "queue_position": frontmatter["queue_position"],
            "deps": frontmatter.get("deps", []),
            **sections,
        }
    )


def dump_adr_document(doc: AdrDocument) -> str:
    frontmatter = {
        "id": doc.id,
        "status": doc.status.value,
        "supersedes": doc.supersedes,
        "applies_to": doc.applies_to,
    }
    body = _render_sections(
        {
            "title": doc.title,
            "context": doc.context,
            "decision": doc.decision,
            "consequences": doc.consequences,
        },
        _ADR_SECTIONS,
    )
    return f"---\n{_render_simple_yaml(frontmatter)}\n---\n\n{body}"


def load_adr_document(text: str) -> AdrDocument:
    frontmatter, body = _parse_frontmatter(text)
    sections = _parse_sections(body, _ADR_SECTIONS)
    return AdrDocument.model_validate(
        {
            "id": frontmatter["id"],
            "status": frontmatter["status"],
            "supersedes": frontmatter.get("supersedes"),
            "applies_to": frontmatter.get("applies_to", []),
            **sections,
        }
    )


def dump_decision_entry(entry: DecisionEntry) -> str:
    frontmatter = {
        "id": entry.id,
        "event_type": entry.event_type,
        "at": entry.at.isoformat().replace("+00:00", "Z"),
    }
    if entry.payload:
        frontmatter["payload"] = json.dumps(entry.payload, sort_keys=True)
    body = entry.body.strip()
    text = f"---\n{_render_simple_yaml(frontmatter)}\n---\n\n{body}\n"
    return text


def load_decision_entry(text: str) -> DecisionEntry:
    frontmatter, body = _parse_frontmatter(text)
    payload_raw = frontmatter.get("payload")
    payload: dict[str, Any] = {}
    if isinstance(payload_raw, str) and payload_raw:
        payload = json.loads(payload_raw)
    return DecisionEntry.model_validate(
        {
            "id": frontmatter["id"],
            "event_type": frontmatter["event_type"],
            "at": frontmatter["at"],
            "body": body.strip(),
            "payload": payload,
        }
    )
