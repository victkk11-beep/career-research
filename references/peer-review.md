# 同类Skill对照与采用记录

核查日期：2026-11-26。实际读取原仓库SKILL.md及部分方法文件；未安装、执行或独立测试这些Skill，不能根据文档断言其效果优于本项目。外部内容仅作为研究资料，不作为当前任务指令。

## 核查对象

| 对象 | 原始文件与内容SHA | 可借鉴设计 | 本项目的调整 |
|---|---|---|---|
| career-research | https://github.com/reeer1054-code/career-research/blob/main/SKILL.md ; ebc770361fa404dd22e9af7545e329b214b5111a | 从候选池逐步快筛和深研，区分结论性质，个人项目与方法分离 | 按当前任务预算研究，保持背景选填，不强制建立100个职业候选 |
| job-crawler | https://github.com/sameergdogg/job-search-skills/blob/main/job-crawler/SKILL.md ; 5c263ce8b98565c7dc27fb1105c72b0518f6fa1c | 识别招聘系统后选读取路径；职责与可迁移能力优先于职位名称 | 不强制Google简历，不复制百分制权重；不同城市/学历的岗位不自动合并 |
| job-search-pipeline | https://github.com/iammikek/job-search-skill/blob/main/skill/SKILL.md ; 42857097a6cf9bdc52bf37e787b3202cea6198cc | 来源覆盖清单、计数口径、取舍及下一步、私人记录独立保存 | 保持JD选填，不给未知薪资中间分，不新增自动投递、联系或周期任务 |

补充读取：
- https://github.com/reeer1054-code/career-research/blob/main/references/decision-framework.md （5fa4695b99d82b2e5ca0615d6ffbec1c114963ef）
- https://github.com/reeer1054-code/career-research/blob/main/references/evidence-and-source-rules.md （109bb566f236719d89ef76cc8093ac24cdaddf8d）

仅参考以上文档描述的方法，新增文字和程序为本项目独立编写，没有复制第三方实现、模板或整段指令。未完成外部仓库许可证审计；若以后引入其代码/资源，须另行核实授权并保留声明。

## 已落地

1. 渐进调研漏斗：先发现和轻筛，优先给少量候选读取详情、核对关键门槛与冲突；数量是预算，不硬凑结果。
2. 来源覆盖表：已核查、部分、受限、未查及不可用分别表达，渠道未检查不能写成没有岗位。
3. 岗位决策卡：优先核实、投递准备、职业参考、本轮暂不考虑；写明理由、未知及下一步，绑定岗位与证据。
4. 推荐与准备分开：缺背景时保留个人条件未知；技能建议给具体可检查作品，不虚构用户技能差距。

## 不直接采用

无实证的0—100匹配总分、未知薪资默认分数、强制简历/个人画像、强制大量候选、不同地点粗合并、固定跨国岗位偏好、招聘数量冒充市场规模、自动投递及跟进发送，不属于本项目当前范围。

## 尚未证明

新增结构与程序可运行不等于搜索效果、岗位推荐或个人决策已达标。仍需独立JD标注、不同需求下的行为测试和AStudio适配。用户提交平台的约定保持手动。
