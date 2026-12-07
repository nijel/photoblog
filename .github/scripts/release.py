# ruff: noqa: INP001
# Copyright © Michal Čihař <michal@weblate.org>
#
# SPDX-License-Identifier: AGPL-3.0

"""Promote a tested GHCR image and publish its GitHub release."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

if TYPE_CHECKING:
    from collections.abc import Iterable

PLAN_ARTIFACT = "release-plan"
CALVER = re.compile(r"([0-9]{4})\.([1-9]|1[0-2])\.(0|[1-9][0-9]*)")
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
MANIFEST_TYPES = (
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
)


def version_parts(version: str) -> tuple[int, ...]:
    """Parse a calendar version for numeric comparisons."""
    match = CALVER.fullmatch(version)
    return tuple(map(int, match.groups())) if match else ()


def next_version(tags: Iterable[str], now: datetime) -> str:
    """Allocate the next release counter for the given month."""
    period = (now.year, now.month)
    highest = max(
        (parts[2] for tag in tags if (parts := version_parts(tag))[:2] == period),
        default=-1,
    )
    return f"{now.year}.{now.month}.{highest + 1}"


@dataclass(frozen=True)
class ReleasePlan:
    version: str
    source_sha: str
    digest: str

    def __post_init__(self):
        if not (
            CALVER.fullmatch(self.version)
            and SHA.fullmatch(self.source_sha)
            and DIGEST.fullmatch(self.digest)
        ):
            msg = "Invalid release plan version, source SHA, or digest"
            raise ValueError(msg)

    @property
    def git_tag(self) -> str:
        """The version with Git's release tag prefix."""
        return f"v{self.version}"


class API:
    def __init__(self, origin: str, authorization: str, accept: str):
        """Configure authenticated requests to one API origin."""
        self.origin = origin
        self.authorization = authorization
        self.accept = accept

    def request(
        self,
        path: str,
        *,
        method: str = "GET",
        data: bytes | None = None,
        content_type: str | None = None,
    ):
        """Return the response bytes and headers from the configured origin."""
        url = urljoin(self.origin, path)
        if urlsplit(url).netloc != urlsplit(self.origin).netloc or not url.startswith(
            "https://"
        ):
            msg = "Unexpected API URL"
            raise ValueError(msg)
        request = Request(  # noqa: S310
            url,
            method=method,
            data=data,
            headers={"Accept": self.accept, "User-Agent": "photoblog-release"},
        )
        request.add_unredirected_header("Authorization", self.authorization)
        if content_type:
            request.add_header("Content-Type", content_type)
        with urlopen(request, timeout=30) as response:  # noqa: S310
            return response.read(), response.headers

    def get(self, path: str, *, missing_ok: bool = False):
        """Read a JSON resource, allowing a missing resource when requested."""
        try:
            body, _ = self.request(path)
        except HTTPError as error:
            if missing_ok and error.code == HTTPStatus.NOT_FOUND:
                return None
            raise
        return json.loads(body)

    def post(self, path: str, **fields):
        """Create a resource from JSON fields and return the response data."""
        body, _ = self.request(
            path,
            method="POST",
            data=json.dumps(fields).encode(),
            content_type="application/json",
        )
        return json.loads(body)

    def pages(self, path: str):
        """Yield JSON results across all pages."""
        while path:
            body, headers = self.request(path)
            yield json.loads(body)
            next_link = re.search(r'<([^>]+)>;\s*rel="next"', headers.get("Link", ""))
            path = (
                urljoin(urljoin(self.origin, path), next_link[1]) if next_link else ""
            )


@dataclass(frozen=True)
class Manifest:
    body: bytes
    content_type: str

    @property
    def digest(self) -> str:
        """The SHA-256 digest of the original manifest bytes."""
        return f"sha256:{hashlib.sha256(self.body).hexdigest()}"


class Registry:
    def __init__(self, repository: str, api: API):
        """Bind registry operations to one image repository."""
        self.repository = repository.lower()
        self.image = f"ghcr.io/{self.repository}"
        self.api = api

    @classmethod
    def connect(cls, repository: str, *, write: bool):
        """Exchange the workflow token for scoped GHCR access."""
        credentials = f"{os.environ['GITHUB_ACTOR']}:{os.environ['GH_TOKEN']}"
        authorization = f"Basic {base64.b64encode(credentials.encode()).decode()}"
        access = "pull,push" if write else "pull"
        query = urlencode(
            {"service": "ghcr.io", "scope": f"repository:{repository.lower()}:{access}"}
        )
        token = API("https://ghcr.io", authorization, "application/json").get(
            f"/token?{query}"
        )["token"]
        return cls(
            repository,
            API("https://ghcr.io", f"Bearer {token}", ", ".join(MANIFEST_TYPES)),
        )

    def tags(self):
        """Yield the existing image tags."""
        for page in self.api.pages(f"/v2/{self.repository}/tags/list?n=100"):
            yield from page["tags"] or []

    def manifest(self, reference: str) -> Manifest | None:
        """Fetch and verify a manifest by tag or digest."""
        try:
            body, headers = self.api.request(
                f"/v2/{self.repository}/manifests/{reference}"
            )
        except HTTPError as error:
            if error.code == HTTPStatus.NOT_FOUND:
                return None
            raise
        manifest = Manifest(body, headers.get_content_type())
        if (
            manifest.content_type not in MANIFEST_TYPES
            or manifest.digest != headers.get("Docker-Content-Digest")
        ):
            msg = f"GHCR returned an invalid manifest for {reference}"
            raise ValueError(msg)
        return manifest

    def promote(self, tag: str, manifest: Manifest):
        """Associate a tag with an existing manifest and verify the result."""
        existing = self.manifest(tag)
        if existing and existing.digest == manifest.digest:
            return
        if existing and tag != "latest":
            msg = f"GHCR tag {tag} already points to {existing.digest}"
            raise ValueError(msg)
        self.api.request(
            f"/v2/{self.repository}/manifests/{tag}",
            method="PUT",
            data=manifest.body,
            content_type=manifest.content_type,
        )
        published = self.manifest(tag)
        if not published or published.digest != manifest.digest:
            msg = f"GHCR tag {tag} does not resolve to {manifest.digest}"
            raise ValueError(msg)


def existing_plan_artifact(github: API, repo: str, run_id: str) -> str:
    """Return the ID of the saved plan for this workflow run, if present."""
    result = github.get(f"{repo}/actions/runs/{run_id}/artifacts?name={PLAN_ARTIFACT}")
    if result["total_count"] == 0:
        return ""
    artifacts = result["artifacts"]
    if result["total_count"] != 1 or len(artifacts) != 1 or artifacts[0]["expired"]:
        msg = "Expected one unexpired release plan artifact for this run"
        raise ValueError(msg)
    return str(artifacts[0]["id"])


def has_successful_publish(github: API, repo: str, source_sha: str) -> bool:
    """Check that the exact master push passed tests and published its image."""
    query = urlencode({"branch": "master", "event": "push", "head_sha": source_sha})
    for page in github.pages(f"{repo}/actions/workflows/test.yml/runs?{query}"):
        for run in page["workflow_runs"]:
            if (
                run["conclusion"] != "success"
                or run["head_sha"] != source_sha
                or run["head_branch"] != "master"
                or run["event"] != "push"
            ):
                continue
            attempt = f"{run['id']}/attempts/{run['run_attempt']}"
            if any(
                job["name"] == "publish" and job["conclusion"] == "success"
                for jobs in github.pages(
                    f"{repo}/actions/runs/{attempt}/jobs?per_page=100"
                )
                for job in jobs["jobs"]
            ):
                return True
    return False


def prepare(github: API, repo: str, run_id: str, source_sha: str) -> ReleasePlan:
    """Select and record the next version for a commit published by CI."""
    if not SHA.fullmatch(source_sha):
        msg = "Invalid release source commit"
        raise ValueError(msg)
    if not has_successful_publish(github, repo, source_sha):
        msg = f"Wait for CI to publish the tested image for {source_sha}, then rerun."
        raise ValueError(msg)
    registry = Registry.connect(repo.removeprefix("/repos/"), write=False)
    manifest = registry.manifest(f"sha-{source_sha}")
    if not manifest:
        msg = f"The tested SHA image for {source_sha} is missing from GHCR"
        raise ValueError(msg)
    run = github.get(f"{repo}/actions/runs/{run_id}")
    now = datetime.fromisoformat(run["created_at"]).astimezone(UTC)
    git_versions = (
        ref["ref"].removeprefix("refs/tags/v")
        for page in github.pages(
            f"{repo}/git/matching-refs/tags/v{now.year}.{now.month}."
        )
        for ref in page
    )
    return ReleasePlan(
        next_version([*git_versions, *registry.tags()], now),
        source_sha,
        manifest.digest,
    )


def _verify_tag(github: API, repo: str, plan: ReleasePlan, ref, message: str):
    target = ref["object"]
    if target["type"] == "tag":
        tag = github.get(f"{repo}/git/tags/{target['sha']}")
        if (
            tag["tag"] == plan.git_tag
            and tag["object"]["type"] == "commit"
            and tag["object"]["sha"] == plan.source_sha
            and tag["message"].rstrip() == message
        ):
            return
    msg = f"Git tag {plan.git_tag} already exists with different release metadata"
    raise ValueError(msg)


def publish_release(github: API, registry: Registry, repo: str, plan: ReleasePlan):
    """Publish the planned manifest, Git tag, and GitHub release."""
    manifest = registry.manifest(plan.digest)
    if not manifest or manifest.digest != plan.digest:
        msg = f"The planned GHCR image {plan.digest} is unavailable"
        raise ValueError(msg)

    ref = f"tags/{plan.git_tag}"
    image = f"{registry.image}@{plan.digest}"
    tag_message = f"Release {plan.git_tag}\n\nImage: {image}"
    release_body = f"Source commit: `{plan.source_sha}`\n\nContainer: `{image}`"
    existing_tag = github.get(f"{repo}/git/ref/{ref}", missing_ok=True)
    if existing_tag:
        _verify_tag(github, repo, plan, existing_tag, tag_message)
    release = github.get(f"{repo}/releases/tags/{plan.git_tag}", missing_ok=True)
    if release and (
        release["draft"]
        or release["prerelease"]
        or not (release["body"] or "").startswith(release_body)
    ):
        msg = f"The GitHub release for {plan.git_tag} has different release metadata"
        raise ValueError(msg)

    registry.promote(plan.version, manifest)
    if not existing_tag:
        tag = github.post(
            f"{repo}/git/tags",
            tag=plan.git_tag,
            message=tag_message,
            object=plan.source_sha,
            type="commit",
            tagger={
                "name": "github-actions[bot]",
                "email": "41898282+github-actions[bot]@users.noreply.github.com",
                "date": datetime.now(UTC).isoformat(),
            },
        )
        github.post(f"{repo}/git/refs", ref=f"refs/{ref}", sha=tag["sha"])

    version = version_parts(plan.version)
    is_latest = not any(
        release["tag_name"].startswith("v")
        and version_parts(release["tag_name"][1:]) > version
        for page in github.pages(f"{repo}/releases?per_page=100")
        for release in page
        if not release["draft"] and not release["prerelease"]
    )
    if not release:
        release = github.post(
            f"{repo}/releases",
            tag_name=plan.git_tag,
            name=plan.git_tag,
            body=release_body,
            generate_release_notes=True,
            make_latest="true" if is_latest else "false",
        )
    if is_latest:
        registry.promote("latest", manifest)
    return release["html_url"], is_latest


def main(command: str, plan_path: str = ""):
    """Run a release workflow step using its GitHub Actions environment."""
    repository = os.environ["GITHUB_REPOSITORY"]
    token = os.environ["GH_TOKEN"]
    github = API(
        "https://api.github.com", f"Bearer {token}", "application/vnd.github+json"
    )
    repo = f"/repos/{repository}"
    run_id = os.environ["GITHUB_RUN_ID"]
    if command == "find-plan":
        artifact_id = existing_plan_artifact(github, repo, run_id)
        sys.stdout.write(f"artifact_id={artifact_id}\n")
        return

    source_sha = os.environ["GITHUB_SHA"]
    path = Path(plan_path)
    if command == "prepare":
        plan = prepare(github, repo, run_id, source_sha)
        path.write_text(json.dumps(asdict(plan)), encoding="utf-8")
        sys.stdout.write(
            f"Selected {plan.git_tag} for {plan.source_sha} ({plan.digest})\n"
        )
    elif command == "publish":
        plan = ReleasePlan(**json.loads(path.read_text(encoding="utf-8")))
        if plan.source_sha != source_sha:
            msg = "The release plan targets a different commit"
            raise ValueError(msg)
        registry = Registry.connect(repository, write=True)
        release_url, is_latest = publish_release(github, registry, repo, plan)
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open(
            "a", encoding="utf-8"
        ) as summary:
            print(f"## [{plan.git_tag}]({release_url})\n", file=summary)
            print(f"- Source commit: `{plan.source_sha}`", file=summary)
            print(f"- Versioned image: `{registry.image}:{plan.version}`", file=summary)
            print(f"- Image digest: `{registry.image}@{plan.digest}`", file=summary)
            if is_latest:
                print(f"- Latest image: `{registry.image}:latest`", file=summary)
    else:
        msg = f"Unknown release command: {command}"
        raise ValueError(msg)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except HTTPError as error:
        sys.exit(f"{error.url}: {error}")
    except (ValueError, URLError) as error:
        sys.exit(str(error))
