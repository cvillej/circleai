"""GitSorAdapter — load and verify ``.circleai/`` via real git (read-only in production)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from circleai.config import CircleAISettings, get_settings
from circleai.logging.otel import start_span
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.git_sor.errors import MergeConflictDetected, NotAGitRepo
from circleai.git_sor.paths import (
    adrs_dir,
    approvals_dir,
    circleai_root,
    decisions_dir,
    manifest_path,
    pitches_dir,
    plan_path,
)
from circleai.models.adr_doc import AdrDocument
from circleai.models.approval import Approval
from circleai.models.decision import DecisionEntry
from circleai.models.pitch_doc import PitchDocument
from circleai.models.serde import (
    load_adr_document,
    load_approval,
    load_decision_entry,
    load_manifest,
    load_pitch_document,
    load_plan,
)

_CONFLICT_MARKERS = ("<<<<<<<", "=======", ">>>>>>>")


class GitSorAdapter:
    """Load CircleAI RepoPlan artifacts under ``.circleai/``."""

    def __init__(
        self,
        repo_root: Path | None = None,
        *,
        settings: CircleAISettings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._root = self._resolve_root(repo_root)

    @property
    def root(self) -> Path:
        return self._root

    def load(self) -> RepoPlanBundle:
        """Load RepoPlan from the working tree, or return empty plan if absent."""
        with start_span("circleai.git.load"):
            circleai = circleai_root(self._root)
            if not circleai.is_dir():
                return RepoPlanBundle.empty()

            if self.has_circleai_merge_conflict():
                msg = "merge conflict markers detected under .circleai/"
                raise MergeConflictDetected(msg)

            manifest = load_manifest(manifest_path(self._root).read_text(encoding="utf-8"))
            plan = load_plan(plan_path(self._root).read_text(encoding="utf-8"))

            pitches: dict[str, PitchDocument] = {}
            if pitches_dir(self._root).is_dir():
                for path in sorted(pitches_dir(self._root).glob("*.md")):
                    doc = load_pitch_document(path.read_text(encoding="utf-8"))
                    pitches[doc.id] = doc

            approvals: dict[str, Approval] = {}
            if approvals_dir(self._root).is_dir():
                for path in sorted(approvals_dir(self._root).glob("*.json")):
                    approval = load_approval(path.read_text(encoding="utf-8"))
                    approvals[approval.id] = approval

            adrs: dict[str, AdrDocument] = {}
            if adrs_dir(self._root).is_dir():
                for path in sorted(adrs_dir(self._root).glob("*.md")):
                    doc = load_adr_document(path.read_text(encoding="utf-8"))
                    adrs[doc.id] = doc

            decisions: dict[str, DecisionEntry] = {}
            if decisions_dir(self._root).is_dir():
                for path in sorted(decisions_dir(self._root).glob("*.md")):
                    entry = load_decision_entry(path.read_text(encoding="utf-8"))
                    decisions[entry.id] = entry

            return RepoPlanBundle(
                manifest=manifest,
                plan=plan,
                pitches=pitches,
                approvals=approvals,
                adrs=adrs,
                decisions=decisions,
            )

    def has_circleai_merge_conflict(self) -> bool:
        """Return True if standard merge conflict markers exist under ``.circleai/``."""
        circleai = circleai_root(self._root)
        if not circleai.is_dir():
            return False
        for path in circleai.rglob("*"):
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if any(marker in text for marker in _CONFLICT_MARKERS):
                return True
        return False

    def unpushed_commit_shas(self, *, max_count: int = 1000) -> list[str]:
        """Return local commit SHAs not on upstream (Policy B advisory). Never fetches."""
        upstream = self._run_git(["rev-parse", "--abbrev-ref", "@{upstream}"])
        if upstream.returncode != 0 or not upstream.stdout.strip():
            return []

        result = self._run_git(
            ["rev-list", f"--max-count={max_count}", "@{upstream}..HEAD"],
        )
        if result.returncode != 0:
            return []
        return [line for line in result.stdout.splitlines() if line.strip()]

    def _resolve_root(self, repo_root: Path | None) -> Path:
        if repo_root is not None:
            candidate = repo_root.resolve()
        elif self._settings.repo_root is not None:
            candidate = self._settings.repo_root.resolve()
        else:
            return self._git_toplevel(Path.cwd())

        result = self._run_git(["rev-parse", "--show-toplevel"], cwd=candidate)
        if result.returncode != 0:
            msg = f"not a git repository: {candidate}"
            raise NotAGitRepo(msg)
        return Path(result.stdout.strip()).resolve()

    def _git_toplevel(self, start: Path) -> Path:
        result = self._run_git(["rev-parse", "--show-toplevel"], cwd=start)
        if result.returncode != 0:
            msg = f"not a git repository: {start}"
            raise NotAGitRepo(msg)
        return Path(result.stdout.strip()).resolve()

    def _run_git(
        self,
        args: list[str],
        *,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self._root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
