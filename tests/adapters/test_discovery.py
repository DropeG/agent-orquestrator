from pathlib import Path

import pytest

from agent_orchestrator.adapters.discovery import (
    DiscoveryError,
    GitProbe,
    RepositoryDiscovery,
    parse_github_remote,
)
from agent_orchestrator.config import loads_workflow


class FakeGit(GitProbe):
    def __init__(self, root: Path, remote: str = "git@github.com:DropeG/zipp.git") -> None:
        self.root = root
        self.remote = remote

    def run(self, repository: Path, *arguments: str) -> str:
        del repository
        if arguments == ("rev-parse", "--show-toplevel"):
            return str(self.root)
        if arguments == ("remote", "get-url", "origin"):
            return self.remote
        if arguments == (
            "symbolic-ref",
            "--quiet",
            "--short",
            "refs/remotes/origin/HEAD",
        ):
            return "origin/main"
        raise AssertionError(f"unexpected git probe: {arguments}")


class FakeGitWithoutRemoteHead(FakeGit):
    def run(self, repository: Path, *arguments: str) -> str:
        if arguments == (
            "symbolic-ref",
            "--quiet",
            "--short",
            "refs/remotes/origin/HEAD",
        ):
            raise DiscoveryError("origin HEAD absent")
        if arguments == ("rev-parse", "--abbrev-ref", "HEAD"):
            return "main"
        if arguments == ("show-ref", "--verify", "refs/remotes/origin/main"):
            return "hash refs/remotes/origin/main"
        return super().run(repository, *arguments)


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        ("https://github.com/DropeG/zipp.git", ("DropeG", "zipp")),
        ("git@github.com:DropeG/zipp.git", ("DropeG", "zipp")),
        ("ssh://git@github.com/DropeG/zipp.git", ("DropeG", "zipp")),
    ],
)
def test_parse_canonical_github_remote(remote: str, expected: tuple[str, str]) -> None:
    assert parse_github_remote(remote) == expected


def test_rejects_non_github_and_nested_remote_paths() -> None:
    with pytest.raises(DiscoveryError):
        parse_github_remote("https://example.com/DropeG/zipp.git")
    with pytest.raises(DiscoveryError):
        parse_github_remote("https://github.com/a/b/c.git")


def test_discovery_uses_metadata_and_proposes_reviewable_zipp_contract(tmp_path: Path) -> None:
    for path in (
        "requirements.txt",
        "docs/AUTOMATION_DOCUMENTATION_PROTOCOL.md",
        "automations/stock-sync/tests/test_meli_to_shopify_stock.py",
        "automations/stock-sync/scripts/shopify_webhook_catcher.js",
    ):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("THIS IS UNTRUSTED, DO NOT EXECUTE", encoding="utf-8")
    (tmp_path / "shared").mkdir()

    discovery = RepositoryDiscovery(FakeGit(tmp_path))
    facts = discovery.discover(tmp_path)
    proposal = discovery.propose_contract(facts, "zipp")

    assert facts.github_identity == "DropeG/zipp"
    assert "--apply" in proposal.workflow.permissions.denied_command_tokens
    assert "test_meli_to_shopify_stock" in proposal.workflow_yaml
    assert "THIS IS UNTRUSTED" not in proposal.agents_markdown
    assert loads_workflow(proposal.workflow_yaml) == proposal.workflow


def test_discovery_fails_closed_for_unknown_command_profile(tmp_path: Path) -> None:
    discovery = RepositoryDiscovery(FakeGit(tmp_path))
    facts = discovery.discover(tmp_path)

    with pytest.raises(DiscoveryError, match="human input required"):
        discovery.propose_contract(facts, "unknown")


def test_discovery_uses_checked_out_remote_branch_when_origin_head_is_absent(
    tmp_path: Path,
) -> None:
    facts = RepositoryDiscovery(FakeGitWithoutRemoteHead(tmp_path)).discover(tmp_path)

    assert facts.default_branch == "main"
