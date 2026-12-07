# ruff: noqa: INP001
# Copyright © Michal Čihař <michal@weblate.org>
#
# SPDX-License-Identifier: AGPL-3.0

import unittest
from datetime import UTC, datetime
from email.message import Message
from http import HTTPStatus
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError

from release import (
    MANIFEST_TYPES,
    Manifest,
    Registry,
    ReleasePlan,
    existing_plan_artifact,
    has_successful_publish,
    next_version,
    prepare,
    publish_release,
)

REPO = "/repos/nijel/photoblog"
SOURCE = "a" * 40
MANIFEST = Manifest(b'{"schemaVersion":2}', MANIFEST_TYPES[0])
DIGEST = MANIFEST.digest
PLAN = ReleasePlan("2026.12.3", SOURCE, DIGEST)
IMAGE = f"ghcr.io/nijel/photoblog@{DIGEST}"
PUBLISH_JOB = {"name": "publish", "conclusion": "success"}
WORKFLOW_RUNS = (
    f"{REPO}/actions/workflows/test.yml/runs?branch=master&event=push&head_sha={SOURCE}"
)
ATTEMPT_JOBS = f"{REPO}/actions/runs/23/attempts/2/jobs?per_page=100"
CI_RUN = {
    "id": 23,
    "run_attempt": 2,
    "head_sha": SOURCE,
    "head_branch": "master",
    "event": "push",
    "conclusion": "success",
}


class PrepareTests(unittest.TestCase):
    def setUp(self):
        """Mock release discovery and the read-only registry connection."""
        self.github = Mock()
        self.registry = Mock()
        self.connect = self.enterContext(
            patch.object(Registry, "connect", return_value=self.registry)
        )

    def test_first_release_and_month_rollover(self):
        """Start each month at zero and ignore tags outside the version format."""
        tags = ["2026.11.99", "2026.12.01", "2026.12.2-dev", "latest"]
        self.assertEqual(
            next_version(tags, datetime(2026, 12, 1, tzinfo=UTC)), "2026.12.0"
        )
        self.assertEqual(
            next_version(tags, datetime(2027, 1, 1, tzinfo=UTC)), "2027.1.0"
        )

    def test_prepare_uses_trigger_month_and_existing_git_and_image_tags(self):
        """Count versions in both namespaces using the original UTC run date."""
        self.github.get.return_value = {"created_at": "2027-01-01T00:59:59+01:00"}
        self.github.pages.side_effect = [
            [{"workflow_runs": [CI_RUN]}],
            [{"jobs": [PUBLISH_JOB]}],
            [
                [{"ref": "refs/tags/v2026.12.2"}],
                [{"ref": "refs/tags/v2026.12.10"}],
            ],
        ]
        self.registry.manifest.return_value = MANIFEST
        self.registry.tags.return_value = ["2026.12.12", "sha-example", "latest"]

        plan = prepare(self.github, REPO, "20", SOURCE)

        self.assertEqual(plan, ReleasePlan("2026.12.13", SOURCE, DIGEST))
        self.github.get.assert_called_once_with(f"{REPO}/actions/runs/20")
        self.assertEqual(
            self.github.pages.call_args_list,
            [
                call(WORKFLOW_RUNS),
                call(ATTEMPT_JOBS),
                call(f"{REPO}/git/matching-refs/tags/v2026.12."),
            ],
        )
        self.registry.manifest.assert_called_once_with(f"sha-{SOURCE}")
        self.connect.assert_called_once_with("nijel/photoblog", write=False)

    def test_missing_successful_ci(self):
        """Wait for a CI run before trying to authenticate with GHCR."""
        self.github.pages.return_value = [{"workflow_runs": []}]
        with self.assertRaisesRegex(ValueError, "Wait for CI"):
            prepare(self.github, REPO, "20", SOURCE)
        self.connect.assert_not_called()

    def test_missing_tested_image(self):
        """Fail if the image published by CI has disappeared."""
        self.github.pages.side_effect = [
            [{"workflow_runs": [CI_RUN]}],
            [{"jobs": [PUBLISH_JOB]}],
        ]
        self.registry.manifest.return_value = None
        with self.assertRaisesRegex(ValueError, "missing from GHCR"):
            prepare(self.github, REPO, "20", SOURCE)

    def test_only_successful_ci_for_the_exact_master_push_is_eligible(self):
        """Reject failed, unrelated, and pull request workflow runs."""
        for override in (
            {"head_sha": "b" * 40},
            {"head_branch": "feature"},
            {"event": "pull_request"},
            {"conclusion": "failure"},
        ):
            with self.subTest(override=override):
                self.github.pages.return_value = [
                    {"workflow_runs": [CI_RUN | override]}
                ]
                self.assertFalse(has_successful_publish(self.github, REPO, SOURCE))

    def test_requires_successful_publish_job_for_that_attempt(self):
        """Require the publish job itself to succeed on the selected attempt."""
        self.github.pages.side_effect = [
            [{"workflow_runs": [CI_RUN]}],
            [
                {"jobs": [PUBLISH_JOB | {"name": "container"}]},
                {"jobs": [PUBLISH_JOB | {"conclusion": "skipped"}]},
            ],
        ]
        with self.assertRaisesRegex(ValueError, "Wait for CI"):
            prepare(self.github, REPO, "20", SOURCE)
        self.connect.assert_not_called()
        self.github.pages.assert_called_with(ATTEMPT_JOBS)

    def test_reuses_prior_run_plan(self):
        """Look up the original release plan when rerunning the workflow."""
        self.github.get.return_value = {
            "total_count": 1,
            "artifacts": [{"id": 12, "expired": False}],
        }
        self.assertEqual(existing_plan_artifact(self.github, REPO, "20"), "12")
        self.github.get.assert_called_once_with(
            f"{REPO}/actions/runs/20/artifacts?name=release-plan"
        )

    def test_rejects_expired_plan(self):
        """Avoid allocating another version when an existing plan has expired."""
        self.github.get.return_value = {
            "total_count": 1,
            "artifacts": [{"id": 12, "expired": True}],
        }
        with self.assertRaisesRegex(ValueError, "unexpired release plan"):
            existing_plan_artifact(self.github, REPO, "20")


class RegistryTests(unittest.TestCase):
    def setUp(self):
        """Create a registry client with a verified test manifest."""
        self.api = Mock()
        self.registry = Registry("nijel/photoblog", self.api)
        self.headers = Message()
        self.headers["Content-Type"] = MANIFEST.content_type
        self.headers["Docker-Content-Digest"] = DIGEST

    def test_promotes_original_manifest_and_reads_back_digest(self):
        """Retag the original bytes and read the digest back from GHCR."""
        path = "/v2/nijel/photoblog/manifests/2026.12.3"
        self.api.request.side_effect = [
            HTTPError(path, HTTPStatus.NOT_FOUND, "Not Found", None, None),
            (b"", {}),
            (MANIFEST.body, self.headers),
        ]
        self.registry.promote(PLAN.version, MANIFEST)
        self.assertEqual(
            self.api.request.call_args_list,
            [
                call(path),
                call(
                    path,
                    method="PUT",
                    data=MANIFEST.body,
                    content_type=MANIFEST.content_type,
                ),
                call(path),
            ],
        )

    def test_rejects_mismatched_response_digest(self):
        """Reject a manifest whose bytes disagree with the digest header."""
        self.api.request.return_value = (b"different manifest", self.headers)
        with self.assertRaisesRegex(ValueError, "invalid manifest"):
            self.registry.manifest(PLAN.version)

    def test_never_overwrites_a_version_tag(self):
        """Leave a version tag alone if it already points at another image."""
        self.api.request.return_value = (MANIFEST.body, self.headers)
        with self.assertRaisesRegex(ValueError, "already points to"):
            self.registry.promote(
                PLAN.version, Manifest(b"different", MANIFEST.content_type)
            )
        self.api.request.assert_called_once_with(
            f"/v2/nijel/photoblog/manifests/{PLAN.version}"
        )


class PublishTests(unittest.TestCase):
    def setUp(self):
        """Prepare consistent Git tag, GitHub release, and registry responses."""
        self.github = Mock()
        self.github.pages.return_value = []
        self.registry = Mock(image="ghcr.io/nijel/photoblog")
        self.registry.manifest.return_value = MANIFEST
        self.release = {
            "tag_name": PLAN.git_tag,
            "html_url": f"https://github.com/nijel/photoblog/releases/tag/{PLAN.git_tag}",
            "body": f"Source commit: `{SOURCE}`\n\nContainer: `{IMAGE}`",
            "draft": False,
            "prerelease": False,
        }
        self.tag = {
            "tag": PLAN.git_tag,
            "object": {"type": "commit", "sha": SOURCE},
            "message": f"Release {PLAN.git_tag}\n\nImage: {IMAGE}",
        }
        self.existing_ref = {"object": {"type": "tag", "sha": "annotated-tag-sha"}}

    def test_image_failure_creates_no_git_tag_or_release(self):
        """Require the versioned image before publishing anything on GitHub."""
        self.github.get.return_value = None
        self.registry.promote.side_effect = ValueError("GHCR rejected the manifest")
        with self.assertRaisesRegex(ValueError, "GHCR rejected"):
            publish_release(self.github, self.registry, REPO, PLAN)
        self.github.post.assert_not_called()

    def test_publishes_version_before_git_and_latest_after_release(self):
        """Publish the Git tag on the tested commit and move latest last."""
        requests = Mock()
        requests.attach_mock(self.github.post, "post")
        requests.attach_mock(self.registry.promote, "promote")
        self.github.get.return_value = None
        self.github.post.side_effect = [{"sha": "annotated-tag-sha"}, {}, self.release]

        publish_release(self.github, self.registry, REPO, PLAN)

        self.assertEqual(
            [(request[0], request.args[0]) for request in requests.mock_calls],
            [
                ("promote", PLAN.version),
                ("post", f"{REPO}/git/tags"),
                ("post", f"{REPO}/git/refs"),
                ("post", f"{REPO}/releases"),
                ("promote", "latest"),
            ],
        )
        self.assertEqual(self.github.post.call_args_list[0].kwargs["object"], SOURCE)
        self.assertEqual(
            self.github.post.call_args_list[1].kwargs["sha"], "annotated-tag-sha"
        )
        self.assertIn(IMAGE, self.github.post.call_args_list[2].kwargs["body"])

    def test_retry_after_release_finishes_latest(self):
        """Resume updating latest when GitHub publication already succeeded."""
        self.github.get.side_effect = [self.existing_ref, self.tag, self.release]
        self.github.pages.return_value = [[self.release]]
        publish_release(self.github, self.registry, REPO, PLAN)
        self.github.post.assert_not_called()
        self.assertEqual(
            self.registry.promote.call_args_list,
            [call(PLAN.version, MANIFEST), call("latest", MANIFEST)],
        )

    def test_retry_after_git_tag_creation(self):
        """Resume publication without creating a second Git tag."""
        self.github.get.side_effect = [self.existing_ref, self.tag, None]
        self.github.post.return_value = self.release
        self.assertEqual(
            publish_release(self.github, self.registry, REPO, PLAN),
            (self.release["html_url"], True),
        )
        self.github.post.assert_called_once()
        self.assertEqual(self.github.post.call_args.args, (f"{REPO}/releases",))
        self.assertEqual(self.github.post.call_args.kwargs["make_latest"], "true")
        self.assertEqual(
            self.registry.promote.call_args_list,
            [call(PLAN.version, MANIFEST), call("latest", MANIFEST)],
        )

    def test_retry_after_release_does_not_move_latest_backward(self):
        """Keep latest on the newer release when retrying an older run."""
        self.github.get.side_effect = [self.existing_ref, self.tag, self.release]
        self.github.pages.return_value = [[{**self.release, "tag_name": "v2026.12.10"}]]
        self.assertEqual(
            publish_release(self.github, self.registry, REPO, PLAN),
            (self.release["html_url"], False),
        )
        self.github.post.assert_not_called()
        self.registry.promote.assert_called_once_with(PLAN.version, MANIFEST)

    def test_conflicting_git_tag_blocks_promotion(self):
        """Reject an existing tag that points at another commit."""
        self.github.get.side_effect = [
            self.existing_ref,
            {**self.tag, "object": {"type": "commit", "sha": "b" * 40}},
        ]
        with self.assertRaisesRegex(ValueError, "different release metadata"):
            publish_release(self.github, self.registry, REPO, PLAN)
        self.registry.promote.assert_not_called()

    def test_conflicting_release_blocks_promotion(self):
        """Reject an existing release that identifies a different source."""
        self.github.get.side_effect = [
            self.existing_ref,
            self.tag,
            self.release
            | {"body": f"Source commit: `{'b' * 40}`\n\nContainer: `{IMAGE}`"},
        ]
        with self.assertRaisesRegex(ValueError, "different release metadata"):
            publish_release(self.github, self.registry, REPO, PLAN)
        self.registry.promote.assert_not_called()
