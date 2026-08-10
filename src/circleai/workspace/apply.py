"""Write returned file bundles into the repo working tree (S09)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from circleai.models.envelopes import SuccessEnvelope
from circleai.models.sync import FileBundleEntry
from circleai.workspace.checksums import sha256_file_content


class ApplyError(ValueError):
    """Raised when a bundle entry fails sha256 verification."""


def apply_file_bundle(
    repo_root: Path,
    file_bundle: list[FileBundleEntry],
) -> list[Path]:
    """Write exact UTF-8 bytes for each bundle entry; verify sha256 before write."""
    written: list[Path] = []
    for entry in file_bundle:
        expected = entry.sha256
        actual = sha256_file_content(entry.content)
        if actual != expected:
            msg = (
                f"Bundle entry sha256 mismatch for {entry.path}: "
                f"expected {expected}, got {actual}"
            )
            raise ApplyError(msg)
        path = repo_root / entry.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry.content, encoding="utf-8")
        written.append(path)
    return written


def apply_envelope_file_bundle(repo_root: Path, envelope: SuccessEnvelope) -> list[Path]:
    """Apply file_bundle from a SuccessEnvelope; no-op when absent."""
    if envelope.file_bundle is None:
        return []
    return apply_file_bundle(repo_root, envelope.file_bundle)


def apply_dict_file_bundle(repo_root: Path, result: dict[str, Any]) -> list[Path]:
    """Apply file_bundle from a serialized MCP/CLI success dict."""
    bundle = result.get("file_bundle")
    if not bundle:
        return []
    entries = [FileBundleEntry.model_validate(entry) for entry in bundle]
    return apply_file_bundle(repo_root, entries)
