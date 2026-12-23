# Harness Lab

**[打开团队技术地图、成员经验池和公共知识库](https://github.com/Lillyzhou/harness-lab/tree/codex/team-view)**

用有仓库读取权限的 GitHub 账号打开链接，可直接阅读团队内容。需要交互浏览时，下载该分支的 `index.html`，在浏览器中打开。网页包含团队数据，请勿公开转发。

首次将生成工作流合入 `main` 并成功运行后，才会出现 `codex/team-view` 分支。后续投稿经过人审并合并，发布检查通过后才会更新。这个入口使用私有仓库，无需公开 GitHub Pages。已下载的文件是快照，查看最新内容请重新下载或运行 `./harness-lab site`。

## 第一次投稿

准备 Python 3.9+、Git 2.38+ 和 GitHub CLI（`gh`）。请管理员授予仓库投稿分支的写入权限。登录时选择 HTTPS，并允许 Git 使用 GitHub 凭据。无需安装其他 Python 依赖或 Coding Agent。

~~~bash
gh auth login
gh repo clone Lillyzhou/harness-lab
cd harness-lab
./harness-lab init
~~~

已有源码就进入仓库目录。初始化只需一次，姓名直接回车即可使用 GitHub 登录名。初始化时的姓名仅用于本机显示。

### 1. 记录一次实践

~~~bash
./harness-lab new experience
~~~

正式投稿默认手填，等同于 `./harness-lab new experience --manual`。无需评测平台或报告编号。

1. 选择实际改动的模块、技术点，关联已有技术问题或新建问题。也可选择「复现或迁移」。
2. 填写 Harness 版本，按 `数据集 | 评测条件 | 实测指标` 每轮一行录入真实结果，空行结束。多轮时核对基线轮和最终轮，确认或修改自动整理的实测变化。
3. 必填「实践结论」和「经验与反思」。说清发现了什么、下次怎么做。「技术方案」和「适用边界」可跳过。选择实际采用的轮次，未采用填 `0`。

**分享论文、博客或技术分享**时，改用 `./harness-lab new knowledge`。填写标题、资料类型、来源和分享理由，最多选一个标签。技术分享可省略链接。资料经人工审核合并后单独进入公共知识库。

### 2. 预览并交给负责人

~~~bash
./harness-lab submit --dry-run
./harness-lab submit --ready
./harness-lab status
~~~

- `new` 先检查仓库更新，只保存本地草稿。`--dry-run` 再次同步并展示完整内容，不推送。请提前删除敏感数据、个人信息和带访问凭据的链接。
- `submit --ready` 经确认后将这一条 JSON 推到独立分支，首次创建可评审的 Pull Request（PR）。若想先建草稿 PR，改用 `./harness-lab submit`，准备好后在 GitHub 点 **Ready for review**。草稿 PR 也对仓库读者可见。
- `status` 查看草稿编号、PR 链接和进度。提交中断可重试原命令。

需要修改时，将 `123` 换为 PR 号或草稿编号。编辑器使用 `VISUAL`、`EDITOR` 或默认的 `vi`。

~~~bash
./harness-lab edit 123
./harness-lab submit 123 --dry-run
./harness-lab submit 123
~~~

### 3. 合并后查看

负责人在 GitHub 审核并合并后，经验会出现在个人经验池和公共技术地图的对应技术点。可以通过上方团队入口查看，也可以在本机生成交互网页。

~~~bash
./harness-lab site
~~~

该命令同步最新已发布的数据，生成 `~/.harness-lab/site/index.html`，用浏览器打开终端中显示的地址。已合并经验需要更正时，再运行 `./harness-lab new experience`，选回原技术点和「修订我的经验」。

## 已有表格或写好的经验

复制 [三列 TSV 示例](examples/manual-rounds.tsv) 和 [Markdown 空白模板](templates/experience.md)，用自己的真实数据替换示例，保留模板的二级标题。参见 [填写示例](examples/experience.md)。两种文件可以单独使用，也可以一起导入。

~~~bash
./harness-lab new experience --rounds ./rounds.tsv --from-md ./experience.md
~~~

- TSV 每列用制表符分开。第 4 列可附报告编号或链接，参见[四列示例](examples/rounds.tsv)。使用 5 列时首列为技术方案，末列为报告，可留空。
- Markdown 只提供四项经验文字。已有草稿可用 `./harness-lab edit 草稿编号 --from-md ./experience.md` 更新，选填项留空会保留原值。确认投稿时只推送整理好的 JSON。
- 可选用 `./harness-lab new experience --report ./report.json` 导入[本地结构化报告](examples/reports/DEMO-B2.json)，也可与 `--from-md` 合用。报告中每轮需有编号或链接。按 ID 导入只会查找 `~/.harness-lab/reports/<报告ID>.json`，不访问线上评测平台。
- 已有完整记录可用 `./harness-lab new experience --from-json ./my-experience.json` 或 `./harness-lab new knowledge --from-json ./my-knowledge.json`。参见[经验 JSON](examples/note.json) 与[知识 JSON](examples/knowledge.json)。

## 仅在本机演练

在源码目录运行。已初始化演练目录的成员跳过第一行。按提示填写实践经验，也可在第二行改用 `--manual` 代替 `--report DEMO-B2`。

~~~bash
./harness-lab --demo init
./harness-lab --demo new experience --report DEMO-B2
./harness-lab --demo submit --dry-run
./harness-lab --demo submit
./harness-lab --demo review
./harness-lab --demo site
~~~

演练使用 `~/.harness-lab/demo` 下的独立仓库，可自行模拟审核和合并，全程不向 GitHub 发送数据。已关联旧版原型的成员仍可用 `./harness-lab --demo sync --map "/实际路径/Harness Lab 技术地图.html"` 更新原型。

## 管理员与审核人

1. **先安排审核人。** 个人仓库默认认可仓库所有者的批准。要让其他负责人参与，在 GitHub 的 Settings → Secrets and variables → Actions → Variables 添加仓库变量 `HARNESS_REVIEWERS`，值为逗号分隔的 GitHub 登录名，不带 @。作者不能批准自己的投稿，所有者本人要投稿时需要另一名审核人。
2. **配置仓库权限。** 套餐支持时请为 `main` 启用分支保护，要求使用 PR、通过 `check-submission`、至少一位指定审核人批准，修改后重新审核。为 `codex/team-view` 限制写入并保留生成工作流的更新权限。没有分支保护时，只给信任的试用成员写权限。发布检查无法阻止直接推送或修改工作流，任何有仓库读取权限的人都能查看已推送的原始文件。
3. **审核后合并。** 投稿和代码维护分开提 PR。查看[投稿校验](.github/workflows/check-submission.yml)和文件差异，核对作者、实测数据、实践结论或资料来源，检查敏感信息。通过时在 Files changed → Review changes 选择 **Approve**，提交审核后再合并。修改过投稿要对最新版重新批准。格式检查无法判断实验是否有效。
4. **检查发布。** 在 Actions 查看[更新团队浏览页](.github/workflows/team-site.yml)。它比较上次发布与当前主分支的投稿，核对每条的作者、合并 PR、文件版本及合并前的批准。审核缺失、删除记录或校验失败会暂停整次发布，保留此前的入口。本机 `site` 也使用上次成功发布的版本。若误合并，先通过维护流程还原到上次发布的内容，再按正常投稿流程重提。有临时网络故障时，核实后可在 Actions 重跑发布。

- **展示与存储**　可选在 [team.json](team.json) 中填写 `{"members":{"登录名":"显示名"}}`。未列出的投稿人按 GitHub 登录名展示。该文件只决定展示名称，仓库权限在 GitHub 管理。经验存于 `members/<登录名>/experiences/`，资料存于 `knowledge/<登录名>/`。
- **更新**　`./harness-lab sync` 可同步[地图](map.json)、[模板](templates)和[规则](rules.json)。本机配置、草稿、状态及独立副本默认位于 `~/.harness-lab`，可用 `HARNESS_LAB_HOME` 更改。请勿手改其中的 `repository/`。更新工具代码请在源码目录执行 `git pull --ff-only`。
