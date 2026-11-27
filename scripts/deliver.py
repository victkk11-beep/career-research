"""Validate an agent-reviewed research dossier and publish a new local delivery."""

import argparse
import json
import os
import shutil
import sys
import tempfile
from collections import Counter
from copy import deepcopy
from datetime import date
from html import escape
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
LABELS = {"employer": "雇主", "employer_type": "企业类型（以来源为准）", "title": "岗位", "recruitment_type": "招聘类型", "responsibilities": "职责", "education_major": "学历与专业", "skills": "技能与优先条件", "location": "工作地点", "internship_schedule": "实习安排", "salary": "薪资原文", "working_conditions": "工作条件", "application": "申请方式"}
STATES = {"not_stated": "原文未说明", "unreadable": "无法读取", "conflicting": "来源冲突", "not_applicable": "不适用"}
STATUS = {"open": "有开放证据（见来源与核验日期）", "closed": "已关闭", "expired": "已过期", "unknown": "招聘有效性未知"}
USAGE = {"internship": "实习研究", "career_reference": "长期职业参考", "unknown": "用途待确认"}
RESULTS = {"met": "已满足", "conflict": "明确冲突", "unknown": "待确认"}
STRENGTHS = {"required": "硬性要求", "preferred": "优先条件", "unclear": "要求程度不清"}
SOURCE_STATES = {"readable": "已取得正文", "partial": "正文不完整", "login_required": "需要登录", "failed": "未取得正文"}


def discovery_ready(run):
    research = run.get("research", {})
    if not isinstance(research, dict) or not isinstance(research.get("log"), list) or any(not isinstance(item, dict) for item in research["log"]):
        return False
    if research.get("mode") not in ("research_first", "hybrid") or not research.get("log") or not research.get("next_steps"):
        return False
    start = research.get("round_start", 0)
    if not isinstance(start, int) or start < 0 or start >= len(research["log"]):
        return False
    outcomes = {item.get("outcome") for item in research["log"][start:]}
    state = research.get("status")
    if state == "unavailable":
        return outcomes <= {"unavailable"}
    return state in ("completed", "partial") and bool(outcomes & {"searched", "no_results", "blocked"})


def group_jobs(jobs):
    groups = {"已核实开放的实习": [], "实习线索：有效性待核实": [], "存在硬性条件冲突": [], "职业参考与历史记录": [], "用途待确认": []}
    for job in jobs:
        if job["availability"] in ("closed", "expired") or job["usage"] == "career_reference":
            label = "职业参考与历史记录"
        elif any(check["strength"] == "required" and check["result"] == "conflict" for check in job["requirement_checks"]):
            label = "存在硬性条件冲突"
        elif job["usage"] == "internship":
            label = "已核实开放的实习" if job["availability"] == "open" else "实习线索：有效性待核实"
        else:
            label = "用途待确认"
        groups[label].append(job)
    return {label: items for label, items in groups.items() if items}


def validate(run):
    try:
        from jsonschema import Draft202012Validator, FormatChecker
    except ImportError as error:
        raise ValueError("完整报告校验需要jsonschema 4.x；请按Skill目录的requirements.txt安装，或降级为注明未做程序校验的对话交付。当前任务已保留。") from error
    schema = json.loads((ROOT / "references" / "run.schema.json").read_text(encoding="utf-8"))
    errors = [f"{'/'.join(map(str, error.absolute_path)) or '/'}: {error.message}" for error in Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(run)]
    if errors:
        return errors
    if run["state"] != "quality_ready":
        errors.append("state: 仅quality_ready可交付")
    expected = "synthetic_test" if run["data_mode"] == "synthetic" else "user_authorized"
    if run["plan"]["permission"] != expected:
        errors.append("plan/permission: 缺少本模式的执行授权")
    for collection in ("sources", "evidence", "jobs"):
        if len({row["id"] for row in run[collection]}) != len(run[collection]):
            errors.append(f"{collection}: 编号重复")
    sources = {s["id"]: s for s in run["sources"]}
    evidence = {e["id"]: e for e in run["evidence"]}
    as_of = date.fromisoformat(run["as_of"])
    for source in sources.values():
        if date.fromisoformat(source["captured_at"]) > as_of:
            errors.append(f"source/{source['id']}: 获取日期晚于报告日期")
        if source["published_at"] and date.fromisoformat(source["published_at"]) > date.fromisoformat(source["captured_at"]):
            errors.append(f"source/{source['id']}: 发布日期晚于获取日期，须修正或解释为计划日期而非发布日期")
        if source["status"] in ("readable", "partial") and not source["text"].strip():
            errors.append(f"source/{source['id']}: 可读来源正文为空")
        if source["status"] != "readable" and not source["issue"]:
            errors.append(f"source/{source['id']}: 读取异常缺少原因")
        if source["url"]:
            try:
                parsed = urlparse(source["url"])
                valid_url = parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username and not parsed.password
                parsed.port
            except ValueError:
                valid_url = False
            if not valid_url:
                errors.append(f"source/{source['id']}: 需要不含账号密码的完整http/https链接")
        if run["data_mode"] == "real" and "【合成测试资料" in source["text"]:
            errors.append(f"source/{source['id']}: 合成资料不能标为真实")
    for item in evidence.values():
        source = sources.get(item["source_id"])
        if not source or source["status"] not in ("readable", "partial") or item["quote"] not in source["text"]:
            errors.append(f"evidence/{item['id']}: 引用不存在于可读原文")

    def check_refs(ids, path):
        if any(item not in evidence for item in ids):
            errors.append(f"{path}: 引用了不存在的证据")

    if not run["jobs"] and not discovery_ready(run):
        errors.append("jobs: 无岗位时须提供真实调研记录或能力缺口，才能交付调研说明")
    if run["jobs"] and not run["actions"]:
        errors.append("actions: 岗位研究必须给出关联岗位的下一步动作")
    if run.get("research", {}).get("mode") in ("research_first", "hybrid") and not discovery_ready(run):
        errors.append("research: 主动调研必须记录真实尝试、完成或部分完成状态及后续动作；未开始或进行中不能交付为完成结果")
    for job in run["jobs"]:
        prefix = f"job/{job['id']}"
        if date.fromisoformat(job["checked_at"]) > as_of:
            errors.append(f"{prefix}: 核验日期晚于报告日期")
        for name, fact in job["fields"].items():
            check_refs(fact["evidence_ids"], f"{prefix}/{name}")
            if fact["state"] == "conflicting" and (len(set(fact["evidence_ids"])) < 2 or not job["issues"]):
                errors.append(f"{prefix}/{name}: 冲突需要双方证据及问题说明")
        for name in ("employer", "title", "recruitment_type"):
            if job["fields"][name]["state"] != "stated":
                errors.append(f"{prefix}/{name}: 关键身份不明，先作为待处理线索")
        check_refs(job["availability_evidence_ids"], prefix + "/availability")
        check_refs(job["deadline_evidence_ids"], prefix + "/deadline")
        if job["deadline"] and not job["deadline_evidence_ids"]:
            errors.append(f"{prefix}: 截止日期缺少证据")
        if job["availability"] in ("open", "closed") and not job["availability_evidence_ids"]:
            errors.append(f"{prefix}: 开放或关闭状态缺少证据")
        deadline = date.fromisoformat(job["deadline"]) if job["deadline"] else None
        if job["availability"] == "open" and deadline and deadline < as_of:
            errors.append(f"{prefix}: 截止日期已过，不能标为在招")
        if job["availability"] == "unknown" and deadline and deadline < as_of:
            errors.append(f"{prefix}: 已知截止日期已过，不能继续作为有效性待核实的当前机会；核对口径后标过期或关闭")
        if job["availability"] == "expired" and (not deadline or deadline >= as_of):
            errors.append(f"{prefix}: 过期状态需要早于报告日期的截止日期")
        for check in job["requirement_checks"]:
            check_refs(check["evidence_ids"], prefix + "/requirement_checks")
            supplied = {"profile." + key for key in run["profile"]} | {"brief.constraints." + key for key in run["brief"]["constraints"]}
            if any(key not in supplied for key in check["user_fields"]):
                errors.append(f"{prefix}: 引用了未提供的个人信息")
            if check["result"] != "unknown" and not check["user_fields"]:
                errors.append(f"{prefix}: 确定个人匹配结论缺少用户条件依据")
        refs = set(job["availability_evidence_ids"] + job["deadline_evidence_ids"])
        for fact in job["fields"].values():
            refs.update(fact["evidence_ids"])
        for check in job["requirement_checks"]:
            refs.update(check["evidence_ids"])
        for source_id in job.get("source_ids", []):
            if source_id not in sources:
                errors.append(f"{prefix}: 岗位来源编号不存在")
        for ref in refs:
            item = evidence.get(ref)
            source = sources.get(item["source_id"]) if item else None
            if source and job.get("source_ids") and source["id"] not in job["source_ids"]:
                errors.append(f"{prefix}: 引用了该岗位来源范围外的证据")
            if source and date.fromisoformat(source["captured_at"]) > date.fromisoformat(job["checked_at"]):
                errors.append(f"{prefix}: 使用了晚于资料检查日期才取得的证据")
    job_ids = {j["id"] for j in run["jobs"]}
    research = run.get("research", {})
    funnel = research.get("funnel")
    if funnel and not (funnel["shortlisted"] <= funnel["full_descriptions"] <= funnel["reviewed_candidates"] <= funnel["discovered_candidates"]):
        errors.append("research/funnel: 去重候选、快筛、正文与短名单计数顺序矛盾")
    for channel in research.get("coverage", []):
        if any(key not in sources for key in channel["source_ids"]):
            errors.append("research/coverage: 来源覆盖引用不存在")
        if channel["status"] == "checked" and not channel["source_ids"]:
            errors.append("research/coverage: 已核查渠道需关联实际来源；仅查过搜索摘要应标partial")
        if channel["status"] == "checked" and any(sources.get(key, {}).get("status") not in ("readable", "partial") for key in channel["source_ids"]):
            errors.append("research/coverage: 未读到正文的来源不能标已核查")
    jobs = {job["id"]: job for job in run["jobs"]}
    seen_decisions = set()
    for decision in run.get("decisions", []):
        job = jobs.get(decision["job_id"])
        if not job or decision["job_id"] in seen_decisions:
            errors.append("decisions: 岗位编号不存在或决策重复")
            continue
        seen_decisions.add(decision["job_id"])
        check_refs(decision["evidence_ids"], "decisions")
        assigned = job["availability_evidence_ids"] + job["deadline_evidence_ids"]
        assigned += [key for fact in job["fields"].values() for key in fact["evidence_ids"]]
        assigned += [key for check in job["requirement_checks"] for key in check["evidence_ids"]]
        allowed_sources = set(job.get("source_ids", [])) or {evidence[key]["source_id"] for key in assigned if key in evidence}
        if any(key in evidence and evidence[key]["source_id"] not in allowed_sources for key in decision["evidence_ids"]):
            errors.append("decisions: 取舍依据超出该岗位来源范围")
        if decision["verdict"] == "prepare":
            required = [check for check in job["requirement_checks"] if check["strength"] == "required"]
            if job["usage"] != "internship" or job["availability"] != "open" or not required or any(check["result"] != "met" for check in required):
                errors.append("decisions: 进入实习投递准备需有当前开放依据及已满足的硬条件核对")
    for name in ("actions", "career_notes"):
        for note in run[name]:
            if any(job_id not in job_ids for job_id in note["job_ids"]):
                errors.append(f"{name}: 关联了不存在的岗位")
    return errors


def render(run):
    esc = lambda value: escape(str(value))
    evidence = {item["id"]: item for item in run["evidence"]}
    evidence_indexes = {key: index for index, key in enumerate(evidence)}
    source_indexes = {source["id"]: index for index, source in enumerate(run["sources"])}
    def refs(ids):
        return " ".join(f'<a href="#e{evidence_indexes[key]}">[{esc(key)}]</a>' for key in ids)
    def fact_text(fact):
        value = fact["value"] if fact["state"] == "stated" else STATES[fact["state"]]
        return esc(value) + ("<br><small>" + refs(fact["evidence_ids"]) + "</small>" if fact["evidence_ids"] else "")

    parts = ['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Career Research · 职业研究 研究交付</title>',
             '<style>body{max-width:1100px;margin:40px auto;padding:0 24px;font:16px/1.7 system-ui;color:#19342e;background:#fafbf9}h1,h2{line-height:1.3}table{border-collapse:collapse;width:100%;margin:20px 0}th,td{border:1px solid #cbd8ce;padding:10px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#e8efe8}blockquote{border-left:4px solid #567d68;padding:8px 20px;background:white}section{margin:32px 0}.banner{padding:16px;background:#fff0bc}small{color:#445e55}a{color:#245e48}@media(max-width:650px){.table-wrap{overflow-x:auto}table{min-width:650px}}@media print{body{margin:0}tr{break-inside:avoid}}</style></head><body><h1>Career Research · 职业研究</h1>']
    if run["data_mode"] == "synthetic":
        parts.append('<p class="banner"><strong>合成测试报告：全部资料仅用于流程验证，不代表真实招聘、薪资或市场需求。</strong></p>')
    parts.append(f"<p>任务：{esc(run['run_id'])} · 数据截至：{esc(run['as_of'])} · 岗位或参考记录：{len(run['jobs'])}</p>")
    parts.append(f"<h2>研究目标与范围</h2><p>{esc(run['brief']['goal'])}</p><p>{esc(run['plan']['scope'])}</p>")
    parts.append("<p>优先级：" + esc("、".join(run["brief"]["priorities"]) or "尚未指定，逐项并列比较") + "</p>")
    parts.append("<ul>" + "".join(f"<li>{esc(key)}：{esc(value)}</li>" for key, value in run["brief"]["constraints"].items()) + "</ul>")
    parts.append("<h2>交付边界</h2><ul>" + "".join(f"<li>{esc(item)}</li>" for item in run["limitations"]) + "</ul>")
    research = run.get("research")
    if research:
        parts.append("<h2>资料分析范围</h2>" if research["mode"] == "provided_only" else "<h2>主动调研记录</h2>")
        labels = {"not_started": "未开始", "in_progress": "进行中", "completed": "本轮约定检索已执行", "partial": "部分完成，仍有缺口", "unavailable": "当前环境缺少联网能力"}
        parts.append("<p>本轮仅分析给定资料，没有额外联网检索。</p>" if research["mode"] == "provided_only" else "<p>调研状态：" + labels[research["status"]] + "</p>")
        if not run["jobs"]:
            message = "当前环境无法联网，已交付研究范围与能力缺口，未执行网络检索。" if research["status"] == "unavailable" else "本轮未取得可验证岗位；以下是已尝试范围和资料缺口，不代表市场没有岗位。"
            parts.append("<p>" + message + "</p>")
        start = research.get("round_start", 0)
        parts.append("<ul>" + "".join(f"<li>{'此前记录' if index < start else '本轮记录'} · {esc(item.get('checked_at', '日期未记录'))} · {esc(item['channel'])} · {esc(item['query'] or '无可执行查询')}：{esc(item['note'])}</li>" for index, item in enumerate(research["log"])) + "</ul>")
        parts.append("<h3>调研后续动作</h3><ul>" + "".join(f"<li>{esc(item)}</li>" for item in research["next_steps"]) + "</ul>")
    if len(run["jobs"]) == 1:
        parts.append("<p>本次只有一条岗位，未进行岗位间比较，职业方向仅作探索参考。</p>")
    groups = group_jobs(run["jobs"])
    if research and research.get("funnel"):
        funnel = research["funnel"]
        parts.append(f"<h2>调研漏斗（去重候选）</h2><p>发现{funnel['discovered_candidates']} → 快筛{funnel['reviewed_candidates']} → 取得正文{funnel['full_descriptions']} → 重点候选{funnel['shortlisted']}。这是本次范围，不是市场岗位总量。</p>")
    if research and research.get("coverage"):
        parts.append("<h2>来源覆盖与缺口</h2><ul>")
        coverage_labels = {"checked": "已核查正文", "partial": "部分覆盖", "blocked": "访问受限", "not_checked": "尚未检查", "unavailable": "工具不可用"}
        for entry in research["coverage"]:
            parts.append(f"<li>{esc(entry['channel'])}：{coverage_labels[entry['status']]}；{esc(entry['note'])}</li>")
        parts.append("</ul>")
    if run.get("decisions"):
        parts.append("<h2>岗位取舍与下一步</h2>")
        decision_labels = {"verify": "优先核实", "prepare": "可进入投递准备", "reference": "职业参考", "exclude": "本轮暂不考虑"}
        for entry in run["decisions"]:
            parts.append(f"<h3>{esc(entry['job_id'])}：{decision_labels[entry['verdict']]}</h3><p>{esc('；'.join(entry['reasons']))} {refs(entry['evidence_ids'])}</p><p>尚不确定：{esc('；'.join(entry['unknowns']) or '未另列，仍以原始岗位要求为准')}</p><p>下一步：{esc(entry['next_step'])}</p>")
    parts.append("<h2>机会概览</h2><ul>" + "".join(f"<li>{esc(label)}：{len(items)}条</li>" for label, items in groups.items()) + "</ul>")
    for label, jobs in groups.items():
        parts.append(f'<section><h2>{esc(label)}</h2><div class="table-wrap"><table><caption>{esc(label)}，共{len(jobs)}条；不同计薪口径分别保留</caption><tr><th scope="col">岗位与用途</th><th scope="col">地点／实习安排</th><th scope="col">学历与技能</th><th scope="col">薪资与状态</th></tr>')
        for job in jobs:
            f = job["fields"]
            parts.append(f"<tr><td>{fact_text(f['title'])}<br>{fact_text(f['employer'])}<br>{USAGE[job['usage']]}</td><td>{fact_text(f['location'])}<br>{fact_text(f['internship_schedule'])}</td><td>{fact_text(f['education_major'])}<br>{fact_text(f['skills'])}</td><td>{fact_text(f['salary'])}<br>{STATUS[job['availability']]} {refs(job['availability_evidence_ids'])}<br>资料检查：{esc(job['checked_at'])}</td></tr>")
        parts.append("</table></div></section>")
    for index, job in enumerate(run["jobs"]):
        parts.append(f"<section><h2>记录 {index + 1}：{esc(job['fields']['title']['value'])}</h2><p>{esc(job['id'])} · 版本{job['version']} · {USAGE[job['usage']]} · {STATUS[job['availability']]}</p><table>")
        for name, label in LABELS.items():
            parts.append(f'<tr><th scope="row">{label}</th><td>{fact_text(job["fields"][name])}</td></tr>')
        parts.append("</table><p>截止日期：" + esc(job["deadline"] or "未知") + " " + refs(job["deadline_evidence_ids"]) + "</p><p>系统分类：" + esc(job["role_family"]) + "；依据：" + esc(job["classification_reason"]) + "</p>")
        parts.append("<h3>条件核对</h3>")
        if not job["requirement_checks"]:
            parts.append("<p>本次未形成个人条件判断。</p>")
        for check in job["requirement_checks"]:
            parts.append(f"<p>{esc(check['requirement'])} — {RESULTS[check['result']]}：{esc(check['reason'])}（{STRENGTHS[check['strength']]}；{refs(check['evidence_ids'])}）</p>")
        parts.append("<h3>问题与待确认事项</h3><ul>" + "".join(f"<li>{esc(item)}</li>" for item in job["issues"]) + "</ul></section>")
    for key, title in (("career_notes", "职业方向／能力准备（分析建议）"), ("actions", "下一步行动")):
        parts.append(f"<h2>{title}</h2><ul>" + "".join(f"<li>{esc(item['text'])}（关联记录：{esc(', '.join(item['job_ids']))}）</li>" for item in run[key]) + "</ul>")
    parts.append("<h2>来源与读取情况</h2>")
    for source in run["sources"]:
        link = f' · <a href="{escape(source["url"], quote=True)}">原始链接</a>' if source["url"] else ""
        parts.append(f"<p id=\"s{source_indexes[source['id']]}\">{esc(source['id'])} · {esc(source['title'])} · {SOURCE_STATES[source['status']]}{link}<br>发布：{esc(source['published_at'] or '未知')}；获取：{esc(source['captured_at'])}；{esc(source['issue'] or '无读取异常')}</p>")
    parts.append("<h2>字段证据</h2>")
    for index, item in enumerate(run["evidence"]):
        parts.append(f'<blockquote id="e{index}"><a href="#s{source_indexes[item["source_id"]]}">{esc(item["id"])} · {esc(item["source_id"])}</a> · {esc(item["locator"])}<br>{esc(item["quote"])}</blockquote>')
    parts.append("<h2>审核说明</h2><p>结构和引用检查已通过；下列为本次研究的语义自检记录，未经独立样本集准确率评测。</p><ul>" + "".join(f"<li>{esc(key)}：{esc(value['note'])}</li>" for key, value in run["quality"].items()) + "</ul></body></html>")
    return "\n".join(parts)


def deliver(run, output):
    errors = validate(run)
    if errors:
        raise ValueError("\n".join(errors))
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError("交付目录已存在；请使用新目录，旧交付不会覆盖")
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".eci-delivery-", dir=output.parent))
    try:
        published = deepcopy(run)
        published["state"] = "delivered"
        (stage / "run.json").write_text(json.dumps(published, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (stage / "validation.json").write_text(json.dumps({"schema_version": "0.1", "structural_checks": "passed", "semantic_review": "agent_recorded_not_independently_verified", "data_mode": run["data_mode"], "jobs": len(run["jobs"]), "groups": {label: len(items) for label, items in group_jobs(run["jobs"]).items()}, "source_statuses": dict(Counter(s["status"] for s in run["sources"]))}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (stage / "report.html").write_text(render(published), encoding="utf-8")
        os.rename(stage, output)
    except Exception:
        shutil.rmtree(stage)
        raise
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        run = json.loads(args.run.read_text(encoding="utf-8-sig"))
        output = deliver(run, args.out)
    except (OSError, ValueError) as error:
        print(f"未交付：{error}", file=sys.stderr)
        return 1
    print(f"已生成：{output / 'report.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
