"""GitSorAdapter — load/store ``.circleai/`` via real git."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

from circleai.config import CircleAISettings, get_settings
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.git_sor.errors import MergeConflictDetected, NotAGitRepo, SorCommitError
from circleai.git_sor.paths import (
    approval_path,
    approvals_dir,
    adr_path,
    adrs_dir,
    circleai_root,
    decision_filename,
    decision_path,
    decisions_dir,
    manifest_path,
    pitch_path,
    pitches_dir,
    plan_path,
    relative_circleai_path,
)
from circleai.models.adr_doc import AdrDocument
from circleai.models.approval import Approval
from circleai.models.decision import DecisionEntry
from circleai.models.manifest import ManifestIndexes
from circleai.models.pitch_doc import PitchDocument
from circleai.models.serde import (
    dump_adr_document,
    dump_approval,
    dump_decision_entry,
    dump_manifest,
    dump_pitch_document,
    dump_plan,
    load_adr_document,
    load_approval,
    load_decision_entry,
    load_manifest,
    load_pitch_document,
    load_plan,
)

_CONFLICT_MARKERS = ("<<<<<<<", "=======", ">>>>>>>")


class GitSorAdapter:
    """Load and store CircleAI RepoPlan artifacts under ``.circleai/``."""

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

    def write_working_tree(self, bundle: RepoPlanBundle) -> None:
        """Write bundle artifacts under ``.circleai/`` and refresh content hashes."""
        circleai = circleai_root(self._root)
        circleai.mkdir(parents=True, exist_ok=True)
        pitches_dir(self._root).mkdir(parents=True, exist_ok=True)
        approvals_dir(self._root).mkdir(parents=True, exist_ok=True)
        adrs_dir(self._root).mkdir(parents=True, exist_ok=True)
        decisions_dir(self._root).mkdir(parents=True, exist_ok=True)

        written_paths: list[Path] = []

        plan_file = plan_path(self._root)
        plan_file.write_text(dump_plan(bundle.plan), encoding="utf-8")
        written_paths.append(plan_file)

        for pitch_id, doc in sorted(bundle.pitches.items()):
            path = pitch_path(self._root, pitch_id)
            path.write_text(dump_pitch_document(doc), encoding="utf-8")
            written_paths.append(path)

        for approval_id, approval in sorted(bundle.approvals.items()):
            path = approval_path(self._root, approval_id)
            path.write_text(dump_approval(approval), encoding="utf-8")
            written_paths.append(path)

        for adr_id, doc in sorted(bundle.adrs.items()):
            path = adr_path(self._root, adr_id)
            path.write_text(dump_adr_document(doc), encoding="utf-8")
            written_paths.append(path)

        for entry_id, entry in sorted(bundle.decisions.items()):
            filename = decision_filename(entry_id, entry.at)
            path = decision_path(self._root, filename)
            path.write_text(dump_decision_entry(entry), encoding="utf-8")
            written_paths.append(path)

        content_hashes = {
            relative_circleai_path(path, self._root): _sha256_file(path)
            for path in written_paths
        }

        bundle.manifest.content_hashes = content_hashes
        bundle.manifest.indexes = ManifestIndexes(
            pitch_ids=sorted(bundle.pitches.keys()),
            approval_ids=sorted(bundle.approvals.keys()),
            adr_ids=sorted(bundle.adrs.keys()),
            decision_ids=sorted(bundle.decisions.keys()),
        )

        manifest_file = manifest_path(self._root)
        manifest_file.write_text(dump_manifest(bundle.manifest), encoding="utf-8")

    def sor_commit(self, *, action: str, revision: int) -> str:
        """Stage ``.circleai/`` changes and create one SOR commit. Returns HEAD SHA."""
        message = f"circleai: {action} [{revision}]"
        env = os.environ.copy()
        env["GIT_COMMITTER_NAME"] = self._settings.git_committer_name
        env["GIT_COMMITTER_EMAIL"] = self._settings.git_committer_email
        env["GIT_AUTHOR_NAME"] = self._settings.git_committer_name
        env["GIT_AUTHOR_EMAIL"] = self._settings.git_committer_email

        add_result = self._run_git(["add", "--", ".circleai"], env=env)
        if add_result.returncode != 0:
            raise SorCommitError(
                "git add failed for .circleai/",
                stderr=add_result.stderr,
            )

        commit_result = self._run_git(["commit", "-m", message], env=env)
        if commit_result.returncode != 0:
            raise SorCommitError(
                "git commit failed for SOR transition",
                stderr=commit_result.stderr,
            )

        sha_result = self._run_git(["rev-parse", "HEAD"], env=env)
        if sha_result.returncode != 0:
            raise SorCommitError(
                "git rev-parse HEAD failed after SOR commit",
                stderr=sha_result.stderr,
            )
        return sha_result.stdout.strip()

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


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()
