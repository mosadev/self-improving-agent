"""End-to-end mocked GitHub model lifecycle tests (no network or generated code execution)."""
import json
from pathlib import Path
import tempfile
import unittest

from self_improving_agent.dev_team import (
    DevTeamError, relative_path, safe_file, plan_schema, review_schema,
    plan_issue, implement, review_pr, revise
)
from self_improving_agent.cli import main

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "agents/examples/live-coding.json"
SHA = "a" * 40


def fake_model(result):
    def call(spec, user, system):
        return json.dumps(result), "stop", {"total_tokens": 100}
    return call


def plan():
    return {"summary": "Add a small arithmetic helper and test it",
            "files": ["src/example.py"],
            "acceptance_tests": ["Helper handles negative and zero integers"],
            "risks": ["Potential off by one error"]}


def document():
    return {"schema": 1, "issue": 12, "issue_url": "https://github.com/example/demo/issues/12",
            "base_commit": SHA, "plan": plan(), "status": "awaiting_human_approval"}


class DevTeamTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        (self.repo / "src").mkdir()
        (self.repo / "src/example.py").write_text("def value():\n    return 1\n")
        self.planfile = self.root / "approved.json"
        self.planfile.write_text(json.dumps(document()))
        self.calls = []

    def command(self, args, *, cwd=None):
        self.calls.append(args)
        if args[0] == "gh" and args[1:3] == ["issue", "view"]:
            return json.dumps({"title": "Arithmetic feature",
                               "body": "Add safe arithmetic helpers",
                               "url": "https://github.com/example/demo/issues/12"})
        if args[0] == "gh" and args[1:3] == ["pr", "view"]:
            return json.dumps({"title": "Feature PR", "body": "Adds helper",
                               "url": "https://github.com/example/demo/pull/15",
                               "headRefOid": SHA, "headRefName": "agent/issue-12-aaaaaaaa"})
        if args[0] == "gh" and args[1:3] == ["pr", "diff"]:
            return "diff --git a/src/example.py b/src/example.py\n+def value(): return 2\n"
        if args[0] == "gh" and args[1:3] == ["pr", "create"]:
            return "https://github.com/example/demo/pull/15\n"
        if args[0] == "git" and "rev-parse" in args:
            return SHA + "\n"
        if args[0] == "git" and "status" in args:
            return ""
        if args[0] == "git" and "ls-files" in args:
            return "src/example.py\n"
        if args[0] == "git" and "worktree" in args:
            Path(args[-2]).mkdir()
        return ""

    def test_path_scope_blocks_escape_and_protected_changes(self):
        for name in ("../secret.py", "/tmp/oops.py", ".github/workflows/x.py",
                     "deploy/key.json", "src/a.sh", "src\\evil.py", "-bad.py"):
            with self.subTest(name=name), self.assertRaises(DevTeamError):
                relative_path(name)
        self.assertEqual(relative_path("src/mod.py"), "src/mod.py")

    def test_symlink_is_refused(self):
        outside = self.root / "secret.py"
        outside.write_text("password=1")
        (self.repo / "src/hack.py").symlink_to(outside)
        with self.assertRaises(DevTeamError):
            safe_file(self.repo, "src/hack.py")

    def test_planner_creates_schema_plan_and_records_base(self):
        output = plan_issue(self.repo, 12, SPEC, model_call=fake_model(plan()),
                            gh=self.command)
        self.assertEqual(output["status"], "awaiting_human_approval")
        self.assertEqual(output["plan"]["files"], ["src/example.py"])
        self.assertEqual(output["base_commit"], SHA)

    def test_planner_rejects_unauthorized_workflow_change(self):
        bad = {**plan(), "files": [".github/workflows/inject.yml"]}
        with self.assertRaises(DevTeamError):
            plan_issue(self.repo, 12, SPEC, model_call=fake_model(bad), gh=self.command)

    def test_implementation_requires_human_approval_and_does_not_write(self):
        with self.assertRaisesRegex(DevTeamError, "human"):
            implement(self.repo, self.planfile, SPEC, self.root/"work",
                      model_call=fake_model({"changes":[]}), git=self.command)
        self.assertFalse((self.root/"work").exists())
        self.assertFalse(self.calls)

    def test_implement_creates_reviewable_branch_without_publishing(self):
        response = {"changes":[{"path":"src/example.py",
                                "content":"def value():\n    return 2\n"}]}
        output = implement(self.repo, self.planfile, SPEC, self.root/"work",
                           approved=True, model_call=fake_model(response),
                           git=self.command)
        self.assertFalse(output["published"])
        self.assertTrue(output["human_merge_required"])
        self.assertEqual(output["files"], ["src/example.py"])
        self.assertEqual((self.root/"work/src/example.py").read_text(),
                         "def value():\n    return 2\n")
        self.assertFalse(any(args[:2] == ["gh", "pr"] for args in self.calls))

    def test_implement_can_open_draft_pr_only_with_publish(self):
        output = implement(self.repo, self.planfile, SPEC, self.root/"work",
                           approved=True, publish=True,
                           model_call=fake_model({"changes":[{
                               "path":"src/example.py",
                               "content":"def value():\n    return 2\n"}]}),
                           git=self.command)
        self.assertTrue(output["published"])
        self.assertEqual(output["pr_url"], "https://github.com/example/demo/pull/15")
        self.assertTrue(any(x[:3] == ["gh", "pr", "create"] and "--draft" in x
                            for x in self.calls))

    def test_unplanned_edit_is_rejected_before_worktree_created(self):
        with self.assertRaisesRegex(DevTeamError, "Unplanned"):
            implement(self.repo, self.planfile, SPEC, self.root/"work",
                      approved=True, model_call=fake_model({"changes":[{
                          "path":"src/evil.py", "content":"print('bad')"}]}),
                      git=self.command)
        self.assertFalse((self.root/"work").exists())
        self.assertFalse(any("worktree" in x for x in self.calls))

    def test_generated_invalid_python_is_rejected(self):
        with self.assertRaisesRegex(DevTeamError, "parse"):
            implement(self.repo, self.planfile, SPEC, self.root/"work",
                      approved=True, model_call=fake_model({"changes":[{
                          "path":"src/example.py", "content":"def broken("}]}),
                      git=self.command)

    def test_reviewer_generates_advisory_findings_no_approval(self):
        output = review_pr(self.repo, 15, self.planfile, SPEC,
                           model_call=fake_model({
                               "verdict":"changes_requested",
                               "summary":"Missing requested test and negative edge cases",
                               "findings":[{"severity":"blocking","file":"src/example.py",
                                            "explanation":"No test for negative integers"}]}),
                           gh=self.command)
        self.assertFalse(output["verified_ci"])
        self.assertTrue(output["human_review_required"])
        self.assertEqual(output["verdict"], "changes_requested")
        self.assertFalse(any(x[:3] == ["gh", "pr", "comment"] for x in self.calls))

    def test_reviewer_rejects_wrong_feature_branch(self):
        def wrong_gh(args, *, cwd=None):
            if args[:3] == ["gh", "pr", "view"]:
                return json.dumps({"title":"Unrelated", "body":"Different task",
                                   "headRefOid":SHA, "headRefName":"other-branch"})
            return self.command(args, cwd=cwd)
        with self.assertRaisesRegex(DevTeamError, "does not match"):
            review_pr(self.repo, 15, self.planfile, SPEC,
                      model_call=fake_model({"verdict":"no_blocking_findings",
                                             "summary":"Unrelated code reviewed",
                                             "findings":[]}), gh=wrong_gh)

    def test_review_comment_only_with_explicit_opt_in(self):
        result = review_pr(self.repo, 15, self.planfile, SPEC, post_comment=True,
                           model_call=fake_model({
                               "verdict":"no_blocking_findings",
                               "summary":"Looks reasonable, but CI is not verified",
                               "findings":[]}), gh=self.command)
        self.assertTrue(result["comment_posted"])
        self.assertTrue(any(x[:3] == ["gh", "pr", "comment"] for x in self.calls))
        self.assertFalse(any("merge" in x or "approve" in x for x in self.calls))

    def test_review_cannot_ignore_blocking_findings(self):
        with self.assertRaises(DevTeamError):
            review_schema({"verdict":"no_blocking_findings",
                           "summary":"Looks safe but cannot dismiss blocker",
                           "findings":[{"severity":"blocking","file":"src/a.py",
                                        "explanation":"Security bug with user input"}]})


    def test_revise_requires_matching_sha_and_explicit_approval(self):
        workspace = self.root / "work"
        workspace.mkdir()
        (workspace / "src").mkdir()
        (workspace / "src/example.py").write_text("def value():\n    return 2\n")
        report_file = self.root / "review.json"
        report_file.write_text(json.dumps({
            "head_sha": SHA, "verdict": "changes_requested",
            "summary": "Add a regression branch for negative values",
            "findings": [{"severity": "blocking", "file": "src/example.py",
                          "explanation": "Negative numbers are not handled"}]}))
        with self.assertRaisesRegex(DevTeamError, "human"):
            revise(self.repo, workspace, self.planfile, report_file, SPEC,
                   model_call=fake_model({"changes": []}), git=self.command)
        bad = json.loads(report_file.read_text())
        bad["head_sha"] = "b" * 40
        report_file.write_text(json.dumps(bad))
        with self.assertRaisesRegex(DevTeamError, "does not match"):
            revise(self.repo, workspace, self.planfile, report_file, SPEC,
                   approved=True, model_call=fake_model({"changes": []}),
                   git=self.command)

    def test_revise_applies_review_fix_without_publish(self):
        workspace = self.root / "work"
        workspace.mkdir()
        (workspace / "src").mkdir()
        (workspace / "src/example.py").write_text("def value():\n    return 2\n")
        report_file = self.root / "review.json"
        report_file.write_text(json.dumps({
            "head_sha": SHA, "verdict": "changes_requested",
            "summary": "Add a regression branch for negative values",
            "findings": [{"severity": "blocking", "file": "src/example.py",
                          "explanation": "Negative numbers are not handled"}]}))
        def git(args, *, cwd=None):
            self.calls.append(args)
            if "rev-parse" in args:
                if "--show-toplevel" in args:
                    return str(workspace)
                return SHA
            if "branch" in args:
                return "agent/issue-12-aaaaaaaa"
            if "rev-list" in args:
                return "1"
            return ""
        result = revise(self.repo, workspace, self.planfile, report_file, SPEC,
                        approved=True, model_call=fake_model({"changes":[{
                            "path":"src/example.py",
                            "content":"def value():\n    return -2\n"}]}),git=git)
        self.assertFalse(result["published"])
        self.assertTrue(result["review_again"])
        self.assertIn("return -2", (workspace/"src/example.py").read_text())
        self.assertFalse(any("push" in c for c in self.calls))

    def test_cli_refuses_mutation_without_approval(self):
        self.assertEqual(main(["dev-implement", "--repo", str(self.repo),
                               "--plan", str(self.planfile), "--workspace",
                               str(self.root/"work")]), 2)


if __name__ == "__main__":
    unittest.main()
