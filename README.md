# Insight Hub

[打开 Insight Hub](https://lillyzhou.github.io/insight-hub/) · [团队讨论台](https://github.com/Lillyzhou/insight-hub-data/discussions) · [内部投稿指南](https://github.com/Lillyzhou/insight-hub-data#readme)

团队成员请用获邀的 GitHub 账号进入私有讨论台分享实践、提问或回复。内部经验请按私有仓库的投稿指南提交。此仓库和网页示例公开可见，模拟投稿只保存在当前浏览器。

每次提交一条实践经验或一条公共知识。成员使用 GitHub 账号投稿，工具先同步技术地图、模板和规则，再生成草稿。提交时只推送预览中的一份 JSON，仓库管理员在 GitHub 审核和合并。无需 Coding Agent。

## 先在本机体验

使用 Python 3.11+、Git 2.38+。在仓库根目录运行，无需安装依赖或登录 GitHub。

~~~bash
./harness-lab --demo init --name "你的姓名"
./harness-lab --demo new experience --rounds examples/rounds.tsv
./harness-lab --demo submit --dry-run
./harness-lab --demo submit
./harness-lab --demo review
./harness-lab --demo status
~~~

选「上下文管理」→「上下文压缩」，可以看到一条演示实践。选「补充已有问题」，选择问题和关联版本，再确认基线、最终轮次，填写结论和实测变化。具体方案和适用边界可以留空。是否采用由成员决定，0 表示未采用。

演练使用独立的本地 Git 远端和模拟身份 @demo，保存在 `~/.harness-lab/demo`。演练提交后可扮演审核人合并，再次投稿就能选择修订自己的记录。演练内容不会上传到团队仓库。

## 命令行工具使用说明

默认仓库 `Lillyzhou/insight-hub` 公开可读，请勿向其推送内部数据。团队内部投稿请在初始化时通过 `--repo 组织名/私有仓库名` 指定私有仓库。首次使用需要目标仓库的分支写入权限，并登录 GitHub CLI。仓库根目录下可直接使用 `./harness-lab`，也可用 `uv tool install .` 或 `pipx install .` 安装后从任意项目运行。

~~~bash
gh auth login
harness-lab init --name "你的姓名"
harness-lab new experience
harness-lab submit --dry-run
harness-lab submit
harness-lab status
~~~

- `init` 只做一次。姓名仅用于本机显示，GitHub 登录名决定投稿路径。默认连接 `Lillyzhou/insight-hub` 的默认分支。可用 `--repo 账号/仓库名` 指定采用同一结构的仓库。
- `new experience` 会列出该技术点的已有问题和实验，可补充、复现、修订自己的记录或新建问题。提交时记录技术点、问题、版本、结论、实测变化和评测依据。
- `new knowledge` 提交独立知识资料，最多一个标签。公共知识需要管理员人工审核后合并。
- `submit [草稿编号]` 展示完整内容，确认后推送到单独分支并创建草稿 PR。在 GitHub 标为可评审后交给负责人。想直接发起评审，首次提交时加 `--ready`。推送后的草稿 PR 和分支对有仓库读取权限的人可见。请提前去掉敏感内容及带有访问凭据的链接。
- `status` 查看草稿、PR 链接和进度。需修改时运行 `edit 123` 和 `submit 123`，123 替换成实际的 PR 号，也可以使用草稿编号。编辑器取自 VISUAL 或 EDITOR，默认 vi。提交中断可重复执行同一条 submit。已合并的记录用 new experience 中的「修订我的经验」修改。
- `sync` 单独检查更新。创建时自动同步，提交时再次检查；未联网可以基于已有缓存保存草稿。副本有改动、本地历史分叉或同条经验发生冲突时停止，不覆盖文件。模板和规则随同步更新。工具代码更新后需更新本地源码或重新安装。

## 导入实验

[四列 TSV](examples/rounds.tsv) 的列依次为数据集、评测条件、指标结果和报告 ID 或 URL。可把具体方案放在第一列，形成五列。命令行可逐行输入，也可以加载文件。

~~~bash
harness-lab new experience --rounds ./rounds.tsv
harness-lab new experience --from-json ./my-experience.json
harness-lab new knowledge --from-json ./my-knowledge.json
~~~

示例参见 [经验](examples/note.json) 与 [知识](examples/knowledge.json)。草稿和合并记录沿用技术地图网页的 JSON 导入字段。可选的 `baseline`、`final` 和 `adopt` 从 1 开始，`adopt: 0` 表示未采用，`ref` 为同技术点原始经验的仓库相对路径。校验只检查格式和引用关系，评测平台未接入。报告有效性和业务结论仍需核实。

## 维护与审核

- [地图](map.json)、[模板](templates)、[规则](rules.json) 由管理员维护。个人经验位于 `members/<GitHub登录名>/experiences/`，知识位于 `knowledge/<GitHub登录名>/`。工具从主分支已合并的文件读取公共数据。示例只放在 examples/。
- [PR 校验](.github/workflows/check-submission.yml) 用基线脚本读取候选文件，检查作者、单文件范围、记录结构、重复、技术点、报告格式和并发修改。技术方案选填。代码维护和数据投稿请分开提 PR。
- 工作流只读，不代替管理员批准。仓库级的强制人审、阻止直接推送和自动合并须按团队权限另行配置。当前不自动合并或部署网页。
- 本机配置、独立副本、草稿及状态默认保存在 `~/.harness-lab`，可用环境变量 `HARNESS_LAB_HOME` 指定另一工作目录。不要在工具管理的 repository/ 中手改文件。开发时运行 `python3 -B -m unittest discover -s tests -v`。
