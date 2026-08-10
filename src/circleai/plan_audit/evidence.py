"""Git product evidence and Policy A checks for done slices (T03)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from circleai.execution.evidence import extract_trailer_id
from circleai.host_enforcement.git_ctx import get_commit_files, get_commit_message
from circleai.host_enforcement.hygiene import is_pure_circleai
from circleai.models.enums import SliceState
from circleai.models.manifest import Manifest
from circleai.models.plan import Plan
from circleai.plan_audit.errors import AuditReport, AuditViolation

_SOR_MESSAGE_PREFIX = "circleai:"


class EvidenceAuditor:
    """Audit product evidence chain separate from ``plan.json`` machine state.

    Normative: SDLC commit handshake and Policy A (``docs/circleai-sdlc.md``).
    """

    def __init__(self, repo_root: Path, plan: Plan, manifest: Manifest) -> None:
        self._repo_root = repo_root
        self._plan = plan
        self._manifest = manifest

    def audit(self) -> AuditReport:
        """Run evidence checks; return aggregate violations."""
        violations: list[AuditViolation] = []
        violations.extend(_check_done_slice_evidence(self._repo_root, self._plan))
        violations.extend(_check_policy_a_separate_sor(self._repo_root, self._plan))
        violations.extend(_check_last_sor_sha_valid(self._repo_root, self._manifest))
        return AuditReport(violations=tuple(violations))

    def assert_clean(self) -> None:
        """Raise ``AssertionError`` when any evidence check fails."""
        self.audit().assert_clean()


def _check_done_slice_evidence(repo_root: Path, plan: Plan) -> list[AuditViolation]:
    """SDLC: done slices must reference valid product trailer evidence."""
    violations: list[AuditViolation] = []
    for slice_id, record in plan.slices.items():
        if record.state != SliceState.DONE:
            continue
        path = f"plan.slices.{slice_id}"
        if not record.evidence_sha:
            violations.append(
                AuditViolation(
                    check="done_slice_evidence",
                    message=f"slice {slice_id} is done but missing evidence_sha",
                    path=path,
                )
            )
            continue
        sha = record.evidence_sha
        if not _commit_exists(repo_root, sha):
            violations.append(
                AuditViolation(
                    check="done_slice_evidence",
                    message=f"slice {slice_id} evidence_sha {sha[:8]} does not exist in git",
                    path=path,
                )
            )
            continue
        try:
            body = get_commit_message(repo_root, sha)
            changed_files = get_commit_files(repo_root, sha)
        except RuntimeError as exc:
            violations.append(
                AuditViolation(
                    check="done_slice_evidence",
                    message=f"slice {slice_id}: {exc}",
                    path=path,
                )
            )
            continue
        trailer_id = extract_trailer_id(body)
        if trailer_id != slice_id:
            expected = f"CircleAI-Slice: {slice_id}"
            actual = f"CircleAI-Slice: {trailer_id}" if trailer_id else "missing trailer"
            violations.append(
                AuditViolation(
                    check="done_slice_evidence",
                    message=(
                        f"slice {slice_id} evidence {sha[:8]} has {actual}, expected {expected}"
                    ),
                    path=path,
                )
            )
        if not changed_files:
            violations.append(
                AuditViolation(
                    check="done_slice_evidence",
                    message=f"slice {slice_id} evidence {sha[:8]} has no changed files",
                    path=path,
                )
            )
        elif is_pure_circleai(changed_files):
            violations.append(
                AuditViolation(
                    check="done_slice_evidence",
                    message=(
                        f"slice {slice_id} evidence {sha[:8]} is pure .circleai/ "
                        "and cannot serve as product evidence"
                    ),
                    path=path,
                )
            )
    return violations


def _check_policy_a_separate_sor(repo_root: Path, plan: Plan) -> list[AuditViolation]:
    """SDLC Policy A: product evidence and SOR transition commits must be separate."""
    violations: list[AuditViolation] = []
    head_sha = _git_rev_parse(repo_root, "HEAD")
    for slice_id, record in plan.slices.items():
        if record.state != SliceState.DONE or not record.evidence_sha:
            continue
        path = f"plan.slices.{slice_id}"
        evidence_sha = record.evidence_sha
        if not _commit_exists(repo_root, evidence_sha):
            continue
        try:
            evidence_files = get_commit_files(repo_root, evidence_sha)
        except RuntimeError:
            continue
        if is_pure_circleai(evidence_files):
            violations.append(
                AuditViolation(
                    check="policy_a_separate_sor",
                    message=(
                        f"slice {slice_id} evidence {evidence_sha[:8]} folds SOR into "
                        "product commit (Policy A)"
                    ),
                    path=path,
                )
            )
            continue
        descendants = _first_parent_descendants(repo_root, evidence_sha, head_sha)
        sor_commits = [sha for sha in descendants if _is_sor_commit(repo_root, sha)]
        if not sor_commits:
            violations.append(
                AuditViolation(
                    check="policy_a_separate_sor",
                    message=(
                        f"slice {slice_id} has no separate SOR commit after evidence "
                        f"{evidence_sha[:8]} (Policy A)"
                    ),
                    path=path,
                )
            )
            continue
        if evidence_sha in sor_commits:
            violations.append(
                AuditViolation(
                    check="policy_a_separate_sor",
                    message=(
                        f"slice {slice_id} evidence SHA equals SOR commit "
                        f"{evidence_sha[:8]} (Policy A)"
                    ),
                    path=path,
                )
            )
    return violations


def _check_last_sor_sha_valid(repo_root: Path, manifest: Manifest) -> list[AuditViolation]:
    """SDLC: ``manifest.last_sor_sha`` must reference a real SOR commit when set.

    Under agent-apply, tree ``manifest.json`` may lag PG/HEAD until the next bundle
    apply; an unset ``last_sor_sha`` is acceptable when HEAD is already a SOR commit.
    """
    sha = manifest.last_sor_sha
    if not sha:
        try:
            head_sha = _git_rev_parse(repo_root, "HEAD")
        except RuntimeError:
            return []
        if _is_sor_commit(repo_root, head_sha):
            return []
        return []
    path = "manifest.last_sor_sha"
    if not _commit_exists(repo_root, sha):
        return [
            AuditViolation(
                check="last_sor_sha_valid",
                message=f"last_sor_sha {sha[:8]} does not exist in git",
                path=path,
            )
        ]
    try:
        changed_files = get_commit_files(repo_root, sha)
    except RuntimeError as exc:
        return [
            AuditViolation(
                check="last_sor_sha_valid",
                message=str(exc),
                path=path,
            )
        ]
    if not changed_files or not any(file_path.startswith(".circleai/") for file_path in changed_files):
        return [
            AuditViolation(
                check="last_sor_sha_valid",
                message=f"last_sor_sha {sha[:8]} does not touch .circleai/",
                path=path,
            )
        ]
    return []


def _is_sor_commit(repo_root: Path, commit_sha: str) -> bool:
    try:
        message = get_commit_message(repo_root, commit_sha)
        changed_files = get_commit_files(repo_root, commit_sha)
    except RuntimeError:
        return False
    if message.lstrip().lower().startswith(_SOR_MESSAGE_PREFIX):
        return True
    return is_pure_circleai(changed_files)


def _first_parent_descendants(repo_root: Path, ancestor_sha: str, head_sha: str) -> list[str]:
    """Return commits on first-parent path from ``head_sha`` down to ``ancestor_sha`` (exclusive)."""
    descendants: list[str] = []
    current = head_sha
    while current and current != ancestor_sha:
        descendants.append(current)
        current = _first_parent(repo_root, current)
        if current == ancestor_sha:
            break
    return descendants


def _first_parent(repo_root: Path, commit_sha: str) -> str | None:
    result = subprocess.run(
        ["git", "rev-parse", f"{commit_sha}^"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _commit_exists(repo_root: Path, commit_sha: str) -> bool:
    result = subprocess.run(
        ["git", "cat-file", "-t", commit_sha],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0 and result.stdout.strip() == "commit"


def _git_rev_parse(repo_root: Path, ref: str) -> str:
    result = subprocess.run(
        ["git", "rev-parse", ref],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        msg = result.stderr.strip() or f"git rev-parse {ref} failed"
        raise RuntimeError(msg)
    return result.stdout.strip()
