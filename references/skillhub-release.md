# Astron SkillHub首发约定

用户确认地址：https://skill.xfyun.cn/ （讯飞Astron SkillHub），后续同步GitHub。此文件只准备发布，不执行上传。

当前用户明确选择手动提交。Agent只完善和检查本地包，不登录、上传或调用发布命令。

## 规范依据与核查限制

2026-11-27重新访问官方教程URL，当前网页读取工具未取得可读正文；以下是此前核对记录，不能视作本日重新验证所有发布细节。通用Agent Skills目录/frontmatter规范已复核；平台实际导入仍由用户手动核对。

官方教程 https://skill.xfyun.cn/tutorials 说明：Skill目录根部含SKILL.md，开头YAML frontmatter至少name和description；支持CLI发布；发布和受限资源需要对应权限；发布成功不等于公开上架，需核对审核及可见性状态。

官方教程建议管理发布版本，省略时平台可能生成日期版本。当前metadata.version是本地设计版本，不能假设它自动成为平台发布版本；首次正式版本和后续递增规则在实际提交界面或CLI中核实。

CLI使用的平台地址必须显式为https://skill.xfyun.cn，不能误用其他SkillHub。发布端Node/CLI需求属于维护者操作条件，不是研究Skill用户的必装环境。当前未安装发布CLI或建立登录态。

## 两种包、同一份内容

- 通用源码包：career-research/目录含SKILL.md、LICENSE、README、references、scripts、tests和可选界面元数据，适合解压或后续GitHub。
- 上传候选ZIP：上述目录内容直接作为压缩包根部，便于选择根部SKILL.md；这是本地准备的候选包，实际导入仍需验证。
- 不包含用户任务、真实简历、招聘原文、Cookie、API token、Python缓存或本机绝对路径。
- 不预加未经确认的skill.json、收费API、平台脚本或其他发行规范。

## 发布之前

1. 完成真实JD效果、干净安装、能力降级与恢复验收。
2. 确认作者署名、可发布命名空间、正式版本及公开可见性。
3. 发布介绍明确Skill免费、MIT、可用输入、可选Python/联网能力及未支持项目；不宣传全平台实测或已经接通BOSS/58。
4. 只上传经检查的发行目录，检查平台返回的审核状态，公开页面实际可见且版本正确后才称发布完成。
5. 后续GitHub发布使用同一源码、许可证和版本，不另外维护一套专业规则。

若参加特定赛事或训练营，先核对其专用提交入口。已发现的2026讯飞开发者大赛技能赛题要求从赛题页面上传后同步SkillHub；不能因此推断本项目必然参加该赛事，更不能擅自报名或直接上传。参考：https://challenge.xfyun.cn/topic/info?type=HIDS-skill

## 数据位置与环境

AStudio官方客户端与网页端隐私说明分别描述本机和云端运行。Skill只能保存到当前宿主授权且可写的位置；不能把网页环境产物说成已保存在用户电脑，也不能因客户端默认本机运行就声称模型与外部工具从不处理输入。

参考：
- https://agent.xfyun.cn/studio-guide/agreements/privacy-client
- https://agent.xfyun.cn/studio-guide/agreements/privacy-web

## 当前状态

平台地址和基础教程已核对；尚未登录、上传、创建命名空间、提交审核或发布。用户本次确定发布策略，不等于要求立刻发布未验收的设计草案。
