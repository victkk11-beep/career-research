from copy import deepcopy
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import task


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "research"
        self.fixture = json.loads((ROOT / "tests/synthetic-run.json").read_text(encoding="utf-8"))
        self.text = Path(self.temp.name) / "source.txt"
        self.text.write_text(self.fixture["sources"][0]["text"], encoding="utf-8")

    def init(self, authorized=True):
        return task.initialize(self.directory, "合成闭环测试", "2026-11-25", "测试执行授权" if authorized else None, synthetic=authorized)

    def populate(self):
        source_id = task.import_source(self.directory, self.text, "合成测试JD")
        run = deepcopy(self.fixture)
        run.update(run_id=self.directory.name, state="extracting")
        run["sources"][0]["id"] = source_id
        for evidence in run["evidence"]:
            evidence["source_id"] = source_id
        run["jobs"][0]["source_ids"] = [source_id]
        task.atomic_write(self.directory / "run.json", run)
        return run

    def ready(self):
        self.init()
        run = self.populate()
        task.advance(self.directory, "analyzing", "提取已完成")
        analyzed = task.read_json(self.directory / "run.json")
        analyzed["quality"] = deepcopy(run["quality"])
        task.atomic_write(self.directory / "run.json", analyzed)
        task.advance(self.directory, "quality_ready", "五项语义自检完成")

    def test_complete_task_and_reload(self):
        self.ready()
        output = Path(self.temp.name) / "delivery"
        task.publish_local(self.directory, output)
        self.assertEqual(task.status(self.directory)["state"], "delivered")
        self.assertEqual(task.status(self.directory)["changed_or_missing_source_ids"], [])
        self.assertTrue((output / "report.html").exists())
        self.assertEqual(task.read_json(output / "run.json")["run_id"], self.directory.name)

    def test_pending_authorization_blocks_import(self):
        self.init(authorized=False)
        with self.assertRaises(ValueError):
            task.import_source(self.directory, self.text, "JD")
        task.authorize(self.directory, "用户已明确要求执行")
        self.assertEqual(task.status(self.directory)["state"], "researching")
        task.import_source(self.directory, self.text, "JD")

    def test_same_source_import_does_not_repeat(self):
        self.init()
        first = task.import_source(self.directory, self.text, "JD")
        revision = task.status(self.directory)["revision"]
        second = task.import_source(self.directory, self.text, "JD")
        self.assertEqual(first, second)
        self.assertEqual(task.status(self.directory)["sources"], 1)
        self.assertEqual(task.status(self.directory)["revision"], revision)

    def test_new_source_invalidates_review(self):
        self.ready()
        self.text.write_text("【合成测试资料】第二份资料", encoding="utf-8")
        task.import_source(self.directory, self.text, "第二份JD")
        run = task.read_json(self.directory / "run.json")
        self.assertEqual(run["state"], "extracting")
        self.assertTrue(all(not review["passed"] for review in run["quality"].values()))

    def test_no_jobs_cannot_advance_to_analysis_or_delivery(self):
        self.init()
        task.import_source(self.directory, self.text, "JD")
        with self.assertRaises(ValueError):
            task.advance(self.directory, "analyzing", "没有岗位")
        with self.assertRaises(ValueError):
            task.advance(self.directory, "delivered", "不能跳过审核")
        with self.assertRaises(ValueError):
            task.publish_local(self.directory, Path(self.temp.name) / "should-not-exist")

    def test_changed_raw_source_blocks_delivery(self):
        self.ready()
        run = task.read_json(self.directory / "run.json")
        run["sources"][0]["text"] += "改写"
        task.atomic_write(self.directory / "run.json", run)
        self.assertTrue(task.status(self.directory)["changed_or_missing_source_ids"])
        with self.assertRaises(ValueError):
            task.publish_local(self.directory, Path(self.temp.name) / "should-not-exist")

    def test_changed_source_provenance_blocks_delivery(self):
        self.ready()
        original = task.read_json(self.directory / "run.json")
        for key, replacement in (("url", "https://example.com/another-job"), ("title", "替换标题"),
                                 ("captured_at", "2026-11-24"), ("published_at", "2026-11-23")):
            with self.subTest(key=key):
                changed = deepcopy(original)
                changed["sources"][0][key] = replacement
                task.atomic_write(self.directory / "run.json", changed)
                self.assertTrue(task.status(self.directory)["changed_or_missing_source_ids"])
                with self.assertRaises(ValueError):
                    task.publish_local(self.directory, Path(self.temp.name) / "should-not-exist")
        task.atomic_write(self.directory / "run.json", original)
        self.assertFalse(task.status(self.directory)["changed_or_missing_source_ids"])

    def test_legacy_manifest_without_dates_remains_readable(self):
        self.ready()
        path = self.directory / "task.json"
        record = task.read_json(path)
        for item in record["input_manifest"]:
            item.pop("published_at", None)
            item.pop("captured_at", None)
        task.atomic_write(path, record)
        self.assertFalse(task.status(self.directory)["changed_or_missing_source_ids"])

    def test_recover_inconsistent_pair_preserves_damaged_files(self):
        self.init()
        task.import_source(self.directory, self.text, "JD")
        run = task.read_json(self.directory / "run.json")
        run["state"] = "needs_review"
        task.atomic_write(self.directory / "run.json", run)
        with self.assertRaises(ValueError):
            task.status(self.directory)
        self.assertIn("已恢复", task.recover(self.directory))
        self.assertEqual(task.status(self.directory)["state"], "extracting")
        self.assertEqual(len(list((self.directory / "recovery-originals").iterdir())), 2)
        self.assertIn("无需恢复", task.recover(self.directory))

    def test_existing_task_is_not_overwritten(self):
        self.init()
        before = (self.directory / "run.json").read_bytes()
        with self.assertRaises(FileExistsError):
            self.init()
        self.assertEqual(before, (self.directory / "run.json").read_bytes())

    def test_cli_status_and_rejected_transition_exit_code(self):
        self.ready()
        result = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts/task.py"), "status", str(self.directory)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["state"], "quality_ready")
        blocked = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts/task.py"), "advance", str(self.directory), "delivered", "--note", "不能绕过交付检查"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(blocked.returncode, 1)
        self.assertEqual(task.status(self.directory)["state"], "quality_ready")

    def test_authorized_start_does_not_require_a_jd(self):
        self.init()
        self.assertEqual(task.status(self.directory)["state"], "researching")
        self.assertEqual(task.status(self.directory)["sources"], 0)

    def test_provided_only_mode_respects_no_search_scope(self):
        task.initialize(self.directory, "只分析提供资料", "2026-11-25", "用户明确要求", mode="provided_only")
        self.assertEqual(task.status(self.directory)["state"], "awaiting_materials")

    def test_zero_result_research_can_deliver_without_fabricating_a_job(self):
        self.init()
        run = task.read_json(self.directory / "run.json")
        run["research"].update(status="completed", log=[{"query": "合成检索词", "channel": "模拟搜索工具", "outcome": "no_results", "note": "合成用例：未取得可验证岗位"}], next_steps=["建议扩大或调整已授权研究范围"])
        run["limitations"] = ["合成零结果流程，不是实际市场结论"]
        task.atomic_write(self.directory / "run.json", run)
        task.advance(self.directory, "analyzing", "已有零结果调研记录")
        run = task.read_json(self.directory / "run.json")
        run["quality"] = deepcopy(self.fixture["quality"])
        task.atomic_write(self.directory / "run.json", run)
        task.advance(self.directory, "quality_ready", "确认没有虚构岗位")
        output = task.publish_local(self.directory, Path(self.temp.name) / "discovery")
        report = (output / "report.html").read_text(encoding="utf-8")
        self.assertIn("本轮未取得可验证岗位", report)
        self.assertNotIn("本次只有一条岗位", report)
        self.assertEqual(task.read_json(output / "run.json")["jobs"], [])

    def test_no_network_is_disclosed_instead_of_faking_research(self):
        self.init()
        run = task.read_json(self.directory / "run.json")
        run["research"].update(status="unavailable", log=[{"query": None, "channel": "能力自检", "outcome": "unavailable", "note": "没有搜索工具，未执行检索"}], next_steps=["在具备联网能力的环境继续，提供JD仍为可选"])
        run["limitations"] = ["没有联网能力，不能交付当前招聘事实"]
        run["quality"] = deepcopy(self.fixture["quality"])
        run["state"] = "quality_ready"
        import deliver
        self.assertEqual(deliver.validate(run), [])
        self.assertIn("未执行网络检索", deliver.render(run))
        run["research"]["status"] = "completed"
        self.assertTrue(deliver.validate(run))

    def test_delivered_task_can_restart_active_research(self):
        self.ready()
        task.publish_local(self.directory, Path(self.temp.name) / "old")
        run = task.read_json(self.directory / "run.json")
        run["research"] = {"mode": "research_first", "status": "completed", "log": [], "next_steps": []}
        task.atomic_write(self.directory / "run.json", run)
        task.advance(self.directory, "researching", "用户要求继续检索")
        run = task.read_json(self.directory / "run.json")
        self.assertEqual(run["research"]["status"], "in_progress")
        self.assertTrue(all(not item["passed"] for item in run["quality"].values()))

    def test_existing_jobs_cannot_hide_incomplete_research(self):
        import deliver
        run = deepcopy(self.fixture)
        run["research"] = {"mode": "research_first", "status": "in_progress", "log": [], "next_steps": []}
        self.assertTrue(deliver.validate(run))
        run["research"].update(status="completed", log=[{"query": None, "channel": "能力自检", "outcome": "unavailable", "note": "实际未联网"}], next_steps=["需联网环境"])
        self.assertTrue(deliver.validate(run))

    def test_record_research_counts_real_operations(self):
        self.init()
        task.record_research(self.directory, "search", "合成搜索工具", "no_results", "模拟零结果", "示例词")
        task.record_research(self.directory, "read", "合成读取工具", "blocked", "模拟访问受限", "https://example.com/job")
        self.assertEqual(task.status(self.directory)["usage"], {"queries": 1, "detail_reads": 1})
        run = task.read_json(self.directory / "run.json")
        self.assertEqual(run["research"]["log"][0]["checked_at"], "2026-11-25")

    def test_capability_check_is_not_counted_as_search(self):
        self.init()
        task.record_research(self.directory, "capability", "环境检查", "unavailable", "没有联网工具")
        self.assertEqual(task.status(self.directory)["usage"]["queries"], 0)
        with self.assertRaises(ValueError):
            task.record_research(self.directory, "search", "搜索", "unavailable", "没有工具", "示例")

    def test_provided_only_does_not_allow_research_log(self):
        task.initialize(self.directory, "只分析资料", "2026-11-25", "用户指令", mode="provided_only")
        with self.assertRaises(ValueError):
            task.record_research(self.directory, "search", "搜索", "searched", "不能扩大范围", "示例")

    def test_revise_constraints_preserves_source_and_clears_judgments(self):
        self.ready()
        before = task.read_json(self.directory / "run.json")
        task.revise(self.directory, {"brief": {"constraints": {"city": "只考虑用户指定城市"}}}, "用户改变城市")
        after = task.read_json(self.directory / "run.json")
        self.assertEqual(after["sources"], before["sources"])
        self.assertEqual(after["actions"], [])
        self.assertFalse(any(value["passed"] for value in after["quality"].values()))
        self.assertTrue(all(check["result"] == "unknown" for job in after["jobs"] for check in job["requirement_checks"]))

    def test_next_day_invalidates_open_status_not_capture_date(self):
        self.ready()
        run = task.read_json(self.directory / "run.json")
        run["jobs"][0].update(availability="open", availability_evidence_ids=["e-title"])
        task.atomic_write(self.directory / "run.json", run)
        task.revise(self.directory, {}, "隔天继续，需核实状态", "2026-11-26")
        after = task.read_json(self.directory / "run.json")
        self.assertEqual(after["as_of"], "2026-11-26")
        self.assertEqual(after["jobs"][0]["availability"], "unknown")
        self.assertEqual(after["sources"][0]["captured_at"], "2026-11-25")

    def test_revise_rejects_backdating_and_unknown_fields(self):
        self.init()
        before = (self.directory / "run.json").read_bytes()
        with self.assertRaises(ValueError):
            task.revise(self.directory, {}, "不能倒退", "2026-11-24")
        with self.assertRaises(ValueError):
            task.revise(self.directory, {"brief": {"unknown_field": "x"}}, "不能改未知字段")
        self.assertEqual(before, (self.directory / "run.json").read_bytes())

    def test_old_research_round_cannot_prove_new_search_completed(self):
        self.init()
        task.record_research(self.directory, "search", "合成工具", "no_results", "旧查询", "旧词")
        task.revise(self.directory, {"brief": {"goal": "新的研究目标"}}, "用户修改研究目标")
        run = task.read_json(self.directory / "run.json")
        run["research"].update(status="completed", next_steps=["后续动作"])
        import deliver
        self.assertFalse(deliver.discovery_ready(run))
        task.record_research(self.directory, "search", "合成工具", "no_results", "新查询", "新词")
        run = task.read_json(self.directory / "run.json")
        run["research"].update(status="partial", next_steps=["后续动作"])
        self.assertTrue(deliver.discovery_ready(run))

    def test_revise_can_remove_optional_profile_and_constraint(self):
        self.init()
        task.revise(self.directory, {"profile": {"degree": "本科"}, "brief": {"constraints": {"city": "某市"}}}, "补充条件")
        task.revise(self.directory, {"profile": {"degree": None}, "brief": {"constraints": {"city": None}}}, "撤回选填信息")
        run = task.read_json(self.directory / "run.json")
        self.assertNotIn("degree", run["profile"])
        self.assertNotIn("city", run["brief"]["constraints"])

    def test_revise_clears_old_decision_cards(self):
        self.ready()
        run = task.read_json(self.directory / "run.json")
        run["decisions"] = [{"job_id": "j1", "verdict": "verify", "reasons": ["旧结论"], "unknowns": [], "next_step": "旧动作", "evidence_ids": ["e-title"]}]
        task.atomic_write(self.directory / "run.json", run)
        task.revise(self.directory, {"brief": {"priorities": ["城市优先"]}}, "用户调整优先级")
        self.assertNotIn("decisions", task.read_json(self.directory / "run.json"))

    def test_import_retains_original_query_parameters(self):
        self.init()
        url = "https://example.com/intern/123?pcm=pc_SearchList&batch=2027"
        sid = task.import_source(self.directory, self.text, "合成来源", url)
        run = task.read_json(self.directory / "run.json")
        self.assertEqual(run["sources"][0]["url"], url)
        self.assertEqual(task.import_source(self.directory, self.text, "合成来源", url), sid)

    def test_interrupted_checkpoint_recovers_and_accepts_next_write(self):
        for fail_name in ("run.json", "task.json"):
            with self.subTest(fail_name=fail_name), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp) / "task"
                task.initialize(directory, "合成", "2026-11-25", "授权", synthetic=True)
                original = task.atomic_write
                def interrupted(path, value):
                    if path.name == fail_name:
                        raise OSError("模拟中断")
                    return original(path, value)
                with patch.object(task, "atomic_write", side_effect=interrupted):
                    with self.assertRaises(OSError):
                        task.record_research(directory, "search", "模拟", "searched", "合成", "关键词")
                with self.assertRaises(ValueError):
                    task.status(directory)
                self.assertIn("已恢复", task.recover(directory))
                self.assertEqual(task.status(directory)["usage"]["queries"], 1)
                task.record_research(directory, "search", "模拟", "searched", "合成", "第二次")
                self.assertEqual(task.status(directory)["usage"]["queries"], 2)
                self.assertTrue(list((directory / "recovery-originals").iterdir()))

    def test_changed_major_starts_new_round_when_jobs_exist(self):
        self.ready()
        run = task.read_json(self.directory / "run.json")
        run["research"] = {"mode": "research_first", "status": "completed", "log": [{"query": "旧专业", "channel": "模拟", "outcome": "searched", "note": "旧范围"}], "next_steps": ["继续"]}
        task.atomic_write(self.directory / "run.json", run)
        task.revise(self.directory, {"profile": {"major": "会计"}}, "修改专业")
        run = task.read_json(self.directory / "run.json")
        self.assertEqual(run["state"], "researching")
        self.assertEqual(run["research"]["round_start"], 1)
        self.assertEqual(run["research"]["status"], "in_progress")
        self.assertTrue(run["jobs"])

    def test_ocr_import_preserves_locator_and_discloses_unverified_transcription(self):
        self.init()
        sid = task.import_source(self.directory, self.text, "合成扫描件", ocr_locator="第2页右侧")
        run = task.read_json(self.directory / "run.json")
        source = next(item for item in run["sources"] if item["id"] == sid)
        self.assertEqual(source["status"], "partial")
        self.assertIn("第2页右侧", source["locator"])
        self.assertIn("对照原图", source["issue"])
        with self.assertRaises(ValueError):
            task.import_source(self.directory, self.text, "合成扫描件")
        source["status"] = "readable"
        task.atomic_write(self.directory / "run.json", run)
        self.assertEqual(task.status(self.directory)["changed_or_missing_source_ids"], [sid])


if __name__ == "__main__":
    unittest.main()
