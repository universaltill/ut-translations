"""The AI translate workflow's security shape (ut-docs#7500), checked on the
YAML text like tests/test_ai_review_workflow.py: dark by default (schedule
gated on vars.AI_TRANSLATE_ENABLED, dispatch is a dry run unless `write`),
main only, GitHub-hosted, least privilege, pinned actions, each secret in
the env of the one step that needs it, no expression inside a shell script,
no pull_request trigger."""

import os
import re
import unittest

from test_workflow import ROOT, jobs, read, run_blocks

WF = os.path.join(ROOT, ".github", "workflows", "ai-translate.yml")


class AiTranslateWorkflow(unittest.TestCase):
    def setUp(self):
        self.text = read(WF)
        self.jobs = jobs(self.text)

    def steps(self, job):
        return re.split(r"\n      - ", self.jobs[job])[1:]

    def test_jobs(self):
        self.assertEqual(list(self.jobs), ["plan", "export", "translate", "apply"])
        self.assertIn("needs: plan", self.jobs["export"])
        self.assertIn("needs: [plan, export]", self.jobs["translate"])
        self.assertIn("needs: [plan, translate]", self.jobs["apply"])

    def test_triggers_are_dispatch_and_schedule_only(self):
        on = self.text.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
        self.assertEqual(re.findall(r"^  ([a-z_]+):", on, re.M), ["workflow_dispatch", "schedule"])
        self.assertNotIn("pull_request", on)
        self.assertNotIn("push:", on)
        self.assertEqual(sorted(re.findall(r"^      ([a-z_]+):", on, re.M)), ["component", "lang", "limit", "write"])
        self.assertRegex(on, r"write:\n(?:\s+.*\n)*?\s+default: false")
        self.assertEqual(len(re.findall(r"- cron: ", on)), 1)

    def test_schedule_is_dark_until_the_variable_is_true(self):
        plan = self.jobs["plan"]
        cond = re.search(r"^    if: (.*)$", plan, re.M).group(1)
        self.assertIn("github.event_name == 'workflow_dispatch' || vars.AI_TRANSLATE_ENABLED == 'true'", cond)
        self.assertIn("github.ref == 'refs/heads/main'", cond)
        # every later job needs plan and its outputs: skipped plan, skipped run
        for name in ("export", "translate", "apply"):
            self.assertRegex(self.jobs[name], r"needs: (plan|\[plan,)", name)
            self.assertIn("needs.plan.outputs.langs != '[]'", self.jobs[name], name)

    def test_least_privilege(self):
        self.assertRegex(self.text, r"\npermissions: \{\}\n")
        for name, job in self.jobs.items():
            perms = re.search(r"\n    permissions:\n((?:      .*\n)+)", job)
            self.assertIsNotNone(perms, name)
            self.assertEqual(perms.group(1).strip(), "contents: read", name)

    def test_main_only_and_github_hosted(self):
        for name, job in self.jobs.items():
            self.assertIn("runs-on: ubuntu-latest", job, name)
            self.assertIn("github.ref == 'refs/heads/main'", job, name)
            self.assertIn("timeout-minutes:", job, name)
        self.assertNotIn("self-hosted", self.text)
        self.assertNotIn("homelab", self.text)

    def test_actions_pinned_and_checkouts_keep_no_credential(self):
        uses = re.findall(r"uses: (\S+)", self.text)
        self.assertTrue(uses)
        for u in uses:
            self.assertRegex(u, r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")
        self.assertEqual(self.text.count("persist-credentials: false"), self.text.count("actions/checkout@"))

    def test_each_secret_only_in_the_one_step_that_needs_it(self):
        want = {"plan": [], "export": [], "translate": ["ANTHROPIC_API_KEY"], "apply": ["WEBLATE_TRANSLATOR_TOKEN"]}
        for job, secrets in want.items():
            self.assertEqual(re.findall(r"secrets\.(\w+)", self.jobs[job]), secrets, job)
            holding = [s for s in self.steps(job) if "secrets." in s]
            self.assertEqual(len(holding), len(secrets), job)
            for s in holding:
                self.assertRegex(s, r"\n        env:\n", job)
                self.assertIn("tools/translate_runner.py", s, job)
        self.assertEqual(re.findall(r"secrets\.(\w+)", self.text.split("\njobs:\n")[0]), [])
        self.assertEqual(sorted(set(re.findall(r"secrets\.(\w+)", self.text))),
                         ["ANTHROPIC_API_KEY", "WEBLATE_TRANSLATOR_TOKEN"])

    def test_environment_only_where_a_secret_is(self):
        for job in ("plan", "export"):
            self.assertNotIn("environment:", self.jobs[job], job)
        for job in ("translate", "apply"):
            self.assertIn("environment: ai-translate\n", self.jobs[job], job)

    def test_no_till_code_runs_anywhere(self):
        self.assertNotIn("universaltill/universal-till", self.text)
        self.assertNotIn("--till-source", self.text)

    def test_matrix_is_serial_and_built_from_the_validated_plan(self):
        for job in ("export", "translate", "apply"):
            self.assertIn("max-parallel: 1", self.jobs[job], job)
            self.assertIn("lang: ${{ fromJSON(needs.plan.outputs.langs) }}", self.jobs[job], job)
        self.assertEqual(self.text.count("fromJSON("), 3)

    def test_no_expression_inside_a_shell_script(self):
        for block in run_blocks(self.text):
            self.assertNotIn("${{", block, block)

    def test_dry_run_unless_write(self):
        apply = self.jobs["apply"]
        self.assertEqual(self.text.count("--write"), 2)  # the flag here, and the plan's --write input
        self.assertIn('if [ "$WRITE" = "true" ]; then args+=(--write); fi', apply)
        self.assertIn("WRITE: ${{ needs.plan.outputs.write }}", apply)
        self.assertIn('--event "$EVENT" --enabled "$ENABLED"', apply)
        self.assertIn("ENABLED: ${{ vars.AI_TRANSLATE_ENABLED }}", apply)

    def test_export_is_anonymous(self):
        export = self.jobs["export"]
        self.assertNotIn("secrets.", export)
        self.assertNotIn("TOKEN", export)

    def test_audit_always_uploaded(self):
        apply = self.jobs["apply"]
        self.assertIn("!cancelled()", apply)
        self.assertIn("needs.translate.result == 'failure'", apply)
        last = self.steps("apply")[-1]
        self.assertIn("actions/upload-artifact@", last)
        self.assertIn("if: always()", last)

    def test_codeowners_cover_it(self):
        owners = read(os.path.join(ROOT, ".github", "CODEOWNERS"))
        for path in ("/.github/workflows/ai-translate.yml", "/tools/translate_runner.py",
                     "/tests/test_ai_translate_workflow.py", "/tests/test_translate_runner.py"):
            self.assertRegex(owners, rf"(?m)^{re.escape(path)} @\w+")


if __name__ == "__main__":
    unittest.main()
