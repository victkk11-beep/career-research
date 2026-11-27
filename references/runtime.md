# 可运行任务与恢复

## 0.6新增：修订需求与登记检索

用户说“换一个城市”“我只能每周三天”“今天继续查”时，由Agent按实际指令执行修订，不要求用户重填五问。补丁文件只允许brief和profile，不能改授权、原文或审核结果。例如：

```json
{"brief":{"constraints":{"city":"用户指定城市","attendance":"每周三天"}},"profile":{}}
```

```text
python <skill>/scripts/task.py revise <task> --file <补丁.json> --note "用户变更条件" --as-of YYYY-MM-DD
```

保留来源原文，清空旧行动/职业建议，个人判断回到待确认、审核失效。推进研究日期时旧open状态降为unknown，来源获取日期保持原值，不能把旧信息刷成今天。不得倒退已有任务日期。profile和constraints中null表示删除当前字段，不会清除历史快照；需要彻底移除资料时另行处理用户授权的任务目录。

只有城市/出勤条件变化且已有岗位时，可以重新分析已有资料；研究目标、岗位范围或日期变化时，主动调研模式进入新一轮检索，旧查询不算本轮已完成。

每次实际使用宿主工具后登记结果：

```text
python <skill>/scripts/task.py record-research <task> --kind search --channel "实际工具名" --query "实际查询词" --outcome searched --note "真实返回情况"
python <skill>/scripts/task.py record-research <task> --kind read --channel "实际工具名" --query "实际页面地址" --outcome blocked --note "实际受限情况"
```

专业记录使用profile.major；修改或删除该字段会在主动调研模式启动新一轮，旧岗位和日志保留但不能证明新范围已检索。仅资料模式仍只分析已有资料。其他背景字段变更不自动扩大研究范围。

OCR仅由宿主实际可用工具执行。对截图或扫描件取得转写后，可用`import-source ... --ocr-locator "原件名称、页码及位置"`导入UTF-8转写；来源会标记部分读取、记录原件定位并提示人工对照。对薪资、学历、日期等关键内容逐项查看原图；看不清就标不可读，不能把转写当作原图确认。程序不保存原图，也不校验OCR准确性，用户需妥善保存并能访问原件。旧版普通文本导入不能自动识别为OCR。

仅能力自检时用kind=capability、outcome=unavailable，不增加查询次数。工具负责实际联网，登记命令不执行联网，也不能证明工具调用发生过，Agent必须如实记录。任务授权与范围限定仍有效，provided_only不能登记联网搜索。

程序保存日期、区分查询/详情读取并累计次数；Agent调用工具前仍须检查预算。新记录使旧审核失效。完成约定范围后，Agent填写research.status=completed/partial/unavailable和next_steps，重新审核再交付。

research.round_start标记本轮起点，历史日志继续保留并在报告标记“此前记录”。未执行本轮查询不能利用历史记录通过完成校验。旧数据没有round_start时按原规则读取，保持兼容。

当前版本沿用标准库任务工具task.py，管理初始化、导入、状态、快照、恢复和本地交付。宿主Agent仍负责语义提取及研究；工具不联网，不调用模型，不联系招聘者，不执行平台提交。

## 运行档位

- 只有对话能力：按Skill方法研究和交付文本，说明没有程序校验和持久恢复。
- 有Python与文件读写：用task.py保存任务。初始化、导入和状态查询只需标准库。
- 生成完整文件报告：quality_ready检查与deliver需要requirements.txt中的jsonschema。不要为基础文本研究强制安装。

0.7.2起，帮助说明、初始化、来源导入、调研登记、状态与恢复不需要jsonschema；无岗位的能力缺口记录也可推进分析。完整审核与HTML交付仍需该依赖，缺少时返回明确说明且保留任务，不把失败记为已交付。可以按宿主条件补装后继续，或采用注明未做程序校验的对话交付。缺少依赖不等于已生成报告文件。

## 从资料到报告

下面由Agent在用户授权工作目录中执行；用户不必手动输入命令。所有占位路径必须换成实际路径。--authorization记录已有的真实用户指令，不是程序替用户授权。

```text
python <skill>/scripts/task.py init <task> --goal "研究目标" --as-of YYYY-MM-DD --authorization "用户已给出的执行指令"
python <skill>/scripts/task.py import-source <task> --file <已读取正文.txt> --title "来源标题" --url https://example.com/job
python <skill>/scripts/task.py status <task>
```

网页正文须由已授权工具实际读取后再导入。import-source不会打开网址；--url仅记录出处。UTF-8文本保存在run.json，导入时计算内容哈希；同正文同网址不重复导入。新版本正文生成新来源，旧证据保留。读取失败来源由Agent按schema登记status/issue，不填造正文。

接着按分析协议在run.json提取jobs/evidence等字段，保持当前state不变。不得改写已导入的source.text、url、title、published_at、captured_at；脱敏应在首次导入前完成，后续改变原文应重新导入并重新提取受影响记录。

```text
python <skill>/scripts/task.py advance <task> analyzing --note "已完成来源提取"
```

该动作会使旧quality审核失效。Agent随后检查事实、门槛、薪资、时效和个人信息，在run.json填写五项quality及说明。

```text
python <skill>/scripts/task.py advance <task> quality_ready --note "五项语义审核已完成"
python <skill>/scripts/task.py deliver <task> --out <新的交付目录>
python <skill>/scripts/task.py status <task>
```

quality_ready执行完整交付校验；deliver再次检查原文哈希和结构，通过才生成HTML/JSON，并更新任务为delivered。命令中的deliver只是本地文件交付，无网络发布含义。直接deliver.py仍支持独立run.json，但不会更新任务检查点；有task.json的任务优先使用task.py。

## 授权与重新研究

init默认research_first，有授权但无JD时进入researching；--mode provided_only仅用于用户明确只处理给定资料，--mode hybrid用于补充调研。搜索由宿主工具执行，不由task.py直接联网。

没有执行授权时init停在draft；Agent确认用户已有授权后可用authorize --basis记录。synthetic模式需显式--synthetic，并保持测试标记。

新增来源自动转extracting并清除旧审核。仅调整偏好时，先advance analyzing，再编辑brief/profile并重做受影响判断、审核与交付。修改研究日期也必须重开分析并复核时效，不能把旧结论直接换成今天日期。

无岗位且没有调研记录时不能推进analyzing；有合格零结果/能力缺口记录时可交付调研说明（research-first.md）；缺审核不能进入quality_ready；不能用advance直接跳到delivered；旧任务及交付目录都不覆盖。

## 检查点恢复

每次保存生成.checkpoints中的一致run/task快照，然后原子替换两份当前视图。若写入中断导致视图不一致，status会报错，保留当前文件。

```text
python <skill>/scripts/task.py recover <task>
```

recover只在当前视图损坏/不一致时恢复最近有效快照，原文件另外保存在recovery-originals；状态一致时不覆盖尚未保存到快照的语义编辑。恢复可能需要重做最后一次尚未保存的提取，不能保证模型执行中断点自动续推。

如果发现比当前任务修订号更新的检查点，视为上次写入可能中断，须先recover；恢复时保留当前视图，再采用最近有效快照。仅支持单写入者，不可把并行写入误当安全恢复。

同任务仅支持单写入者。不要让两个Agent或两个窗口同时修改一个任务；并行任务使用不同目录。当前无并发锁，遇到检查点版本冲突先停止并核对，不能反复覆盖。

## 退出与错误

成功退出码0，输入/状态错误退出码1。来源为空、非法链接、无授权、跳过审核、原文被改写或输出已存在都会明确失败。失败不删除已有有效资料。没有jsonschema时不能执行完整交付检查，可降级对话交付并披露限制。

Token、工具调用及外部检索限额仍由宿主Agent记录；本地程序不声称自动知道模型费用。数据格式仍为0.1，新增可选Job.source_ids用于约束证据来源，旧记录可读取；新建记录应填来源范围。
