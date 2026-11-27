import importlib.util
import json
import tempfile
import unittest
from copy import deepcopy
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("eci_deliver", ROOT / "scripts" / "deliver.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.refs = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if attrs.get("href", "").startswith("#"):
            self.refs.add(attrs["href"][1:])


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.run = json.loads((ROOT / "tests" / "synthetic-run.json").read_text(encoding="utf-8"))

    def test_roundtrip_and_existing_delivery_protection(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "delivery"
            module.deliver(self.run, output)
            published = json.loads((output / "run.json").read_text(encoding="utf-8"))
            self.assertEqual(published["state"], "delivered")
            self.assertEqual(self.run["state"], "quality_ready")
            report = (output / "report.html").read_text(encoding="utf-8")
            self.assertIn("合成测试报告", report)
            self.assertIn("原文未说明", report)
            self.assertIn("未进行岗位间比较", report)
            self.assertIn("招聘有效性未知", report)
            links = LinkParser()
            links.feed(report)
            self.assertTrue(links.refs <= links.ids)
            before = (output / "run.json").read_bytes()
            with self.assertRaises(FileExistsError):
                module.deliver(self.run, output)
            self.assertEqual(before, (output / "run.json").read_bytes())

    def test_invalid_delivery_has_no_output(self):
        self.run["evidence"][0]["quote"] = "原文不存在的引用"
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "failed"
            with self.assertRaises(ValueError):
                module.deliver(self.run, output)
            self.assertFalse(output.exists())

    def test_missing_and_fabricated_references_rejected(self):
        self.run["jobs"][0]["fields"]["salary"] = {"value": "不能填造的薪资", "state": "stated", "evidence_ids": []}
        self.assertTrue(module.validate(self.run))
        self.run["jobs"][0]["fields"]["salary"]["evidence_ids"] = ["missing"]
        self.assertTrue(module.validate(self.run))

    def test_unknown_requires_null(self):
        self.run["jobs"][0]["fields"]["salary"]["value"] = "猜测值"
        self.assertTrue(module.validate(self.run))

    def test_unknown_personal_background_cannot_pass(self):
        self.run["jobs"][0]["requirement_checks"][0]["result"] = "met"
        self.assertTrue(module.validate(self.run))
        self.run["jobs"][0]["requirement_checks"][0]["user_fields"] = ["profile.attendance"]
        self.assertTrue(module.validate(self.run))
        self.run["profile"]["attendance"] = "用户表示每周可到岗4天"
        self.assertEqual(module.validate(self.run), [])

    def test_five_question_constraints_work_without_background(self):
        check = self.run["jobs"][0]["requirement_checks"][0]
        check.update(result="met", user_fields=["brief.constraints.attendance"])
        self.run["brief"]["constraints"]["attendance"] = "用户表示每周可到岗4天"
        self.assertEqual(module.validate(self.run), [])

    def test_expired_open_status_rejected(self):
        job = self.run["jobs"][0]
        self.run["sources"][0]["text"] += "\n招聘截止2026-11-01。"
        self.run["evidence"].append({"id": "e-deadline", "source_id": "s1", "quote": "招聘截止2026-11-01。", "locator": "追加行"})
        job.update(availability="open", availability_evidence_ids=["e-deadline"], deadline="2026-11-01", deadline_evidence_ids=["e-deadline"])
        self.assertTrue(module.validate(self.run))
        job["availability"] = "expired"
        self.assertEqual(module.validate(self.run), [])

    def test_partial_failure_preserves_valid_job(self):
        failed = deepcopy(self.run["sources"][0])
        failed.update(id="s2", status="login_required", text="", issue="需要用户登录；未取得正文")
        self.run["sources"].append(failed)
        self.assertEqual(module.validate(self.run), [])
        self.assertIn("需要用户登录", module.render(self.run))

    def test_missing_materials_cannot_be_delivered(self):
        self.run["jobs"] = []
        self.assertTrue(module.validate(self.run))

    def test_plan_permission_and_review_gate(self):
        for change in (lambda r: r["plan"].update(permission="pending"), lambda r: r.update(state="awaiting_confirmation"), lambda r: r["quality"]["salary"].update(passed=False)):
            run = deepcopy(self.run)
            change(run)
            self.assertTrue(module.validate(run))

    def test_conflicting_field_needs_both_sides(self):
        self.run["jobs"][0]["fields"]["salary"].update(state="conflicting", evidence_ids=["e-title"])
        self.assertTrue(module.validate(self.run))

    def test_bad_dates_and_duplicate_ids(self):
        self.run["sources"][0]["captured_at"] = "2026-11-31"
        self.assertTrue(module.validate(self.run))
        self.run["sources"][0]["captured_at"] = "2026-11-26"
        self.assertTrue(module.validate(self.run))
        self.run["sources"][0]["captured_at"] = "2026-11-25"
        self.run["evidence"].append(deepcopy(self.run["evidence"][0]))
        self.assertTrue(module.validate(self.run))

    def test_unsafe_url_and_html_escaped(self):
        self.run["sources"][0]["url"] = "javascript:alert(1)"
        self.assertTrue(module.validate(self.run))
        self.run["sources"][0]["url"] = None
        self.run["sources"][0]["title"] = '<script>alert("source")</script>'
        report = module.render(self.run)
        self.assertNotIn("<script>", report)
        self.assertIn("&lt;script&gt;", report)

    def test_synthetic_material_cannot_be_marked_real(self):
        self.run.update(data_mode="real")
        self.run["plan"].update(permission="user_authorized")
        self.assertTrue(module.validate(self.run))

    def test_two_jobs_and_career_reference_are_supported(self):
        second = deepcopy(self.run["jobs"][0])
        second.update(id="j2", usage="career_reference")
        self.run["jobs"].append(second)
        self.assertEqual(module.validate(self.run), [])
        self.assertIn("长期职业参考", module.render(self.run))
        self.assertNotIn("本次只有一条岗位", module.render(self.run))

    def test_closed_and_expired_records_are_historical(self):
        for availability in ("closed", "expired"):
            job = deepcopy(self.run["jobs"][0])
            job["availability"] = availability
            grouped = module.group_jobs([job])
            self.assertEqual(list(grouped), ["职业参考与历史记录"])

    def test_preferred_gap_does_not_become_hard_conflict(self):
        check = self.run["jobs"][0]["requirement_checks"][0]
        check.update(strength="preferred", result="conflict")
        self.assertIn("实习线索：有效性待核实", module.group_jobs(self.run["jobs"]))
        check["strength"] = "required"
        self.assertIn("存在硬性条件冲突", module.group_jobs(self.run["jobs"]))

    def test_explicit_source_scope_rejects_unrelated_evidence(self):
        source = deepcopy(self.run["sources"][0])
        source["id"] = "unrelated"
        self.run["sources"].append(source)
        self.run["evidence"][0]["source_id"] = "unrelated"
        self.run["jobs"][0]["source_ids"] = ["s1"]
        self.assertTrue(module.validate(self.run))

    def test_evidence_cannot_postdate_review(self):
        self.run["jobs"][0]["checked_at"] = "2026-11-24"
        self.assertTrue(module.validate(self.run))

    def test_malformed_url_returns_validation_error(self):
        self.run["sources"][0]["url"] = "https://[broken"
        self.assertTrue(module.validate(self.run))

    def test_report_shows_constraints_and_separate_groups(self):
        self.run["brief"]["constraints"]["城市"] = "只考虑用户指定城市"
        second = deepcopy(self.run["jobs"][0])
        second.update(id="old", availability="closed")
        self.run["jobs"].append(second)
        report = module.render(self.run)
        self.assertIn("只考虑用户指定城市", report)
        self.assertIn("职业参考与历史记录", report)
        self.assertIn("资料检查", report)

    def decision(self, verdict="verify"):
        return {"job_id": "j1", "verdict": verdict, "reasons": ["职责与研究方向有关"], "unknowns": ["有效性和个人条件未确认"], "next_step": "先核实当前招聘状态", "evidence_ids": ["e-title"]}

    def test_decision_card_renders_with_evidence(self):
        self.run["decisions"] = [self.decision()]
        self.assertEqual(module.validate(self.run), [])
        self.assertIn("岗位取舍与下一步", module.render(self.run))
        self.assertIn("优先核实", module.render(self.run))

    def test_prepare_requires_open_status_and_met_hard_checks(self):
        self.run["decisions"] = [self.decision("prepare")]
        self.assertTrue(module.validate(self.run))
        job = self.run["jobs"][0]
        job.update(availability="open", availability_evidence_ids=["e-title"])
        self.assertTrue(module.validate(self.run))
        self.run["profile"]["attendance"] = "用户提供每周可到岗4天"
        job["requirement_checks"][0].update(result="met", user_fields=["profile.attendance"])
        self.assertEqual(module.validate(self.run), [])

    def test_unknown_and_duplicate_decision_jobs_rejected(self):
        self.run["decisions"] = [self.decision(), self.decision()]
        self.assertTrue(module.validate(self.run))
        self.run["decisions"] = [self.decision()]
        self.run["decisions"][0]["job_id"] = "missing"
        self.assertTrue(module.validate(self.run))

    def test_funnel_cannot_invent_increasing_shortlist(self):
        self.run["research"] = {"mode": "provided_only", "status": "not_started", "log": [], "next_steps": [], "funnel": {"discovered_candidates": 4, "reviewed_candidates": 3, "full_descriptions": 2, "shortlisted": 5}}
        self.assertTrue(module.validate(self.run))
        self.run["research"]["funnel"]["shortlisted"] = 1
        self.assertEqual(module.validate(self.run), [])
        self.assertIn("不是市场岗位总量", module.render(self.run))

    def test_coverage_requires_readable_source_for_checked(self):
        self.run["research"] = {"mode": "provided_only", "status": "not_started", "log": [], "next_steps": [], "coverage": [{"channel": "合成渠道", "status": "checked", "note": "只能记录真实覆盖", "source_ids": []}]}
        self.assertTrue(module.validate(self.run))
        self.run["research"]["coverage"][0]["source_ids"] = ["s1"]
        self.assertEqual(module.validate(self.run), [])
        self.assertIn("来源覆盖与缺口", module.render(self.run))
        self.assertIn("资料分析范围", module.render(self.run))

    def test_decision_cannot_cite_another_jobs_source(self):
        source = deepcopy(self.run["sources"][0])
        source["id"] = "other"
        self.run["sources"].append(source)
        self.run["evidence"].append({"id": "other-evidence", "source_id": "other", "quote": "合成测试", "locator": "合成文本"})
        self.run["jobs"][0]["source_ids"] = ["s1"]
        entry = self.decision()
        entry["evidence_ids"] = ["other-evidence"]
        self.run["decisions"] = [entry]
        self.assertTrue(module.validate(self.run))

    def test_failed_source_cannot_count_as_checked_channel(self):
        source = deepcopy(self.run["sources"][0])
        source.update(id="failed", status="failed", text="", issue="无法读取")
        self.run["sources"].append(source)
        self.run["research"] = {"mode": "provided_only", "status": "not_started", "log": [], "next_steps": [], "coverage": [{"channel": "失败渠道", "status": "checked", "note": "未读取正文", "source_ids": ["failed"]}]}
        self.assertTrue(module.validate(self.run))

    def test_known_past_deadline_cannot_remain_unknown(self):
        self.run["sources"][0]["text"] += "\n合成岗位截止：2026-11-20"
        self.run["evidence"].append({"id": "deadline-test", "source_id": "s1", "quote": "合成岗位截止：2026-11-20", "locator": "追加段落"})
        self.run["jobs"][0].update(deadline="2026-11-20", deadline_evidence_ids=["deadline-test"], availability="unknown")
        self.assertTrue(module.validate(self.run))
        self.run["jobs"][0]["availability"] = "expired"
        self.assertEqual(module.validate(self.run), [])

    def test_future_deadline_does_not_override_explicit_closure(self):
        self.run["sources"][0]["text"] += "\n合成岗位截止：2026-12-20；当前已关闭"
        self.run["evidence"].append({"id": "closed-test", "source_id": "s1", "quote": "合成岗位截止：2026-12-20；当前已关闭", "locator": "追加段落"})
        self.run["jobs"][0].update(deadline="2026-12-20", deadline_evidence_ids=["closed-test"], availability="closed", availability_evidence_ids=["closed-test"])
        self.assertEqual(module.validate(self.run), [])
        self.assertEqual(list(module.group_jobs(self.run["jobs"])), ["职业参考与历史记录"])


if __name__ == "__main__":
    unittest.main()
