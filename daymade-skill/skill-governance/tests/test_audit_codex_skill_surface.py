import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_codex_skill_surface.py"
)


def skill_text(name: str, description: str) -> str:
    return (
        "---\n"
        f"name: {name}\n"
        "description: >-\n"
        f"  {description}\n"
        "---\n\n"
        f"# {name}\n"
    )


class CodexSkillSurfaceAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="skill_surface_audit_")
        self.root = Path(self.temporary.name)
        self.skills_root = self.root / "skills"
        self.skills_root.mkdir()
        self.config = self.root / "config.toml"
        self.config.write_text("", encoding="utf-8")
        self.manifest = self.root / "activation.json"
        self.manifest.write_text(
            json.dumps({"schema_version": 1, "active_skills": []}),
            encoding="utf-8",
        )
        self.inventory = self.root / "skills.json"
        self.skill_metadata: dict[Path, tuple[str, str]] = {}

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def write_skill(
        self,
        directory: str,
        name: str,
        description: str,
        *,
        content: str | None = None,
    ) -> Path:
        bundle = self.skills_root / directory
        bundle.mkdir(parents=True)
        skill_file = bundle / "SKILL.md"
        skill_file.write_text(
            content if content is not None else skill_text(name, description),
            encoding="utf-8",
        )
        self.skill_metadata[skill_file.resolve()] = (name, description)
        return skill_file

    def inventory_item(
        self,
        skill_file: Path,
        *,
        name: str | None = None,
        description: str | None = None,
        enabled: bool = True,
        scope: str = "user",
    ) -> dict:
        source_name, source_description = self.skill_metadata[skill_file.resolve()]
        return {
            "name": name or source_name,
            "description": description or source_description,
            "path": str(skill_file.resolve()),
            "enabled": enabled,
            "scope": scope,
        }

    def write_inventory(
        self,
        skills: list[dict],
        *,
        errors: list[dict] | None = None,
    ) -> None:
        self.inventory.write_text(
            json.dumps(
                {
                    "data": [
                        {
                            "cwd": str(self.root),
                            "skills": skills,
                            "errors": errors or [],
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

    def write_prompt(
        self,
        entries: list[tuple[str, str | None, Path]],
        *,
        extra_inventory: list[dict] | None = None,
        inventory_errors: list[dict] | None = None,
    ) -> Path:
        lines = [
            "<skills_instructions>",
            "## Skills",
            "### Skill roots",
            f"- `r0` = `{self.skills_root}`",
            "### Available skills",
        ]
        inventory: list[dict] = []
        for display_name, description, skill_file in entries:
            locator = f"r0/{skill_file.relative_to(self.skills_root).as_posix()}"
            detail = "" if description is None else f"{description} "
            lines.append(f"- {display_name}: {detail}(file: {locator})")
            inventory.append(self.inventory_item(skill_file))
        inventory.extend(extra_inventory or [])
        inventory = list({item["path"]: item for item in inventory}.values())
        self.write_inventory(inventory, errors=inventory_errors)
        lines.append("</skills_instructions>")
        prompt = self.root / "prompt.json"
        prompt.write_text(
            json.dumps([{"content": [{"text": "\n".join(lines)}]}]),
            encoding="utf-8",
        )
        return prompt

    def run_audit(
        self,
        prompt: Path,
        *extra: str,
        activation_manifest: Path | None = None,
        manifest_equals: bool = False,
    ) -> tuple[subprocess.CompletedProcess[str], dict]:
        manifest = self.manifest if activation_manifest is None else activation_manifest
        args = [
            sys.executable,
            str(SCRIPT),
            "--source-sync-script",
            os.environ.get("SKILL_AUDIT_TEST_SOURCE_OWNER", str(SCRIPT.parents[3] / "daymade-claude-code/claude-switch-models-setup/scripts/sync-local-skill-sources.py")),
            "--prompt-json",
            str(prompt),
            "--skills-json",
            str(self.inventory),
            "--config",
            str(self.config),
        ]
        if manifest_equals:
            args.append(f"--activation-manifest={manifest}")
        else:
            args.extend(["--activation-manifest", str(manifest)])
        args.extend(
            [
                "--agents-root",
                str(self.skills_root),
                "--cwd",
                str(self.root),
                "--json",
                *extra,
            ]
        )
        completed = subprocess.run(
            args,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            self.fail(
                f"audit emitted invalid JSON exit={completed.returncode}: "
                f"stdout={completed.stdout!r} stderr={completed.stderr!r}; {exc}"
            )
        return completed, payload

    def test_v1_v2_selectors_and_exclusion_precedence(self):
        alpha = self.write_skill("alpha", "alpha", "Alpha.")
        beta = self.write_skill("beta", "beta", "Beta.")
        prompt = self.write_prompt([("alpha", "Alpha.", alpha), ("beta", "Beta.", beta)])
        for version in (1, 2):
            with self.subTest(version=version):
                self.manifest.write_text(json.dumps({
                    "schema_version": version, "active_skills": ["excluded"],
                    "include_skills": ["alpha"], "legacy_codex_compat_skills": ["beta"],
                    "exclude_skills": ["excluded"],
                }))
                result, report = self.run_audit(prompt)
                self.assertEqual(result.returncode, 0, report)
                self.assertEqual(report["activation_manifest"]["active_names"], ["alpha", "beta"])

    def test_missing_v2_include_is_not_false_clean(self):
        alpha = self.write_skill("alpha", "alpha", "Alpha.")
        prompt = self.write_prompt([("alpha", "Alpha.", alpha)])
        self.manifest.write_text(json.dumps({
            "schema_version": 2, "active_skills": [], "include_skills": ["missing"],
        }))
        result, report = self.run_audit(prompt)
        self.assertEqual(result.returncode, 1, report)
        self.assertEqual(report["findings"]["active_missing_links"], ["missing"])

    def test_invalid_activation_never_reports_clean(self):
        alpha = self.write_skill("alpha", "alpha", "Alpha.")
        prompt = self.write_prompt([("alpha", "Alpha.", alpha)])
        cases = [
            {"schema_version": 999}, {"schema_version": True},
            {"schema_version": "2"}, {"active_skills": None},
            {"include_skills": None}, {"exclude_skills": "alpha"},
            {"include_skills": ["alpha", "alpha"]},
            {"include_skills": ["alpha"], "exclude_skills": ["alpha"]},
            {"active_marketplaces": ["unknown-market"]},
            {"legacy_codex_compat_skills": [" bad "]},
            {"claude_active_marketplaces": None},
        ]
        for delta in cases:
            with self.subTest(delta=delta):
                data = {"schema_version": 2, "active_skills": []}
                data.update(delta)
                self.manifest.write_text(json.dumps(data))
                result, report = self.run_audit(prompt)
                self.assertEqual(result.returncode, 2, report)
                self.assertEqual(report["status"], "invalid")
        self.manifest.write_text('{')
        result, report = self.run_audit(prompt)
        self.assertEqual(result.returncode, 2, report)

    def test_unknown_fields_follow_source_owner_contract(self):
        alpha = self.write_skill("alpha", "alpha", "Alpha.")
        prompt = self.write_prompt([("alpha", "Alpha.", alpha)])
        self.manifest.write_text(json.dumps({
            "schema_version": 2, "active_skills": ["alpha"],
            "unrecognized_test_field": {"opaque": True},
        }))
        result, report = self.run_audit(prompt)
        self.assertEqual(result.returncode, 0, report)
        self.assertEqual(report["activation_manifest"]["active_names"], ["alpha"])

    def test_missing_source_owner_is_invalid(self):
        alpha = self.write_skill("alpha", "alpha", "Alpha.")
        prompt = self.write_prompt([("alpha", "Alpha.", alpha)])
        result, report = self.run_audit(prompt, "--source-sync-script", str(self.root / "absent.py"))
        self.assertEqual(result.returncode, 2, report)

    def test_clean_surface_accepts_namespaced_display_name(self) -> None:
        first = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        second = self.write_skill("site", "site-building", "Builds sites.")
        prompt = self.write_prompt(
            [
                ("alpha", "Runs alpha workflows.", first),
                ("sites:site-building", "Builds sites.", second),
            ]
        )

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(payload["status"], "clean")
        self.assertEqual(payload["counts"]["visible"], 2)
        self.assertEqual(payload["findings"]["duplicate_display_names"], [])

    def test_locator_only_rows_preserve_metadata_loss_and_target_visibility(self) -> None:
        one = self.write_skill("first", "first", "Runs the first check.")
        two = self.write_skill("second", "second", "Runs the second check.")
        prompt = self.write_prompt([("tools:first", None, one), ("second", None, two)])
        result, report = self.run_audit(prompt)
        self.assertEqual(result.returncode, 1, report)
        self.assertEqual(report["status"], "pressure")
        self.assertEqual(report["counts"]["visible"], 2)
        self.assertEqual(report["counts"]["full_descriptions"], 0)
        self.assertEqual(report["counts"]["truncated_descriptions"], 2)
        self.assertEqual(report["findings"]["description_mismatches"], [])
        self.assertEqual(report["findings"]["enabled_missing_visible"], [])
        row = report["visible_skills"][0]
        self.assertEqual(row["display_name"], "tools:first")
        self.assertEqual(row["visible_description"], "")
        self.assertEqual(row["source_description"], "Runs the first check.")
        self.assertEqual(row["resolved_path"], str(one.resolve()))
        args = ("--required-only", "--summary", "--require-visible")
        success, present = self.run_audit(prompt, *args, "tools:first")
        self.assertEqual(success.returncode, 0, present)
        self.assertEqual(present["status"], "present")
        self.assertEqual(present["overall_status"], "pressure")
        failure, missing = self.run_audit(prompt, *args, "first")
        self.assertEqual(failure.returncode, 1, missing)
        self.assertEqual(missing["required_failures"], ["first"])

    def test_locator_only_and_described_rows_can_coexist(self) -> None:
        one = self.write_skill("first", "first", "One.")
        two = self.write_skill("second", "second", "Two.")
        prompt = self.write_prompt([("first", None, one), ("second", "Two.", two)])
        result, report = self.run_audit(prompt)
        self.assertEqual(result.returncode, 1, report)
        self.assertEqual(report["counts"]["full_descriptions"], 1)
        self.assertEqual(report["findings"]["truncated_descriptions"][0]["visible_chars"], 0)
        self.assertEqual(report["counts"]["truncated_descriptions"], 1)

    def test_locator_only_still_requires_valid_locator_and_inventory(self) -> None:
        first = self.write_skill("first", "first", "One.")
        self.write_skill("other", "other", "Two.")  # Real file omitted from the host inventory.
        prompt = self.write_prompt([("first", None, first)])
        original = prompt.read_text()
        for locator in ("", "r9/first/SKILL.md", "r0/other/SKILL.md", "r0/missing/SKILL.md"):
            with self.subTest(locator=locator):
                prompt.write_text(original.replace("r0/first/SKILL.md", locator))
                result, report = self.run_audit(prompt, "--require-visible", "first", "--required-only")
                self.assertEqual(result.returncode, 2, report)
                self.assertEqual(report["status"], "invalid")
        prompt.write_text(original)
        for description in (None, "", "   ", "missing-key"):
            with self.subTest(description=description):
                item = self.inventory_item(first)
                if description == "missing-key":
                    del item["description"]
                else:
                    item["description"] = description
                self.write_inventory([item])
                result, report = self.run_audit(prompt)
                self.assertEqual(result.returncode, 2, report)

    def test_catalog_uses_codex_parsed_yaml_metadata(self) -> None:
        cases = [
            (
                "inline-comment",
                "Runs alpha.",
                "---\nname: alpha\ndescription: Runs alpha. # note\n---\n",
            ),
            (
                "single-quote",
                "It's a Skill.",
                "---\nname: 'alpha'\ndescription: 'It''s a Skill.'\n---\n",
            ),
            (
                "continued-plain",
                "Runs alpha across continued plain lines.",
                "---\nname: alpha\ndescription: Runs alpha across\n  continued plain lines.\n---\n",
            ),
            (
                "literal-block",
                "Runs alpha. Verifies beta.",
                "---\nname: alpha\ndescription: |-\n  Runs alpha.\n  Verifies beta.\n---\n",
            ),
        ]
        for index, (label, description, content) in enumerate(cases):
            with self.subTest(label=label):
                skill_file = self.write_skill(
                    f"alpha-{index}", "alpha", description, content=content
                )
                prompt = self.write_prompt([("alpha", description, skill_file)])
                completed, payload = self.run_audit(prompt)
                self.assertEqual(completed.returncode, 0)
                self.assertEqual(payload["counts"]["full_descriptions"], 1)

    def test_codex_yaml_scan_error_is_invalid_evidence(self) -> None:
        skill_file = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        prompt = self.write_prompt(
            [("alpha", "Runs alpha workflows.", skill_file)],
            inventory_errors=[
                {"path": str(skill_file), "message": "invalid YAML frontmatter"}
            ],
        )

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 2)
        self.assertEqual(payload["status"], "invalid")

    def test_truncated_description_is_catalog_pressure(self) -> None:
        skill_file = self.write_skill(
            "alpha", "alpha", "Runs alpha workflows with recovery and verification."
        )
        prompt = self.write_prompt([("alpha", "Runs alpha workflows", skill_file)])

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(payload["status"], "pressure")
        self.assertEqual(payload["counts"]["truncated_descriptions"], 1)

    def test_non_prefix_description_mismatch_is_not_called_truncation(self) -> None:
        skill_file = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        prompt = self.write_prompt([("alpha", "Does something else.", skill_file)])

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(payload["counts"]["description_mismatches"], 1)
        self.assertEqual(payload["counts"]["truncated_descriptions"], 0)

    def test_duplicate_frontmatter_names_from_distinct_paths_are_reported(self) -> None:
        first = self.write_skill("one", "alpha", "Runs alpha workflows.")
        second = self.write_skill("two", "alpha", "Runs another alpha workflow.")
        prompt = self.write_prompt(
            [
                ("plugin-one:alpha", "Runs alpha workflows.", first),
                ("plugin-two:alpha", "Runs another alpha workflow.", second),
            ]
        )

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(len(payload["findings"]["duplicate_frontmatter_names"]), 1)

    def test_two_visible_aliases_of_one_source_are_catalog_pressure(self) -> None:
        source = self.write_skill("source", "alpha", "Runs alpha workflows.")
        first_bundle = self.skills_root / "first"
        second_bundle = self.skills_root / "second"
        first_bundle.symlink_to(source.parent, target_is_directory=True)
        second_bundle.symlink_to(source.parent, target_is_directory=True)
        prompt = self.write_prompt(
            [
                ("one:alpha", "Runs alpha workflows.", first_bundle / "SKILL.md"),
                ("two:alpha", "Runs alpha workflows.", second_bundle / "SKILL.md"),
            ]
        )

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(len(payload["findings"]["duplicate_source_entries"]), 1)

    def test_hidden_exact_path_can_share_source_with_visible_alias(self) -> None:
        source = self.write_skill("source", "alpha", "Runs alpha workflows.")
        visible_bundle = self.skills_root / "visible-alpha"
        visible_bundle.symlink_to(source.parent, target_is_directory=True)
        visible_skill = visible_bundle / "SKILL.md"
        self.config.write_text(
            textwrap.dedent(
                f"""
                [[skills.config]]
                path = {json.dumps(str(source))}
                enabled = false
                """
            ),
            encoding="utf-8",
        )
        prompt = self.write_prompt([("alpha", "Runs alpha workflows.", visible_skill)])

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(payload["findings"]["disabled_but_visible"], [])

    def test_disabled_exact_discovery_path_still_visible_is_drift(self) -> None:
        skill_file = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        self.config.write_text(
            textwrap.dedent(
                f"""
                [[skills.config]]
                path = {json.dumps(str(skill_file))}
                enabled = false
                """
            ),
            encoding="utf-8",
        )
        prompt = self.write_prompt([("alpha", "Runs alpha workflows.", skill_file)])

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(payload["findings"]["disabled_but_visible"], [str(skill_file)])

    def test_stale_disabled_path_is_pressure(self) -> None:
        skill_file = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        missing = self.skills_root / "missing" / "SKILL.md"
        self.config.write_text(
            textwrap.dedent(
                f"""
                [[skills.config]]
                path = {json.dumps(str(missing))}
                enabled = false
                """
            ),
            encoding="utf-8",
        )
        prompt = self.write_prompt([("alpha", "Runs alpha workflows.", skill_file)])

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(payload["findings"]["stale_disabled_paths"], [str(missing)])

    def test_broken_model_visible_locator_is_invalid(self) -> None:
        source = self.write_skill("source", "alpha", "Runs alpha workflows.")
        broken_bundle = self.skills_root / "broken"
        broken_bundle.symlink_to(self.skills_root / "gone", target_is_directory=True)
        broken_skill = broken_bundle / "SKILL.md"
        prompt = self.write_prompt([("alpha", "Runs alpha workflows.", source)])
        prompt_text = json.loads(prompt.read_text())[0]["content"][0]["text"]
        prompt_text = prompt_text.replace("r0/source/SKILL.md", "r0/broken/SKILL.md")
        prompt.write_text(
            json.dumps([{"content": [{"text": prompt_text}]}]), encoding="utf-8"
        )
        self.write_inventory(
            [
                {
                    "name": "alpha",
                    "description": "Runs alpha workflows.",
                    "path": str(broken_skill),
                    "enabled": True,
                    "scope": "user",
                }
            ]
        )

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 2)
        self.assertEqual(payload["status"], "invalid")

    def test_active_manifest_requires_the_direct_user_entry_to_be_visible(self) -> None:
        skill_file = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        self.manifest.write_text(
            json.dumps({"schema_version": 1, "active_skills": ["alpha"]}),
            encoding="utf-8",
        )
        prompt = self.write_prompt(
            [("plugin:alpha", "Runs alpha workflows.", skill_file)]
        )

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(payload["findings"]["active_missing_visible"], ["alpha"])

    def test_broken_activation_link_is_pressure(self) -> None:
        beta = self.write_skill("beta", "beta", "Runs beta workflows.")
        broken = self.skills_root / "alpha"
        broken.symlink_to(self.skills_root / "gone", target_is_directory=True)
        self.manifest.write_text(
            json.dumps({"schema_version": 1, "active_skills": ["alpha"]}),
            encoding="utf-8",
        )
        prompt = self.write_prompt([("beta", "Runs beta workflows.", beta)])

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(payload["findings"]["active_missing_links"], ["alpha"])

    def test_wrong_direct_activation_identity_is_pressure(self) -> None:
        skill_file = self.write_skill("alpha", "other", "Runs other workflows.")
        self.manifest.write_text(
            json.dumps({"schema_version": 1, "active_skills": ["alpha"]}),
            encoding="utf-8",
        )
        prompt = self.write_prompt([("other", "Runs other workflows.", skill_file)])

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(payload["findings"]["active_missing_links"], ["alpha"])

    def test_explicit_missing_manifest_is_invalid_for_both_cli_spellings(self) -> None:
        skill_file = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        prompt = self.write_prompt([("alpha", "Runs alpha workflows.", skill_file)])
        missing = self.root / "missing-activation.json"

        for equals_form in (False, True):
            with self.subTest(equals_form=equals_form):
                completed, payload = self.run_audit(
                    prompt,
                    activation_manifest=missing,
                    manifest_equals=equals_form,
                )
                self.assertEqual(completed.returncode, 2)
                self.assertEqual(payload["status"], "invalid")

    def test_enabled_inventory_entry_omitted_from_prompt_is_pressure(self) -> None:
        alpha = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        beta = self.write_skill("beta", "beta", "Runs beta workflows.")
        prompt = self.write_prompt(
            [("alpha", "Runs alpha workflows.", alpha)],
            extra_inventory=[self.inventory_item(beta)],
        )

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(
            [item["name"] for item in payload["findings"]["enabled_missing_visible"]],
            ["beta"],
        )

    def test_required_router_and_optional_count_ceiling_are_independent(self) -> None:
        router = self.write_skill("router", "router", "Routes cold skills.")
        prompt = self.write_prompt([("router", "Routes cold skills.", router)])

        completed, payload = self.run_audit(
            prompt, "--require-visible", "router", "--max-visible", "0"
        )

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(payload["findings"]["required_missing_visible"], [])
        self.assertTrue(payload["findings"]["max_visible_exceeded"])

    def test_missing_required_router_is_pressure(self) -> None:
        skill_file = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        prompt = self.write_prompt([("alpha", "Runs alpha workflows.", skill_file)])

        completed, payload = self.run_audit(prompt, "--require-visible", "router")

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(payload["findings"]["required_missing_visible"], ["router"])

    def test_missing_available_skills_section_is_invalid(self) -> None:
        skill_file = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        self.write_inventory([self.inventory_item(skill_file)])
        prompt = self.root / "bad-prompt.json"
        prompt.write_text(
            json.dumps([{"content": [{"text": "## Skills\n### Skill roots"}]}]),
            encoding="utf-8",
        )

        completed, payload = self.run_audit(prompt)

        self.assertEqual(completed.returncode, 2)
        self.assertEqual(payload["status"], "invalid")

    def test_catalog_with_prose_heading_mentions_keeps_cli_outcomes(self) -> None:
        skill_file = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        prompt = self.write_prompt([("alpha", "Runs alpha workflows.", skill_file)])
        catalog = json.loads(prompt.read_text())[0]["content"][0]["text"]
        mention = "Documentation refers to `### Available skills` in prose."
        for same_message in (False, True):
            with self.subTest(same_message=same_message):
                content = [{"text": mention + "\n" + catalog}] if same_message else [
                    {"text": mention}, {"text": catalog},
                ]
                prompt.write_text(json.dumps([{"content": content}]))
                for required, expected in (("alpha", 0), ("absent", 1)):
                    with self.subTest(required=required):
                        result, payload = self.run_audit(
                            prompt, "--require-visible", required,
                            "--required-only", "--summary",
                        )
                        self.assertEqual(result.returncode, expected, payload)
                        self.assertEqual(payload["exit_code"], expected)

    def test_prose_heading_mention_without_catalog_is_invalid(self) -> None:
        self.write_inventory([])
        prompt = self.root / "mention.json"
        prompt.write_text(json.dumps([{"content": [{
            "text": "Read the ### Available skills section before acting.",
        }]}]))
        result, payload = self.run_audit(prompt)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["status"], "invalid")
        self.assertIn("found 0", payload["error"])

    def test_duplicate_catalog_headings_are_invalid_in_one_or_two_messages(self) -> None:
        skill_file = self.write_skill("alpha", "alpha", "Runs alpha workflows.")
        prompt = self.write_prompt([("alpha", "Runs alpha workflows.", skill_file)])
        catalog = json.loads(prompt.read_text())[0]["content"][0]["text"]
        for content in (
            [{"text": catalog}, {"text": catalog}],
            [{"text": catalog + "\n" + catalog}],
        ):
            with self.subTest(content_blocks=len(content)):
                prompt.write_text(json.dumps([{"content": content}]))
                result, payload = self.run_audit(prompt)
                self.assertEqual(result.returncode, 2, payload)
                self.assertIn("found 2", payload["error"])

    def test_missing_empty_and_null_prompt_text_remain_invalid(self) -> None:
        self.write_inventory([])
        prompt = self.root / "missing-text.json"
        for content in ([], [{}], [{"text": ""}], [{"text": None}]):
            with self.subTest(content=content):
                prompt.write_text(json.dumps([{"content": content}]))
                result, payload = self.run_audit(prompt)
                self.assertEqual(result.returncode, 2, payload)
                self.assertEqual(payload["status"], "invalid")

    def test_empty_catalog_remains_invalid(self) -> None:
        prompt = self.write_prompt([])
        result, payload = self.run_audit(prompt)
        self.assertEqual(result.returncode, 2, payload)
        self.assertEqual(payload["status"], "invalid")


    def market_case(self, visible=True, link=True):
        source = self.write_skill("source/member", "actual-name", "Complete metadata.")
        self.control = self.write_skill("control", "control", "Control.")
        agents = self.skills_root / "active"
        agents.mkdir()
        if link:
            (agents / "actual-name").symlink_to(source.parent)
        self.manifest.write_text(json.dumps({
            "schema_version": 1, "active_skills": [], "active_marketplaces": ["daymade-skills"],
        }))
        source_inventory = self.root / "sources.json"
        source_inventory.write_text(json.dumps({"schema_version": 1, "marketplaces": {
            "daymade-skills": {"actual-name": {"source_dir": str(source.parent)}},
        }}))
        prompt = self.write_prompt(
            [("control", "Control.", self.control)] + (
                [("actual-name", "Complete metadata.", agents / "actual-name/SKILL.md")] if visible else []
            ),
        )
        options = ["--agents-root", str(agents), "--source-inventory-json", str(source_inventory)]
        return prompt, options, source, agents

    def test_market_member_present_and_missing_are_distinguished(self):
        prompt, options, _, agents = self.market_case()
        result, report = self.run_audit(prompt, *options, "--require-visible", "actual-name")
        self.assertEqual(result.returncode, 0, report)
        (agents / "actual-name").unlink()
        prompt = self.write_prompt([("control", "Control.", self.control)])
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 1, report)
        self.assertEqual(report["findings"]["active_missing_links"], ["actual-name"])

    def test_exact_disable_is_respected_but_source_disable_does_not_hide_alias(self):
        prompt, options, source, agents = self.market_case(visible=False)
        direct = agents / "actual-name/SKILL.md"
        self.config.write_text(f'[[skills.config]]\npath = "{direct}"\nenabled = false\n')
        self.write_inventory([self.inventory_item(self.control), self.inventory_item(source, enabled=False)])
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 0, report)
        self.assertEqual(report["active_disabled"], ["actual-name"])
        self.config.write_text(f'[[skills.config]]\npath = "{source}"\nenabled = false\n')
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 1, report)
        self.assertEqual(report["findings"]["active_missing_visible"], ["actual-name"])

    def selected_case(self):
        prompt, options, source, agents = self.market_case()
        alternate = self.write_skill("alternate", "actual-name", "Alternate.")
        preferred = "actual-name@daymade-skills"
        other = "actual-name@fixture-alternate"
        preferences = {"actual-name": {"prefer": preferred, "over": [other]}}
        self.manifest.write_text(json.dumps({
            "schema_version": 3, "active_skills": [],
            "active_marketplaces": ["daymade-skills", "fixture-alternate"],
            "source_preferences": preferences,
        }))
        member = {"source_dir": str(source.parent), "plugin_id": preferred}
        inventory = {"schema_version": 2, "source_preferences": preferences,
            "marketplaces": {"daymade-skills": {"actual-name": member},
                "fixture-alternate": {"actual-name": {"source_dir": str(alternate.parent), "plugin_id": other}}},
            "selected_skills": {"actual-name": member}}
        (self.root / "sources.json").write_text(json.dumps(inventory))
        return prompt, options, source, agents, alternate, inventory

    def test_v3_reuses_selected_identity_and_rejects_wrong_link(self):
        prompt, options, source, agents, alternate, _ = self.selected_case()
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 0, report)
        self.assertEqual(report["activation_manifest"]["expected_sources"], {"actual-name": str(source.resolve())})
        (agents / "actual-name").unlink()
        (agents / "actual-name").symlink_to(alternate.parent)
        prompt = self.write_prompt([("actual-name", "Alternate.", agents / "actual-name/SKILL.md")])
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 1, report)
        self.assertEqual(report["findings"]["active_missing_links"], ["actual-name"])

    def test_frozen_wrong_selected_and_matching_link_are_invalid(self):
        prompt, options, _, agents, alternate, inventory = self.selected_case()
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 0, report)
        inventory["selected_skills"]["actual-name"] = inventory["marketplaces"]["fixture-alternate"]["actual-name"]
        (self.root / "sources.json").write_text(json.dumps(inventory))
        (agents / "actual-name").unlink()
        (agents / "actual-name").symlink_to(alternate.parent)
        prompt = self.write_prompt([("actual-name", "Alternate.", agents / "actual-name/SKILL.md")])
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 2, report)
        self.assertEqual(report["status"], "invalid")
        self.assertIn("disagrees with activation policy", report["error"])

    def test_frozen_preferences_require_exact_registered_candidates(self):
        prompt, options, _, _, _, inventory = self.selected_case()
        del inventory["marketplaces"]["fixture-alternate"]
        (self.root / "sources.json").write_text(json.dumps(inventory))
        manifest = json.loads(self.manifest.read_text())
        manifest["active_marketplaces"] = ["daymade-skills"]
        self.manifest.write_text(json.dumps(manifest))
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 2, report)
        self.assertIn("unknown managed marketplace", report["error"])

        inventory["marketplaces"]["fixture-alternate"] = {}
        (self.root / "sources.json").write_text(json.dumps(inventory))
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 2, report)
        self.assertIn("candidate mismatch", report["error"])

    def test_v3_invalid_inventory_cannot_be_clean(self):
        prompt, options, _, _, _, inventory = self.selected_case()
        cases = [
            {"schema_version": 1}, {"schema_version": 999},
            {"selected_skills": None}, {"selected_skills": {}},
            {"source_preferences": {}},
            {"selected_skills": {"actual-name": {"source_dir": "/unregistered", "plugin_id": "x@daymade-skills"}}},
        ]
        for delta in cases:
            with self.subTest(delta=delta):
                (self.root / "sources.json").write_text(json.dumps({**inventory, **delta}))
                result, report = self.run_audit(prompt, *options)
                self.assertEqual(result.returncode, 2, report)

    def test_frozen_inventory_rejects_duplicate_keys(self):
        prompt, options, _, _, _, inventory = self.selected_case()
        (self.root / "sources.json").write_text(
            '{"marketplaces": {},' + json.dumps(inventory)[1:],
        )
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 2, report)
        self.assertIn("duplicate JSON key", report["error"])

    def test_frozen_audit_and_managed_apply_use_separate_source_authority(self):
        prompt, options, source, _, _, _ = self.selected_case()
        claude = self.root / ".claude"
        claude.mkdir()
        marker = claude / ".daymade-managed-sources"
        enrolled = json.dumps({"declaration": str(claude / "managed.json"), "sha256": "0" * 64})
        marker.write_text(enrolled, encoding="utf-8")
        marker.chmod(0o600)
        sync = Path(SCRIPT.parents[3] / "daymade-claude-code/claude-switch-models-setup"
                    / "scripts/sync-local-skill-sources.py")
        with patch.dict(os.environ, {"CLAUDE_BASE_DIR": str(claude)}):
            os.environ.pop("DAYMADE_MANAGED_SOURCE_FILE", None)
            result, report = self.run_audit(prompt, *options)
            self.assertEqual(result.returncode, 0, report)
            self.assertEqual(report["activation_manifest"]["expected_sources"],
                             {"actual-name": str(source.resolve())})

            result, report = self.run_audit(prompt, *options[:2])
            self.assertEqual(result.returncode, 2, report)
            self.assertIn("requires its declaration environment binding", report["error"])

            result = subprocess.run(
                [sys.executable, str(sync), "--apply", "--claude-dir", str(claude),
                 "--active-skills-manifest", str(self.manifest)],
                cwd=self.root, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("requires its declaration environment binding", result.stderr)
        self.assertEqual(list(claude.iterdir()), [marker])
        self.assertEqual(marker.read_bytes(), enrolled.encode())

    def test_v3_unknown_fields_follow_owner_rejection(self):
        prompt, options, _, _, _, _ = self.selected_case()
        manifest = json.loads(self.manifest.read_text())
        manifest["unknown_field"] = True
        self.manifest.write_text(json.dumps(manifest))
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 2, report)
        self.assertIn("unknown activation fields", report["error"])

    def test_v2_exclusion_removes_marketplace_member(self):
        prompt, options, _, _ = self.market_case(visible=False, link=False)
        manifest = json.loads(self.manifest.read_text())
        manifest.update(schema_version=2, exclude_skills=["actual-name"])
        self.manifest.write_text(json.dumps(manifest))
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 0, report)
        self.assertEqual(report["activation_manifest"]["active_names"], [])
        self.assertEqual(report["activation_manifest"]["expected_sources"], {})

    def test_missing_active_market_fails_instead_of_empty_success(self):
        prompt, options, _, _ = self.market_case()
        (self.root / "sources.json").write_text('{"schema_version":1,"marketplaces":{}}')
        result, report = self.run_audit(prompt, *options)
        self.assertEqual(result.returncode, 2, report)

    def test_required_gate_has_healthy_and_absent_controls(self):
        prompt, options, _, _ = self.market_case()
        result, report = self.run_audit(prompt, *options, "--require-visible", "actual-name", "--required-only")
        self.assertEqual(result.returncode, 0, report)
        result, report = self.run_audit(prompt, *options, "--require-visible", "missing-control", "--required-only")
        self.assertEqual(result.returncode, 1, report)
        self.assertEqual(report["required_status"], "missing")

    def test_locator_only_target_still_checks_declared_source(self):
        _, options, _, agents = self.market_case()
        wrong = self.write_skill("wrong", "actual-name", "Wrong source.")
        prompt = self.write_prompt([("actual-name", None, wrong)])
        result, report = self.run_audit(
            prompt, *options, "--require-visible", "actual-name", "--required-only"
        )
        self.assertEqual(result.returncode, 1, report)
        self.assertEqual(report["required_failures"], ["actual-name"])
        self.assertIn("actual-name", report["findings"]["active_missing_visible"])
        self.assertTrue((agents / "actual-name").is_symlink())

    def test_required_gate_rejects_visible_name_from_wrong_source(self):
        prompt, options, _, agents = self.market_case()
        wrong = self.write_skill("wrong", "actual-name", "Wrong implementation.")
        (agents / "actual-name").unlink()
        (agents / "actual-name").symlink_to(wrong.parent)
        prompt = self.write_prompt([("actual-name", "Wrong implementation.", agents / "actual-name/SKILL.md")])
        result, report = self.run_audit(prompt, *options, "--require-visible", "actual-name", "--required-only")
        self.assertEqual(result.returncode, 1, report)
        self.assertEqual(report["findings"]["active_missing_links"], ["actual-name"])

    def test_disabled_direct_path_still_binds_required_name_to_selected_source(self):
        _, options, source, agents, alternate, _ = self.selected_case()
        direct = agents / "actual-name/SKILL.md"
        self.config.write_text(f'[[skills.config]]\npath = "{direct}"\nenabled = false\n')
        alias = self.skills_root / "alias"
        alias.symlink_to(source.parent)
        required = [*options, "--require-visible", "actual-name", "--required-only"]
        for compact in (True, False):
            preferred_row = (
                "actual-name", None if compact else "Complete metadata.", alias / "SKILL.md"
            )
            wrong_row = ("actual-name", None if compact else "Alternate.", alternate)
            for case, rows, expected in (
                ("wrong source", [wrong_row], 1),
                ("another display name", [wrong_row, ("tools:actual-name", *preferred_row[1:])], 1),
                ("absent", [("control", "Control.", self.control)], 1),
                ("same source alias", [preferred_row], 0),
            ):
                with self.subTest(compact=compact, case=case):
                    visible = any(row[2].resolve() == source.resolve() for row in rows)
                    prompt = self.write_prompt(
                        rows, extra_inventory=[self.inventory_item(source, enabled=visible)]
                    )
                    result, report = self.run_audit(prompt, *required)
                    self.assertEqual(result.returncode, expected, report)
                    self.assertEqual(report["active_disabled"], ["actual-name"])
                    self.assertEqual(report["required_failures"], ["actual-name"] if expected else [])
                    summary, verdict = self.run_audit(prompt, *required, "--summary")
                    self.assertEqual(summary.returncode, expected, verdict)
                    self.assertEqual(verdict["status"], "missing" if expected else "present")

    def test_summary_target_success_remains_distinct_from_catalog_pressure(self):
        prompt, options, _, agents = self.market_case()
        prompt = self.write_prompt([
            ("control", "Con", self.control),
            ("actual-name", "Complete metadata.", agents / "actual-name/SKILL.md"),
        ])
        result, full = self.run_audit(
            prompt, *options, "--require-visible", "actual-name", "--required-only"
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(full["status"], "pressure")
        self.assertEqual(full["required_status"], "present")
        self.assertIn("activation_manifest", full)
        result, summary = self.run_audit(
            prompt, *options, "--require-visible", "actual-name", "--required-only", "--summary"
        )
        self.assertEqual(result.returncode, 0, summary)
        self.assertEqual(summary, {
            "schema_version": 1, "kind": "codex_skill_surface_summary",
            "status": "present", "exit_code": 0, "exit_scope": "required_names",
            "required_names": ["actual-name"], "required_failures": [],
            "overall_status": "pressure",
        })
        self.assertLess(len(result.stdout), 600)
        self.assertNotIn(str(self.root), result.stdout)

    def test_summary_missing_wrong_source_and_invalid_evidence_keep_exit_meanings(self):
        prompt, options, _, agents = self.market_case()
        for name in ("absent-control", "actual-name"):
            if name == "actual-name":
                wrong = self.write_skill("wrong-summary", "actual-name", "Wrong source.")
                (agents / name).unlink()
                (agents / name).symlink_to(wrong.parent)
                prompt = self.write_prompt([
                    ("control", "Control.", self.control),
                    (name, "Wrong source.", agents / name / "SKILL.md"),
                ])
            result, summary = self.run_audit(
                prompt, *options, "--require-visible", name, "--required-only", "--summary"
            )
            self.assertEqual(result.returncode, 1, summary)
            self.assertEqual(summary["status"], "missing")
            self.assertEqual(summary["exit_code"], 1)
            self.assertEqual(summary["required_failures"], [name])
        for invalid in ({}, {"data": None}, {"data": []}):
            self.inventory.write_text(json.dumps(invalid), encoding="utf-8")
            result, summary = self.run_audit(
                prompt, *options, "--require-visible", "actual-name", "--required-only", "--summary"
            )
            self.assertEqual(result.returncode, 2, summary)
            self.assertEqual(summary["status"], "invalid")
            self.assertEqual(summary["exit_code"], 2)
            self.assertIsNone(summary["required_failures"])
            self.assertIsNone(summary["overall_status"])
            self.assertTrue(summary["error"])

    def test_summary_human_output_and_argument_boundary(self):
        prompt, options, _, _ = self.market_case()
        args = [sys.executable, str(SCRIPT), "--prompt-json", str(prompt),
                "--source-sync-script", os.environ.get("SKILL_AUDIT_TEST_SOURCE_OWNER", str(SCRIPT.parents[3] / "daymade-claude-code/claude-switch-models-setup/scripts/sync-local-skill-sources.py")),
                "--skills-json", str(self.inventory), "--config", str(self.config),
                "--activation-manifest", str(self.manifest), "--cwd", str(self.root),
                *options, "--require-visible", "actual-name", "--required-only", "--summary"]
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertIn("Codex required Skills: present (exit 0)", result.stdout)
        self.assertNotIn("activation_manifest", result.stdout)
        result = subprocess.run([sys.executable, str(SCRIPT), "--summary"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--summary requires --required-only", result.stderr)


if __name__ == "__main__":
    unittest.main()
