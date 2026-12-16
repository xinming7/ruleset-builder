from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ValidatorIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "scripts").mkdir()
        shutil.copy2(ROOT / "scripts/validate_rules.py", self.root / "scripts/validate_rules.py")
        shutil.copy2(ROOT / "scripts/validate_manual_rules.py", self.root / "scripts/validate_manual_rules.py")

        for rel in (
            ".github",
            "mihomo/domain",
            "mihomo/ipcidr",
            "singbox/rules",
            "manual-rules/mihomo",
            "manual-rules/singbox",
        ):
            (self.root / rel).mkdir(parents=True, exist_ok=True)

        self.write(".github/keep-rulesets.txt", "# keep list\nlegacy-example\n")
        self.write("mihomo/domain/custom_direct.yaml", "behavior: domain\npayload:\n  - '.example.com'\n")
        self.write("mihomo/ipcidr/custom_direct_ip.yaml", "behavior: ipcidr\npayload:\n  - '10.0.0.0/8'\n")
        self.write(
            "singbox/rules/custom_direct.json",
            json.dumps({"version": 5, "rules": [{"domain_suffix": ["example.com"]}]}, indent=2),
        )
        (self.root / "manual-rules/mihomo/.gitkeep").write_text("", encoding="utf-8")
        (self.root / "manual-rules/singbox/.gitkeep").write_text("", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, rel: str, content: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def run_validator(self, name: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.root / "scripts" / name), "-v"],
            cwd=self.root,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_valid_fixture_passes(self) -> None:
        rules = self.run_validator("validate_rules.py")
        manual = self.run_validator("validate_manual_rules.py")
        self.assertEqual(0, rules.returncode, rules.stdout + rules.stderr)
        self.assertEqual(0, manual.returncode, manual.stdout + manual.stderr)

    def test_singbox_version_must_be_five(self) -> None:
        self.write(
            "singbox/rules/custom_direct.json",
            json.dumps({"version": 4, "rules": [{"domain_suffix": ["example.com"]}]}),
        )
        result = self.run_validator("validate_rules.py")
        self.assertEqual(1, result.returncode)
        self.assertIn("version 必须为 5", result.stdout)

    def test_cross_behavior_product_name_collision_fails(self) -> None:
        self.write("mihomo/ipcidr/custom_direct.yaml", "behavior: ipcidr\npayload:\n  - '10.0.0.0/8'\n")
        result = self.run_validator("validate_rules.py")
        self.assertEqual(1, result.returncode)
        self.assertIn("会被 domain 与 ipcidr 同时产出", result.stdout)

    def test_domain_behavior_mismatch_fails(self) -> None:
        self.write("mihomo/domain/custom_direct.yaml", "behavior: ipcidr\npayload:\n  - '.example.com'\n")
        result = self.run_validator("validate_rules.py")
        self.assertEqual(1, result.returncode)
        self.assertIn("behavior 应为 'domain'", result.stdout)

    def test_domain_url_is_rejected_with_actionable_hint(self) -> None:
        self.write("mihomo/domain/custom_direct.yaml", "behavior: domain\npayload:\n  - 'https://example.com/path'\n")
        result = self.run_validator("validate_rules.py")
        self.assertEqual(1, result.returncode)
        self.assertIn("看起来是 URL", result.stdout)

    def test_uppercase_domain_warns_but_passes(self) -> None:
        self.write("mihomo/domain/custom_direct.yaml", "behavior: domain\npayload:\n  - '.Example.com'\n")
        result = self.run_validator("validate_rules.py")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("建议改成小写", result.stdout)

    def test_noncanonical_cidr_warns_but_passes(self) -> None:
        self.write("mihomo/ipcidr/custom_direct_ip.yaml", "behavior: ipcidr\npayload:\n  - '192.168.0.1/24'\n")
        result = self.run_validator("validate_rules.py")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("主机位不为 0", result.stdout)

    def test_keep_entry_shadowed_by_source_warns(self) -> None:
        self.write(".github/keep-rulesets.txt", "custom_direct\n")
        result = self.run_validator("validate_rules.py")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("已有源文件，keep 条目不生效", result.stdout)

    def test_manual_valid_binaries_pass(self) -> None:
        (self.root / "manual-rules/mihomo/third_party.mrs").write_bytes(b"\x28\xb5\x2f\xfdpayload")
        (self.root / "manual-rules/singbox/third_party.srs").write_bytes(b"SRSpayload")
        result = self.run_validator("validate_manual_rules.py")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("手工成品 2 个", result.stdout)

    def test_manual_bad_magic_fails(self) -> None:
        (self.root / "manual-rules/mihomo/bad.mrs").write_bytes(b"not-zstd")
        result = self.run_validator("validate_manual_rules.py")
        self.assertEqual(1, result.returncode)
        self.assertIn("魔数不匹配", result.stdout)

    def test_manual_case_collision_fails(self) -> None:
        (self.root / "manual-rules/mihomo/Foo.mrs").write_bytes(b"\x28\xb5\x2f\xfdpayload")
        if (self.root / "manual-rules/mihomo/foo.mrs").exists():
            self.skipTest("当前文件系统大小写不敏感；Linux CI 会覆盖该分支")
        (self.root / "manual-rules/mihomo/foo.mrs").write_bytes(b"\x28\xb5\x2f\xfdpayload")
        result = self.run_validator("validate_manual_rules.py")
        self.assertEqual(1, result.returncode)
        self.assertIn("仅大小写不同", result.stdout)

    def test_manual_oversize_file_fails_before_reading_content(self) -> None:
        path = self.root / "manual-rules/mihomo/oversize.mrs"
        with path.open("wb") as stream:
            stream.truncate(95 * 1024 * 1024 + 1)
        result = self.run_validator("validate_manual_rules.py")
        self.assertEqual(1, result.returncode)
        self.assertIn("超过 95 MiB 发布上限", result.stdout)


if __name__ == "__main__":
    unittest.main()
