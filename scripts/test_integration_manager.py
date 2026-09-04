#!/usr/bin/env python3
"""Isolated tests for harness detection, configuration, and rollback."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from integration_manager import (
    HostPaths,
    apply_integrations,
    build_plan,
    detect_all,
    inspect_integrations,
    rollback_integrations,
)
from recommend_setup import recommend
from test_recommend_setup import CATALOG as MODEL_CATALOG, capabilities


ROOT = Path(__file__).resolve().parents[1]
INTEGRATION_CATALOG = json.loads(
    (ROOT / "recommendations" / "integration-catalog.json").read_text(encoding="utf-8")
)


class FakeRunner:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(command)
        return subprocess.CompletedProcess(command, 0, "configured\n", "")


class IntegrationManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.host = HostPaths(
            platform="windows",
            home=root / "home",
            appdata=root / "appdata",
            localappdata=root / "localappdata",
            programfiles=root / "programfiles",
        )
        self.host.home.mkdir(parents=True)
        self.commands = {
            "code": "C:/tools/code.exe",
            "cline": "C:/tools/cline.exe",
            "codex": "C:/tools/codex.exe",
            "opencode": "C:/tools/opencode.exe",
            "aider": "C:/tools/aider.exe",
            "zed": "C:/tools/zed.exe",
            "idea64": "C:/tools/idea64.exe",
        }
        self.extensions = {
            "saoudrizwan.claude-dev",
            "continue.continue",
            "rooveterinaryinc.roo-cline",
        }
        self.choice = recommend(MODEL_CATALOG, capabilities(24))["selected"]
        self.runner = FakeRunner()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def detections(self) -> list[dict]:
        return detect_all(
            INTEGRATION_CATALOG,
            self.host,
            runner=self.runner,
            injected_commands=self.commands,
            injected_extensions=self.extensions,
        )

    def test_detection_and_plan_report_automatic_and_guided_integrations(self) -> None:
        plan = build_plan(INTEGRATION_CATALOG, self.choice, self.detections())
        self.assertIn("vscode", plan["automatic"])
        self.assertIn("continue", plan["automatic"])
        self.assertIn("jetbrains", plan["automatic"])
        self.assertIn("roo-code", plan["guided"])
        self.assertNotIn("xcode", plan["detected"])

    def test_apply_preserves_existing_configuration_and_rollback_restores_it(self) -> None:
        continue_path = self.host.home / ".continue" / "config.yaml"
        continue_path.parent.mkdir(parents=True)
        continue_original = "name: Existing\nmodels:\n  - name: Existing Model\n    provider: openai\nrules:\n  - Keep me\n"
        continue_path.write_text(continue_original, encoding="utf-8")

        aider_path = self.host.home / ".aider.conf.yml"
        aider_original = "dark-mode: true\n"
        aider_path.write_text(aider_original, encoding="utf-8")

        zed_path = self.host.appdata / "Zed" / "settings.json"
        zed_path.parent.mkdir(parents=True)
        zed_original = json.dumps({"theme": "Existing", "language_models": {"ollama": {"custom": True}}}, indent=2) + "\n"
        zed_path.write_text(zed_original, encoding="utf-8")

        jetbrains_path = self.host.home / ".jetbrains" / "acp.json"
        jetbrains_path.parent.mkdir(parents=True)
        jetbrains_original = json.dumps({"agent_servers": {"Existing": {"command": "existing"}}}, indent=2) + "\n"
        jetbrains_path.write_text(jetbrains_original, encoding="utf-8")

        artifact = self.host.home / "artifact"
        result = apply_integrations(
            INTEGRATION_CATALOG,
            self.choice,
            self.detections(),
            self.host,
            artifact,
            runner=self.runner,
        )
        statuses = {item["id"]: item["status"] for item in result["results"]}
        self.assertEqual("PARTIAL", result["status"])
        self.assertEqual("PARTIAL", inspect_integrations(artifact)["status"])
        self.assertEqual("configured", statuses["continue"])
        self.assertEqual("configured", statuses["aider"])
        self.assertEqual("configured", statuses["zed"])
        self.assertEqual("configured", statuses["jetbrains"])
        self.assertEqual("guided", statuses["roo-code"])

        updated_continue = continue_path.read_text(encoding="utf-8")
        self.assertIn("Existing Model", updated_continue)
        self.assertIn("local-code:best", updated_continue)
        self.assertIn("Best — Qwen 3.5 9B (Q4_K_M)", updated_continue)
        self.assertIn("local-code:autocomplete", updated_continue)
        self.assertIn("local-code:embedding", updated_continue)
        updated_zed = json.loads(zed_path.read_text(encoding="utf-8"))
        self.assertEqual("Existing", updated_zed["theme"])
        self.assertTrue(updated_zed["language_models"]["ollama"]["custom"])
        registered = updated_zed["language_models"]["ollama"]["available_models"][-1]
        self.assertEqual("local-code:best", registered["name"])
        self.assertEqual("Best — Qwen 3.5 9B (Q4_K_M)", registered["display_name"])
        updated_jetbrains = json.loads(jetbrains_path.read_text(encoding="utf-8"))
        self.assertIn("Existing", updated_jetbrains["agent_servers"])
        self.assertIn("Local AI Tooling", updated_jetbrains["agent_servers"])

        rolled_back = rollback_integrations(artifact, runner=self.runner)
        self.assertEqual("ROLLED_BACK", rolled_back["status"])
        self.assertEqual(continue_original, continue_path.read_text(encoding="utf-8"))
        self.assertEqual(aider_original, aider_path.read_text(encoding="utf-8"))
        self.assertEqual(zed_original, zed_path.read_text(encoding="utf-8"))
        self.assertEqual(jetbrains_original, jetbrains_path.read_text(encoding="utf-8"))

    def test_json_with_comments_falls_back_to_guided_without_rewriting(self) -> None:
        zed_path = self.host.appdata / "Zed" / "settings.json"
        zed_path.parent.mkdir(parents=True)
        original = '{\n  // keep this comment\n  "theme": "Existing"\n}\n'
        zed_path.write_text(original, encoding="utf-8")
        artifact = self.host.home / "artifact"
        result = apply_integrations(
            INTEGRATION_CATALOG,
            self.choice,
            self.detections(),
            self.host,
            artifact,
            include={"zed"},
            runner=self.runner,
        )
        self.assertEqual("guided", result["results"][0]["status"])
        self.assertEqual(original, zed_path.read_text(encoding="utf-8"))

    def test_inline_yaml_falls_back_to_guided_without_duplicate_keys(self) -> None:
        continue_path = self.host.home / ".continue" / "config.yaml"
        continue_path.parent.mkdir(parents=True)
        original = "name: Existing\nversion: 1.0.0\nschema: v1\nmodels: []\n"
        continue_path.write_text(original, encoding="utf-8")
        artifact = self.host.home / "artifact"
        result = apply_integrations(
            INTEGRATION_CATALOG,
            self.choice,
            self.detections(),
            self.host,
            artifact,
            include={"continue"},
            runner=self.runner,
        )
        self.assertEqual("guided", result["results"][0]["status"])
        self.assertEqual(original, continue_path.read_text(encoding="utf-8"))

    def test_unknown_integration_id_is_rejected(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "Unknown integration IDs"):
            apply_integrations(
                INTEGRATION_CATALOG,
                self.choice,
                self.detections(),
                self.host,
                self.host.home / "artifact",
                include={"typo"},
                runner=self.runner,
            )

    def test_rollback_protects_files_changed_after_setup(self) -> None:
        artifact = self.host.home / "artifact"
        apply_integrations(
            INTEGRATION_CATALOG,
            self.choice,
            self.detections(),
            self.host,
            artifact,
            include={"continue"},
            runner=self.runner,
        )
        continue_path = self.host.home / ".continue" / "config.yaml"
        continue_path.write_text(continue_path.read_text(encoding="utf-8") + "# user change\n", encoding="utf-8")
        result = rollback_integrations(artifact, runner=self.runner)
        self.assertEqual("PARTIAL", result["status"])
        self.assertTrue(any(action["status"] == "manual" for action in result["actions"]))
        self.assertIn("# user change", continue_path.read_text(encoding="utf-8"))

    def test_cli_rollback_is_self_contained_without_a_recommendation_plan(self) -> None:
        artifact = self.host.home / "artifact"
        artifact.mkdir(parents=True)
        (artifact / "integrations-before.json").write_text(
            json.dumps({"files": [], "ollama_launch": [], "cline": None}) + "\n",
            encoding="utf-8",
        )
        result = subprocess.run(
            [
                "python",
                str(ROOT / "scripts" / "integration_manager.py"),
                "rollback",
                "--artifact-directory",
                str(artifact),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("ROLLED_BACK", json.loads(result.stdout)["status"])

    def test_cline_legacy_adapter_is_version_gated(self) -> None:
        database = self.host.appdata / "Code" / "User" / "globalStorage" / "state.vscdb"
        database.parent.mkdir(parents=True)
        database.touch()
        detections = self.detections()
        cline = next(entry for entry in detections if entry["id"] == "cline")
        artifact = self.host.home / "artifact"

        result = apply_integrations(
            INTEGRATION_CATALOG,
            self.choice,
            [cline],
            self.host,
            artifact,
            runner=self.runner,
        )
        self.assertEqual("configured", result["results"][0]["status"])
        self.assertEqual("ollama", self.runner.calls[-1][0])

        no_cli = dict(cline)
        no_cli["command_paths"] = {}
        guided_artifact = self.host.home / "guided-artifact"
        result = apply_integrations(
            INTEGRATION_CATALOG,
            self.choice,
            [no_cli],
            self.host,
            guided_artifact,
            runner=self.runner,
        )
        self.assertEqual("guided", result["results"][0]["status"])

        extension = self.host.home / ".vscode" / "extensions" / "saoudrizwan.claude-dev-4.1.6"
        extension.mkdir(parents=True)
        second_artifact = self.host.home / "second-artifact"
        result = apply_integrations(
            INTEGRATION_CATALOG,
            self.choice,
            [no_cli],
            self.host,
            second_artifact,
            runner=self.runner,
        )
        self.assertEqual("configured", result["results"][0]["status"])
        self.assertIn("configure-cline.py", self.runner.calls[-1][1])

    def test_existing_codex_profile_is_verified_without_relaunching(self) -> None:
        profile = self.host.home / ".codex" / "local-code.config.toml"
        profile.parent.mkdir(parents=True)
        profile.write_text(
            'model = "local-code:best"\nmodel_context_window = 196608\n',
            encoding="utf-8",
        )
        launcher = self.host.appdata / "npm" / "codex-local-code.ps1"
        launcher.parent.mkdir(parents=True)
        launcher.write_text("codex --oss\n", encoding="utf-8")
        codex = next(entry for entry in self.detections() if entry["id"] == "codex")

        result = apply_integrations(
            INTEGRATION_CATALOG,
            self.choice,
            [codex],
            self.host,
            self.host.home / "codex-artifact",
            runner=self.runner,
        )

        self.assertEqual("PASS", result["status"])
        self.assertEqual("configured", result["results"][0]["status"])
        self.assertEqual("verified local-code Codex profile", result["results"][0]["method"])
        self.assertFalse(any(call[:3] == ["ollama", "launch", "codex"] for call in self.runner.calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
