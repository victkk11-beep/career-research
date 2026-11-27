"""Exercise user-facing commands in separate processes and external task folders."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="能源 skill ")
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.task = self.work / "任务 有空格"

    def command(self, script, *args, dependencies=True, expected=0):
        command = [sys.executable, "-X", "utf8"]
        if not dependencies:
            command.append("-S")
        result = subprocess.run(command + [str(ROOT / "scripts" / script), *map(str, args)],
                                cwd=self.work, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def initialize(self, mode="research_first", dependencies=True):
        self.command("task.py", "init", self.task, "--goal", "合成运行测试，无真实招聘结论", "--as-of", "2026-11-26", "--synthetic", "--mode", mode, dependencies=dependencies)

    def load(self):
        return json.loads((self.task / "run.json").read_text(encoding="utf-8"))

    def write(self, run):
        (self.task / "run.json").write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")

    def test_help_without_optional_dependencies(self):
        for script in ("task.py", "deliver.py"):
            self.command(script, "--help", dependencies=False)

    def test_no_jd_no_dependencies_keeps_progress_and_explains_delivery_limit(self):
        self.initialize(dependencies=False)
        self.assertEqual(self.load()["state"], "researching")
        self.command("task.py", "record-research", self.task, "--kind", "capability", "--channel", "合成环境", "--outcome", "unavailable", "--note", "模拟无联网，不代表真实检索", dependencies=False)
        run = self.load()
        run["research"].update(status="unavailable", next_steps=["换有联网工具的环境继续；JD仍为可选"])
        run["limitations"] = ["合成无联网环境，没有执行真实招聘检索"]
        self.write(run)
        self.command("task.py", "advance", self.task, "analyzing", "--note", "合成能力缺口说明", dependencies=False)
        run = self.load()
        for review in run["quality"].values():
            review.update(passed=True, note="合成能力缺口，无岗位或薪资结论")
        self.write(run)
        before = (self.task / "run.json").read_bytes()
        error = self.command("task.py", "advance", self.task, "quality_ready", "--note", "尝试校验", dependencies=False, expected=1)
        self.assertIn("jsonschema", error.stderr)
        self.assertIn("对话交付", error.stderr)
        self.assertEqual(before, (self.task / "run.json").read_bytes())
        self.command("task.py", "advance", self.task, "quality_ready", "--note", "依赖可用后继续")
        self.command("task.py", "deliver", self.task, "--out", self.work / "无网络说明")
        self.assertEqual(self.load()["state"], "delivered")
        self.assertEqual(self.load()["jobs"], [])

    def test_invalid_input_and_provided_only_do_not_change_task(self):
        self.initialize("provided_only")
        before = (self.task / "run.json").read_bytes()
        self.command("task.py", "import-source", self.task, "--file", self.work / "missing.txt", "--title", "不存在", expected=1)
        bad = self.work / "bad.json"
        bad.write_text("{", encoding="utf-8")
        self.command("task.py", "revise", self.task, "--file", bad, "--note", "错误格式", expected=1)
        self.command("task.py", "record-research", self.task, "--kind", "search", "--channel", "合成工具", "--query", "不应搜索", "--outcome", "searched", "--note", "资料限定", expected=1)
        self.assertEqual(before, (self.task / "run.json").read_bytes())

    def test_job_import_review_delivery_and_existing_output_protection(self):
        self.initialize("provided_only")
        fixture = json.loads((ROOT / "tests" / "synthetic-run.json").read_text(encoding="utf-8"))
        body = self.work / "合成 JD.txt"
        body.write_text(fixture["sources"][0]["text"], encoding="utf-8")
        result = self.command("task.py", "import-source", self.task, "--file", body, "--title", "合成资料", "--url", "https://example.com/job?keep=1")
        source_id = json.loads(result.stdout)
        run = self.load()
        for key in ("evidence", "jobs", "career_notes", "actions", "limitations"):
            run[key] = fixture[key]
        for evidence in run["evidence"]:
            evidence["source_id"] = source_id
        for job in run["jobs"]:
            job["source_ids"] = [source_id]
            job["checked_at"] = run["as_of"]
        self.write(run)
        self.command("task.py", "advance", self.task, "analyzing", "--note", "合成资料提取完成")
        run = self.load()
        run["quality"] = fixture["quality"]
        self.write(run)
        self.command("task.py", "advance", self.task, "quality_ready", "--note", "合成审核")
        out = self.work / "报告 输出"
        self.command("task.py", "deliver", self.task, "--out", out)
        before = (out / "report.html").read_bytes()
        self.command("deliver.py", ROOT / "tests" / "synthetic-run.json", "--out", out, expected=1)
        self.assertEqual(before, (out / "report.html").read_bytes())
        self.assertEqual(self.load()["state"], "delivered")
        self.assertTrue((out / "validation.json").exists())

    def test_corrupt_view_is_preserved_during_command_recovery(self):
        self.initialize(dependencies=False)
        damaged = b'{"interrupted":'
        (self.task / "run.json").write_bytes(damaged)
        self.command("task.py", "status", self.task, dependencies=False, expected=1)
        self.command("task.py", "recover", self.task, dependencies=False)
        self.command("task.py", "status", self.task, dependencies=False)
        self.assertEqual(self.load()["state"], "researching")
        self.assertTrue(any(p.read_bytes() == damaged for p in (self.task / "recovery-originals").rglob("*") if p.is_file()))


if __name__ == "__main__":
    unittest.main()
