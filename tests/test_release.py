# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check release reuse, fallback, and failure handling with synthetic runs."""

import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHECKS = runpy.run_path(str(ROOT / "scripts/release-checks.py"))
COMMIT = "a" * 40
JOBS = {name: "success" for name in (
    "changes", "documentation", "build_candidate", "runtime_checks", "security_checks",
    "required_checks",
)}


class ReleaseChecksTests(unittest.TestCase):
    def setUp(self):
        self.run = {
            "id": 1, "run_attempt": 1, "head_sha": COMMIT, "head_branch": "release/main",
            "status": "completed", "conclusion": "success", "event": "push",
            "html_url": "https://example.test/runs/1",
        }
        self.runs = [self.run]
        self.releases = []
        self.jobs = dict(JOBS)
        self.messages = []

    def api(self, path):
        if path == "repos/test/project":
            return {"default_branch": "release/main"}
        if path.endswith("/branches/release%2Fmain"):
            return {"protected": True}
        if "/workflows/pr.yaml/runs?" in path:
            return {"workflow_runs": self.runs}
        if "/workflows/tag.yaml/runs?" in path:
            return {"workflow_runs": self.releases}
        prefix = "full_tests / " if "/runs/2/" in path else ""
        return {"jobs": [{"name": prefix + name, "conclusion": state}
                         for name, state in self.jobs.items()]}

    def select(self, wait=0):
        with patch.dict(CHECKS["select"].__globals__, api=self.api):
            return CHECKS["select"]("test/project", COMMIT, 2, wait, self.messages.append)

    def test_exact_commit_reuses_full_tests_or_runs_the_missing_cycle(self):
        cases = (
            ({}, False), ({"event": "workflow_dispatch"}, False),
            ({"head_sha": "b" * 40}, True), ({"head_branch": "topic"}, True),
            ({"event": "pull_request"}, True),
        )
        for changes, expected in cases:
            with self.subTest(changes=changes):
                self.runs = [{**self.run, **changes}]
                self.assertEqual(self.select(), expected)
        self.runs = []
        self.assertTrue(self.select())
        self.runs = [self.run]
        self.jobs.update(build_candidate="skipped", runtime_checks="skipped", security_checks="skipped")
        self.assertTrue(self.select())

    def test_failed_cancelled_or_incomplete_tests_block_without_a_fallback(self):
        for state in ("failure", "cancelled", "timed_out", None, "skipped"):
            with self.subTest(state=state):
                self.jobs = {**JOBS, "runtime_checks": state}
                with self.assertRaisesRegex(ValueError, "no automatic retry"):
                    self.select()
        self.jobs = dict(JOBS)
        del self.jobs["build_candidate"]
        with self.assertRaises(ValueError):
            self.select()
        for conclusion in ("failure", "cancelled"):
            self.run["conclusion"] = conclusion
            with self.subTest(conclusion=conclusion), self.assertRaises(ValueError):
                self.select()

    def test_active_main_tests_are_awaited_and_timeout_blocks_publication(self):
        self.run["status"] = "in_progress"
        with self.assertRaisesRegex(ValueError, "Timed out"):
            self.select()

        def finish(_):
            self.run["status"] = "completed"

        with patch("time.sleep", side_effect=finish):
            self.assertFalse(self.select(wait=60))
        self.assertTrue(any("Wait for Tests" in message for message in self.messages))

    def test_retry_reuses_completed_full_tests_from_an_earlier_release_attempt(self):
        self.runs = []
        self.releases = [{**self.run, "id": 2, "status": "in_progress", "run_attempt": 2}]
        self.assertFalse(self.select())
        self.releases[0]["run_attempt"] = 1
        self.assertTrue(self.select())
        self.releases[0].update(run_attempt=2)
        self.jobs["runtime_checks"] = "failure"
        with self.assertRaisesRegex(ValueError, "full Tests failed"):
            self.select()

    def test_unprotected_branch_or_api_failure_blocks_publication(self):
        for protected in (False, None):
            with self.subTest(protected=protected), patch.dict(
                CHECKS["require_protected_branch"].__globals__,
                api=unittest.mock.Mock(side_effect=[
                    {"default_branch": "main"}, {"protected": protected},
                ]),
            ), self.assertRaises(ValueError):
                CHECKS["require_protected_branch"]("test/project")
        with patch.dict(CHECKS["select"].__globals__, api=unittest.mock.Mock(side_effect=OSError)), \
                self.assertRaises(OSError):
            CHECKS["select"]("test/project", COMMIT, 2, 0, self.messages.append)

    def test_selection_reads_beyond_the_first_page(self):
        batches = [{"workflow_runs": [{"id": index} for index in range(100)]},
                   {"workflow_runs": [{"id": 100}]}]
        with patch.dict(CHECKS["pages"].__globals__, api=unittest.mock.Mock(side_effect=batches)):
            self.assertEqual(len(list(CHECKS["pages"]("runs?head_sha=" + COMMIT, "workflow_runs"))), 101)


class RequiredChecksTests(unittest.TestCase):
    def test_tag_and_manual_runs_always_select_full_checks(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/pr.yaml").read_text())
        script = workflow["jobs"]["changes"]["steps"][1]["run"]
        cases = (("push", "refs/tags/1.0.0", False),
                 ("workflow_dispatch", "refs/heads/main", False),
                 ("push", "refs/heads/main", True),
                 ("pull_request", "refs/pull/1/merge", True))
        for event, ref, compare in cases:
            with self.subTest(event=event, ref=ref), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary) / "output"
                result = subprocess.run(
                    ["bash", "-c", 'python3() { printf "%s\\n" "$*"; }; ' + script],
                    env={"PATH": "/usr/bin:/bin", "EVENT_NAME": event, "GITHUB_REF": ref,
                         "GITHUB_OUTPUT": str(output), "BASE_REVISION": "base", "HEAD_REVISION": "head"},
                    capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual("--base" in output.read_text(), compare)

    def check_gate(self, workflow, gate_name, results, selection_job, output):
        jobs = yaml.safe_load((ROOT / ".github/workflows" / workflow).read_text())["jobs"]
        gate = jobs[gate_name]
        self.assertEqual(set(gate["needs"]), set(results))
        self.assertEqual(set(jobs), set(results) | {gate_name})
        self.assertEqual(gate["if"], "always()")
        self.assertEqual(gate["permissions"], {})

        def run(case, jobs, allowed=False):
            with self.subTest(case=case):
                result = subprocess.run(
                    ["bash", "-c", gate["steps"][0]["run"]],
                    env={"PATH": "/usr/bin:/bin", "CHECK_RESULTS": json.dumps(jobs)},
                    capture_output=True, text=True,
                )
                self.assertEqual(result.returncode == 0, allowed, result.stderr)

        run("complete", results, allowed=True)
        for job, info in results.items():
            for state in ("failure", "skipped" if info["result"] == "success" else "success"):
                run(f"{job}={state}", {**results, job: {**info, "result": state}})
        run("cancelled", {**results, "build_candidate": {"result": "cancelled"}})
        run("missing result", {**results, "build_candidate": {}})
        run("missing job", {name: info for name, info in results.items() if name != "build_candidate"})
        run("unexpected job", {**results, "extra": {"result": "success"}})
        for value in (None, "unexpected", False):
            selection = {"result": "success", "outputs": {output: value}}
            run(f"{output}={value}", {**results, selection_job: selection})

    def test_only_selected_job_states_pass(self):
        for docs_only in ("true", "false"):
            with self.subTest(docs_only=docs_only):
                results = {job: {"result": "success"} for job in JOBS if job != "required_checks"}
                results["changes"]["outputs"] = {"docs_only": docs_only}
                if docs_only == "true":
                    for job in ("build_candidate", "runtime_checks", "security_checks"):
                        results[job]["result"] = "skipped"
                self.check_gate("pr.yaml", "required_checks", results, "changes", "docs_only")

    def test_only_complete_publication_passes(self):
        required = ("select_release_checks", "full_tests", "verify_release_commit",
                    "build_candidate", "publish", "build_docs")
        for selection in ("true", "false"):
            with self.subTest(run_full_ci=selection):
                results = {job: {"result": "success"} for job in required}
                results["select_release_checks"]["outputs"] = {"run_full_ci": selection}
                if selection == "false":
                    results["full_tests"]["result"] = "skipped"
                self.check_gate("tag.yaml", "required_publication", results,
                                "select_release_checks", "run_full_ci")


class ReleaseWorkflowTests(unittest.TestCase):
    def test_downstream_jobs_handle_skipped_full_tests(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/tag.yaml").read_text())["jobs"]
        prerequisites = {"verify_release_commit": ("select_release_checks",),
                         "build_candidate": ("verify_release_commit",),
                         "publish": ("verify_release_commit", "build_candidate"),
                         "build_docs": ("publish",)}
        for job, needs in prerequisites.items():
            with self.subTest(job=job):
                condition = jobs[job]["if"]
                self.assertIn("!cancelled()", condition)
                for prerequisite in needs:
                    self.assertIn(f"needs.{prerequisite}.result == 'success'", condition)

    def test_candidate_scan_cannot_be_skipped_or_ignored(self):
        candidate = yaml.safe_load((ROOT / ".github/workflows/tag.yaml").read_text())["jobs"]["build_candidate"]
        scans = [step for step in candidate["steps"] if "scripts/security.py scan" in step.get("run", "")]
        self.assertEqual(len(scans), 1)
        self.assertNotIn("if", scans[0])
        self.assertFalse(scans[0].get("continue-on-error", False))
        self.assertFalse(candidate.get("continue-on-error", False))
        reports = [step for step in candidate["steps"] if step.get("id") == "reports"]
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["if"], "always()")
        self.assertGreater(candidate["steps"].index(reports[0]), candidate["steps"].index(scans[0]))
        self.assertEqual(reports[0]["with"]["retention-days"], 90)
        self.assertEqual(reports[0]["with"]["if-no-files-found"], "error")


if __name__ == "__main__":
    unittest.main()
