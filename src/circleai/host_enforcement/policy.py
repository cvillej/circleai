"""Shared commit policy validation for hooks and CI (C13)."""

from __future__ import annotations

from dataclasses import dataclass

from circleai.betting.sync import active_pitch_id
from circleai.execution.evidence import extract_trailer_id
from circleai.host_enforcement.hygiene import all_hygiene, is_hygiene_path, is_pure_circleai
from circleai.models.plan import Plan


@dataclass(frozen=True)
class PolicyResult:
    """Outcome of host commit policy validation."""

    ok: bool
    code: str
    message: str


def validate_commit_policy(
    *,
    message: str,
    changed_files: list[str],
    plan: Plan | None,
) -> PolicyResult:
    """Validate a commit against trailer and hygiene policy.

    Rules (SDLC Host enforcement):
    - Pure ``.circleai/`` commits are always allowed.
    - When a trailer is present, it must match the claimed slice (if any).
    - When no trailer is present, intermediate product commits are allowed.
    - When no active bet, non-SOR commits must be hygiene-only.
    """
    if is_pure_circleai(changed_files):
        return PolicyResult(ok=True, code="allowed", message="pure .circleai/ SOR commit")

    trailer_id = extract_trailer_id(message)
    claim = plan.session_claim if plan is not None else None

    if trailer_id is not None:
        if claim is None:
            return PolicyResult(
                ok=False,
                code="trailer_without_claim",
                message=(
                    f"CircleAI-Slice trailer present ({trailer_id}) but no active SessionClaim"
                ),
            )
        if trailer_id != claim.slice_id:
            return PolicyResult(
                ok=False,
                code="wrong_trailer",
                message=(
                    f"CircleAI-Slice trailer {trailer_id} does not match "
                    f"claimed slice {claim.slice_id}"
                ),
            )

    active = active_pitch_id(plan) if plan is not None else None
    if active is None and not all_hygiene(changed_files):
        non_hygiene = [path for path in changed_files if not is_hygiene_path(path)]
        return PolicyResult(
            ok=False,
            code="non_hygiene_no_bet",
            message=(
                "no active bet: product commits must be hygiene-only "
                f"(docs/**, root *.md); rejected: {', '.join(non_hygiene)}"
            ),
        )

    return PolicyResult(ok=True, code="allowed", message="commit allowed by host policy")
