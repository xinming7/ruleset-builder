from __future__ import annotations

import copy
import unittest
from pathlib import Path

from scripts import check_repo_contract as contract

ROOT = Path(__file__).resolve().parent.parent


def codes(violations: list[contract.Violation]) -> set[str]:
    return {violation.code for violation in violations}


class RepositoryContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workflows = copy.deepcopy(contract.load_workflows(ROOT))

    def test_current_repository_satisfies_contract(self) -> None:
        self.assertEqual([], contract.check_repository(ROOT))

    def test_rejects_publish_without_main_guard(self) -> None:
        commit = self.workflows["build-mihomo.yml"]["jobs"]["commit"]
        commit["if"] = "needs.build.result == 'success'"
        violations = contract.check_workflows(self.workflows)
        self.assertIn("mihomo-main-guard", codes(violations))

    def test_rejects_always_in_commit_publish(self) -> None:
        commit = self.workflows["build-mihomo.yml"]["jobs"]["commit"]
        commit["if"] = "always() && github.ref == 'refs/heads/main'"
        violations = contract.check_workflows(self.workflows)
        self.assertIn("mihomo-main-guard", codes(violations))

    def test_rejects_checkout_after_download_artifact(self) -> None:
        steps = self.workflows["build-mihomo.yml"]["jobs"]["commit"]["steps"]
        checkout_idx = next(i for i, step in enumerate(steps) if str(step.get("uses", "")).startswith("actions/checkout@"))
        artifact_idx = next(i for i, step in enumerate(steps) if str(step.get("uses", "")).startswith("actions/download-artifact@"))
        steps[checkout_idx], steps[artifact_idx] = steps[artifact_idx], steps[checkout_idx]
        violations = contract.check_workflows(self.workflows)
        self.assertIn("mihomo-artifact-order", codes(violations))

    def test_rejects_head_tilde_one_change_detection(self) -> None:
        step = self.workflows["build-mihomo.yml"]["jobs"]["detect"]["steps"][1]
        step["run"] = step["run"].replace('git diff --name-only "$BEFORE" HEAD --', "git diff --name-only HEAD~1 --")
        violations = contract.check_workflows(self.workflows)
        self.assertIn("mihomo-base-diff", codes(violations))

    def test_rejects_singbox_publish_on_feature_branch(self) -> None:
        steps = self.workflows["build-singbox.yml"]["jobs"]["build"]["steps"]
        publish = next(step for step in steps if step.get("uses") == "./.github/actions/publish-rules")
        publish["if"] = "steps.files.outputs.has_files == 'true'"
        violations = contract.check_workflows(self.workflows)
        self.assertIn("singbox-main-guard", codes(violations))

    def test_rejects_manual_publish_inheriting_keep_list(self) -> None:
        steps = self.workflows["publish-manual-rules.yml"]["jobs"]["publish"]["steps"]
        publish = next(step for step in steps if step.get("uses") == "./.github/actions/publish-rules")
        publish["with"]["honor-keep-list"] = "true"
        violations = contract.check_workflows(self.workflows)
        self.assertIn("manual-keep-isolation", codes(violations))

    def test_rejects_update_kernel_sharing_publish_concurrency_group(self) -> None:
        self.workflows["update-kernel.yml"]["concurrency"]["group"] = "push-to-rules"
        violations = contract.check_workflows(self.workflows)
        self.assertIn("concurrency-update-kernel", codes(violations))

    def test_rejects_missing_explicit_kernel_dispatch(self) -> None:
        steps = self.workflows["update-kernel.yml"]["jobs"]["publish"]["steps"]
        steps[:] = [step for step in steps if step.get("name") != "Dispatch rebuild"]
        violations = contract.check_workflows(self.workflows)
        self.assertIn("kernel-explicit-dispatch", codes(violations))

    def test_rejects_serial_kernel_matrix(self) -> None:
        self.workflows["update-kernel.yml"]["jobs"]["fetch"]["strategy"]["fail-fast"] = True
        violations = contract.check_workflows(self.workflows)
        self.assertIn("kernel-fail-fast", codes(violations))

    def test_rejects_validate_without_tests_path(self) -> None:
        triggers = contract._trigger_map(self.workflows["validate.yml"])
        paths = triggers["push"]["paths"]
        paths[:] = [path for path in paths if path != "tests/**"]
        violations = contract.check_workflows(self.workflows)
        self.assertIn("validate-push-paths", codes(violations))

    def test_rejects_validate_tree_extraction_that_fails_on_empty_match(self) -> None:
        steps = self.workflows["validate.yml"]["jobs"]["contract"]["steps"]
        step = next(step for step in steps if step.get("name") == "Source/output contract")
        step["run"] = step["run"].replace(
            "(grep -E '^manual/mihomo/[^/]+\\.mrs$' /tmp/tree.txt || true) |",
            "grep -E '^manual/mihomo/[^/]+\\.mrs$' /tmp/tree.txt |",
        )
        violations = contract.check_workflows(self.workflows)
        self.assertIn("validate-empty-grep", codes(violations))

    def test_rejects_unverified_actionlint_download(self) -> None:
        step = self.workflows["validate.yml"]["jobs"]["lint-workflows"]["steps"][1]
        step["env"]["SHA256"] = "not-a-sha"
        step["run"] = step["run"].replace("sha256sum -c", "true")
        violations = contract.check_workflows(self.workflows)
        self.assertIn("validate-actionlint-pin", codes(violations))

    def test_rejects_action_that_inherits_auto_keep_list_by_default(self) -> None:
        root = ROOT
        original = contract.check_publish_action(root)
        self.assertEqual([], original)
        path = root / ".github/actions/publish-rules/action.yml"
        action = contract._mapping(contract.yaml.safe_load(path.read_text(encoding="utf-8")))
        action["inputs"]["honor-keep-list"]["default"] = "false"
        mutated = contract._mapping(action)
        # 通过临时目录中的实际 action 文件跑真实检查，而不是 mock
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            action_path = tmp_root / ".github/actions/publish-rules/action.yml"
            action_path.parent.mkdir(parents=True)
            action_path.write_text(contract.yaml.safe_dump(mutated, allow_unicode=True), encoding="utf-8")
            violations = contract.check_publish_action(tmp_root)
        self.assertIn("action-input-defaults", codes(violations))

    def test_rejects_readme_rule_example_without_behavior(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        mutated = readme.replace("behavior: domain\n", "", 1)
        violations = contract.check_readme_examples(mutated)
        self.assertIn("readme-mihomo-example", codes(violations))

    def test_rejects_nonexistent_published_rule_url(self) -> None:
        products = contract._product_names(ROOT)
        violations = contract.check_rule_urls(
            "fixture.md",
            "https://raw.githubusercontent.com/xinming7/ruleset-builder/rules/mihomo/direct.mrs",
            products,
        )
        self.assertIn("doc-rule-url", codes(violations))

    def test_rejects_bloated_agent_context(self) -> None:
        huge = (ROOT / "AGENTS.md").read_text(encoding="utf-8") + ("\n" + "x" * contract.AGENTS_MAX_BYTES)
        violations = contract.check_agent_context(huge)
        self.assertIn("agents-context-budget", codes(violations))

    def test_rejects_duplicated_drifting_facts_in_agents(self) -> None:
        text = (ROOT / "AGENTS.md").read_text(encoding="utf-8") + "\n- actions/checkout@v4\n"
        violations = contract.check_agent_context(text)
        self.assertIn("agents-context", codes(violations))


if __name__ == "__main__":
    unittest.main()
