"""Local task checkpoints and text-source import; semantic research stays with the Agent."""

import argparse
from copy import deepcopy
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile


TRANSITIONS = {
    "draft": {"awaiting_confirmation", "researching", "awaiting_materials", "extracting"},
    "awaiting_confirmation": {"researching", "awaiting_materials", "extracting"},
    "awaiting_materials": {"researching", "extracting"},
    "researching": {"awaiting_materials", "extracting", "analyzing", "needs_review"},
    "extracting": {"researching", "awaiting_materials", "analyzing", "needs_review"},
    "analyzing": {"researching", "extracting", "needs_review", "quality_ready"},
    "needs_review": {"researching", "extracting", "analyzing"},
    "quality_ready": {"researching", "needs_review", "extracting", "analyzing"},
    "delivered": {"researching", "extracting", "analyzing"},
}


def read_json(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name}必须是JSON对象")
    return value


def atomic_write(path, value):
    handle, name = tempfile.mkstemp(prefix=".eci-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def write_checkpoint(directory, run, task):
    snapshots = directory / ".checkpoints"
    snapshots.mkdir(exist_ok=True)
    snapshot = snapshots / f"{task['revision']:06d}.json"
    if snapshot.exists():
        raise FileExistsError("检查点版本已存在，请先检查是否存在并行写入或未完成的恢复")
    atomic_write(snapshot, {"run": run, "task": task})
    atomic_write(directory / "run.json", run)
    atomic_write(directory / "task.json", task)


def initialize(directory, goal, as_of, authorization=None, synthetic=False, mode="research_first"):
    date.fromisoformat(as_of)
    if not goal.strip():
        raise ValueError("目标不能为空")
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    run_id = directory.name
    permission = "synthetic_test" if synthetic else ("user_authorized" if authorization else "pending")
    state = ("awaiting_materials" if mode == "provided_only" else "researching") if permission != "pending" else "draft"
    run = {"schema_version": "0.1", "run_id": run_id, "data_mode": "synthetic" if synthetic else "real", "as_of": as_of, "state": state,
           "brief": {"goal": goal, "role_interests": [], "employer_scope": [], "constraints": {}, "priorities": []}, "profile": {},
           "plan": {"scope": goal, "deliverables": ["岗位卡", "待确认项", "行动建议"], "permission": permission, "permission_basis": authorization or ("合成测试" if synthetic else "等待用户授权")},
           "sources": [], "evidence": [], "jobs": [], "career_notes": [], "actions": [], "limitations": [],
           "quality": {key: {"passed": False, "note": "尚未审核"} for key in ("source_support", "requirements", "salary", "freshness", "personalization")}}
    run["research"] = {"mode": mode, "status": "not_started", "log": [], "next_steps": []}
    task = {"package_version": "1.0.0-rc.3", "schema_version": "0.1", "run_id": run_id, "revision": 1, "state": state,
            "input_manifest": [], "completed_source_ids": [], "pending_inputs": [], "budget": {"max_queries": 12, "max_detail_reads": 30, "max_jobs": 20},
            "usage": {"queries": 0, "detail_reads": 0}, "changes": [], "deliveries": []}
    write_checkpoint(directory, run, task)
    return directory


def load(directory):
    directory = Path(directory).resolve()
    run, task = read_json(directory / "run.json"), read_json(directory / "task.json")
    if run["run_id"] != task["run_id"] or run["schema_version"] != "0.1" or task["schema_version"] != "0.1":
        raise ValueError("任务编号或数据版本不一致，保留文件并核实后再恢复")
    if run["state"] != task["state"]:
        raise ValueError("检查点状态不一致，请核对最近写入记录后恢复；未覆盖任何文件")
    if (directory / ".checkpoints" / f"{task['revision'] + 1:06d}.json").exists():
        raise ValueError("发现尚未完成的检查点，请先运行recover；未覆盖现有文件")
    return directory, run, task


def save(directory, run, task, note):
    task["revision"] += 1
    task["state"] = run["state"]
    task["changes"].append({"revision": task["revision"], "state": task["state"], "note": note})
    # shortcut: single writer per task; introduce locking before supporting simultaneous writers.
    write_checkpoint(directory, run, task)


def recover(directory):
    directory = Path(directory).resolve()
    try:
        load(directory)
        return "当前检查点一致，无需恢复；未覆盖现有工作"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    for snapshot in sorted((directory / ".checkpoints").glob("*.json"), reverse=True):
        try:
            data = read_json(snapshot)
            run, task = data["run"], data["task"]
            if run["run_id"] != task["run_id"] or run["state"] != task["state"] or run["schema_version"] != "0.1" or task["schema_version"] != "0.1":
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        # Keep damaged views for diagnosis before restoring a consistent pair.
        recovery = directory / "recovery-originals"
        recovery.mkdir(exist_ok=True)
        for name in ("run.json", "task.json"):
            original = directory / name
            if original.exists():
                handle, saved = tempfile.mkstemp(prefix=name + "-", dir=recovery)
                with os.fdopen(handle, "wb") as stream:
                    stream.write(original.read_bytes())
        atomic_write(directory / "run.json", run)
        atomic_write(directory / "task.json", task)
        return f"已恢复revision {task['revision']}；原文件保留在recovery-originals"
    raise ValueError("无有效历史检查点；保留现有文件，请重新取得资料")


def authorize(directory, basis):
    directory, run, task = load(directory)
    if not basis.strip():
        raise ValueError("授权依据不能为空，必须来自用户实际指令")
    run["plan"].update(permission="synthetic_test" if run["data_mode"] == "synthetic" else "user_authorized", permission_basis=basis)
    if run["state"] in ("draft", "awaiting_confirmation"):
        run["state"] = "awaiting_materials" if run.get("research", {}).get("mode") == "provided_only" else "researching"
    save(directory, run, task, "记录用户执行授权")


def revise(directory, patch, note, as_of=None):
    directory, run, task = load(directory)
    if not isinstance(patch, dict) or set(patch) - {"brief", "profile"} or not note.strip():
        raise ValueError("仅可修订brief/profile，且须说明变更依据")
    if as_of:
        date.fromisoformat(as_of)
        if as_of < run["as_of"]:
            raise ValueError("不能将已有任务研究日期倒退；历史研究请新建任务")
    for section, updates in patch.items():
        if not isinstance(updates, dict):
            raise ValueError("修订内容须为对象")
        for key, value in updates.items():
            if section == "brief":
                if key not in run["brief"]:
                    raise ValueError("不支持的需求字段：" + key)
                if key in ("role_interests", "employer_scope", "priorities"):
                    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
                        raise ValueError("偏好应为非空文字组成的列表")
                elif key == "constraints":
                    if not isinstance(value, dict) or any(not isinstance(k, str) or not k.strip() or (v is not None and (not isinstance(v, str) or not v.strip())) for k, v in value.items()):
                        raise ValueError("约束应为文字映射；null表示删除一项")
                elif not isinstance(value, str) or not value.strip():
                    raise ValueError("研究目标不能为空")
            elif not isinstance(key, str) or not key.strip() or (value is not None and (not isinstance(value, str) or not value.strip())):
                raise ValueError("用户背景须为文字，null表示删除一项")
    major_keys = {"major", "field_of_study", "specialty", "专业", "专业方向"}
    major_changed = any(key in major_keys and run["profile"].get(key) != value for key, value in patch.get("profile", {}).items())
    later = bool(as_of and as_of > run["as_of"])
    for section, updates in patch.items():
        for key, value in updates.items():
            if section == "profile":
                if value is None:
                    run[section].pop(key, None)
                else:
                    run[section][key] = value
            elif key == "constraints":
                for name, content in value.items():
                    if content is None:
                        run[section][key].pop(name, None)
                    else:
                        run[section][key][name] = content
            else:
                run[section][key] = value
    if later:
        run["as_of"] = as_of
        for job in run["jobs"]:
            if job["availability"] == "open":
                job.update(availability="unknown", availability_evidence_ids=[])
                job["issues"].append("研究日期已推进，旧开放状态需重新核实")
    for job in run["jobs"]:
        for check in job["requirement_checks"]:
            check.update(result="unknown", user_fields=[], reason="用户条件或研究范围已更新，需重新核对")
    run["actions"], run["career_notes"] = [], []
    run.pop("decisions", None)
    for review in run["quality"].values():
        review.update(passed=False, note="需求或日期已变更，需重新审核")
    research = run.get("research")
    if research:
        research.pop("funnel", None)
    active = research and research["mode"] != "provided_only"
    new_scope = major_changed or bool(set(patch.get("brief", {})) & {"goal", "role_interests", "employer_scope"})
    if new_scope:
        run["plan"]["scope"] = run["brief"]["goal"] + "；本次修订：" + note
    if run["plan"]["permission"] == "pending":
        run["state"] = "draft"
    elif active and (later or new_scope or not run["jobs"]):
        run["state"] = "researching"
        research.update(status="in_progress", round_start=len(research["log"]))
        research.pop("coverage", None)
    else:
        run["state"] = "analyzing" if run["jobs"] else "awaiting_materials"
        if active:
            research["status"] = "partial"
    save(directory, run, task, note)


def record_research(directory, kind, channel, outcome, note, query=None):
    directory, run, task = load(directory)
    if run["plan"]["permission"] == "pending" or run["state"] in ("delivered", "quality_ready"):
        raise ValueError("先取得授权或重新进入researching，再登记真实操作")
    if kind not in ("search", "read", "capability") or outcome not in ("searched", "no_results", "blocked", "unavailable") or not channel.strip() or not note.strip():
        raise ValueError("检索类型、结果、渠道和说明必须有效")
    if outcome == "unavailable":
        if kind != "capability":
            raise ValueError("未执行操作的能力缺失只能登记为capability")
    elif kind == "capability" or not query or not query.strip():
        raise ValueError("实际检索或读取应记录查询词/地址")
    research = run.get("research")
    if not research or research["mode"] == "provided_only":
        raise ValueError("当前为仅资料模式；不得擅自扩大为联网检索")
    research["log"].append({"query": query, "channel": channel, "outcome": outcome, "note": note, "operation": kind, "checked_at": run["as_of"]})
    research["status"] = "in_progress"
    if kind == "search":
        task["usage"]["queries"] += 1
    elif kind == "read":
        task["usage"]["detail_reads"] += 1
    for review in run["quality"].values():
        review.update(passed=False, note="调研记录已新增，需重新审核")
    save(directory, run, task, "登记真实工具结果；未由本程序执行网络操作")


def import_source(directory, file, title, url=None, published_at=None, ocr_locator=None):
    directory, run, task = load(directory)
    if run["plan"]["permission"] == "pending":
        raise ValueError("尚未授权执行研究")
    if published_at:
        date.fromisoformat(published_at)
        if published_at > run["as_of"]:
            raise ValueError("发布日期晚于研究日期")
    text = Path(file).read_text(encoding="utf-8-sig")
    if not text.strip() or not title.strip():
        raise ValueError("来源标题和正文不能为空")
    if ocr_locator is not None and not ocr_locator.strip():
        raise ValueError("OCR来源须说明原图或扫描件的定位信息")
    if url:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("来源网址必须为不含凭据的完整http/https地址")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    for item in task["input_manifest"]:
        if item["content_hash"] == digest and item["url"] == url:
            if bool(item.get("ocr_locator")) != (ocr_locator is not None) or (ocr_locator is not None and item.get("ocr_locator") != ocr_locator):
                raise ValueError("相同文本和链接已作为不同来源导入；请保留原有记录并人工核对")
            return item["source_id"]
    source_id = "source-" + hashlib.sha256((digest + (url or "")).encode("utf-8")).hexdigest()[:16]
    run["sources"].append({"id": source_id, "title": title, "type": "webpage" if url else "pasted_text", "url": url, "status": "partial" if ocr_locator else "readable", "text": text,
                           "locator": "OCR转写；原件定位：" + ocr_locator if ocr_locator else "已保存UTF-8文本，按行定位", "published_at": published_at, "captured_at": run["as_of"], "issue": "OCR转写需对照原图核验，文本匹配不证明识别准确" if ocr_locator else None})
    task["input_manifest"].append({"source_id": source_id, "title": title, "url": url, "content_hash": digest, "status": "readable",
                                   "published_at": published_at, "captured_at": run["as_of"], "ocr_locator": ocr_locator})
    run["state"] = "extracting"
    run.pop("decisions", None)
    for review in run["quality"].values():
        review.update(passed=False, note="资料已变更，需重新审核")
    save(directory, run, task, "导入正文：" + source_id)
    return source_id


def advance(directory, state, note):
    directory, run, task = load(directory)
    if state not in TRANSITIONS.get(run["state"], set()):
        raise ValueError(f"不允许状态流转：{run['state']} → {state}")
    if not note.strip():
        raise ValueError("请记录流转原因")
    if state in ("researching", "extracting", "analyzing", "quality_ready") and run["plan"]["permission"] == "pending":
        raise ValueError("执行前需要用户授权")
    if state in ("analyzing", "quality_ready") and not run["jobs"]:
        from deliver import discovery_ready
        if not discovery_ready(run):
            raise ValueError("无岗位记录时需要真实的调研/能力缺口记录，不能要求用户必须提供JD或伪造岗位")
    candidate = deepcopy(run)
    candidate["state"] = state
    if state == "quality_ready":
        from deliver import validate
        if status(directory)["changed_or_missing_source_ids"]:
            raise ValueError("原始来源已被改写或丢失，请先恢复原文或重新导入，不能直接交付")
        errors = validate(candidate)
        if errors:
            raise ValueError("\n".join(errors))
    elif state in ("researching", "extracting", "analyzing"):
        candidate.pop("decisions", None)
        for review in candidate["quality"].values():
            review.update(passed=False, note="研究步骤已重开，需重新审核")
        if state == "researching" and "research" in candidate:
            candidate["research"]["status"] = "in_progress"
            candidate["research"]["round_start"] = len(candidate["research"]["log"])
            candidate["research"].pop("coverage", None)
            candidate["research"].pop("funnel", None)
    save(directory, candidate, task, note)


def publish_local(directory, output):
    directory, run, task = load(directory)
    if run["state"] != "quality_ready":
        raise ValueError("只有审核完成的任务才能交付")
    if status(directory)["changed_or_missing_source_ids"]:
        raise ValueError("来源正文或出处与导入记录不一致，未交付")
    from deliver import deliver
    output = Path(output).resolve()
    if output == directory or directory.is_relative_to(output):
        raise ValueError("交付目录不能覆盖任务目录或其父目录")
    delivered = deliver(run, output)
    task["deliveries"].append({"revision": task["revision"], "path": str(delivered)})
    run["state"] = "delivered"
    save(directory, run, task, "本地文件交付；不涉及网络发布")
    return delivered


def status(directory):
    directory, run, task = load(directory)
    changed = []
    sources = {source["id"]: source for source in run["sources"]}
    for item in task["input_manifest"]:
        source = sources.get(item["source_id"])
        if (not source or hashlib.sha256(source["text"].encode("utf-8")).hexdigest() != item["content_hash"]
                or any(source.get(key) != item[key] for key in ("url", "title", "published_at", "captured_at") if key in item)
                or (item.get("ocr_locator") and (source.get("status") != "partial" or source.get("locator") != "OCR转写；原件定位：" + item["ocr_locator"] or source.get("issue") != "OCR转写需对照原图核验，文本匹配不证明识别准确"))):
            changed.append(item["source_id"])
    return {"run_id": run["run_id"], "state": task["state"], "revision": task["revision"], "sources": len(run["sources"]), "jobs": len(run["jobs"]),
            "changed_or_missing_source_ids": changed, "deliveries": task["deliveries"], "usage": task["usage"], "budget": task["budget"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("directory", type=Path)
    init.add_argument("--goal", required=True)
    init.add_argument("--as-of", required=True)
    init.add_argument("--authorization")
    init.add_argument("--synthetic", action="store_true")
    init.add_argument("--mode", choices=("research_first", "provided_only", "hybrid"), default="research_first")
    auth = sub.add_parser("authorize")
    auth.add_argument("directory", type=Path)
    auth.add_argument("--basis", required=True)
    ingest = sub.add_parser("import-source")
    ingest.add_argument("directory", type=Path)
    ingest.add_argument("--file", type=Path, required=True)
    ingest.add_argument("--title", required=True)
    ingest.add_argument("--url")
    ingest.add_argument("--published-at")
    ingest.add_argument("--ocr-locator", help="OCR原图或扫描件定位，须对照原件核验")
    move = sub.add_parser("advance")
    move.add_argument("directory", type=Path)
    move.add_argument("state", choices=sorted(TRANSITIONS))
    move.add_argument("--note", required=True)
    output = sub.add_parser("deliver")
    output.add_argument("directory", type=Path)
    output.add_argument("--out", type=Path, required=True)
    inspect = sub.add_parser("status")
    inspect.add_argument("directory", type=Path)
    restore = sub.add_parser("recover")
    restore.add_argument("directory", type=Path)
    edit = sub.add_parser("revise")
    edit.add_argument("directory", type=Path)
    edit.add_argument("--file", type=Path, required=True)
    edit.add_argument("--note", required=True)
    edit.add_argument("--as-of")
    log = sub.add_parser("record-research")
    log.add_argument("directory", type=Path)
    log.add_argument("--kind", choices=("search", "read", "capability"), required=True)
    log.add_argument("--channel", required=True)
    log.add_argument("--outcome", choices=("searched", "no_results", "blocked", "unavailable"), required=True)
    log.add_argument("--note", required=True)
    log.add_argument("--query")
    args = parser.parse_args()
    try:
        if args.command == "init":
            result = str(initialize(args.directory, args.goal, args.as_of, args.authorization, args.synthetic, args.mode))
        elif args.command == "authorize":
            authorize(args.directory, args.basis)
            result = "已记录授权依据"
        elif args.command == "import-source":
            result = import_source(args.directory, args.file, args.title, args.url, args.published_at, args.ocr_locator)
        elif args.command == "advance":
            advance(args.directory, args.state, args.note)
            result = "已保存检查点"
        elif args.command == "deliver":
            result = str(publish_local(args.directory, args.out))
        elif args.command == "recover":
            result = recover(args.directory)
        elif args.command == "revise":
            revise(args.directory, read_json(args.file), args.note, args.as_of)
            result = "已修订需求，旧判断与审核失效"
        elif args.command == "record-research":
            record_research(args.directory, args.kind, args.channel, args.outcome, args.note, args.query)
            result = "已登记结果及使用次数"
        else:
            result = status(args.directory)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"任务未完成：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
