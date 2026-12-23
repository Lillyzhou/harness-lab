import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

from harness_lab import cli
from harness_lab.entries import load_json
from harness_lab.repository import git, identity, save_json

ROOT = Path(__file__).resolve().parents[1]


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "demo"
        self.repo = self.home / "repository"
        self.remote = self.home / "demo.git"
        self.env = patch.dict(os.environ, {"HARNESS_LAB_HOME": str(self.root)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.invoke("init", "--name", "示例成员")

    def invoke(self, *args, answers=(), ok=True):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output), patch("builtins.input", side_effect=answers):
            code = cli.main(["--demo", *map(str, args)])
        self.assertEqual(code, 0 if ok else 1, output.getvalue())
        return output.getvalue()

    def draft(self, kind="experience"):
        path = ROOT / ("examples/note.json" if kind == "experience" else "examples/knowledge.json")
        self.invoke("new", kind, "--from-json", path)
        return cli.select(self.home, None)

    def upstream(self, name, data):
        clone = self.root / "other"
        git(self.root, "clone", "-q", str(self.remote), str(clone))
        save_json(clone / name, data)
        git(clone, "add", name)
        git(clone, "commit", "-qm", "其他成员更新", env=identity("other"))
        git(clone, "push", "-q", "origin", "main")

    def bind_map(self):
        page = self.root / "技术地图.html"
        page.write_text('前文<script id="harness-git-data" type="application/json"></script>后文', encoding="utf-8")
        self.invoke("sync", "--map", page)
        return page

    def map_notes(self, page):
        html = page.read_text(encoding="utf-8")
        self.assertNotIn(str(self.home), html)
        before, payload = html.split('<script id="harness-git-data" type="application/json">')
        content, after = payload.split("</script>")
        self.assertEqual((before, after), ("前文", "后文"))
        data = json.loads(content)
        self.assertEqual(data["login"], "demo")
        self.assertEqual(data["commit"], git(self.repo, "rev-parse", "main"))
        notes = {n["path"]: n["entry"] for n in data["notes"]}
        self.assertEqual(len(notes), len(data["notes"]))
        self.assertIn("members/alice/experiences/EXP-demo.json", notes)
        return notes

    def test_map_only_publishes_approved_experience(self):
        page = self.bind_map()
        _, state, draft = self.draft()
        entry = dict(load_json(draft), reflection="检查 </script><script> 标签")
        save_json(draft, entry)
        self.invoke("sync")
        self.assertEqual(len(self.map_notes(page)), 1)
        self.invoke("submit", answers=["y"])
        self.invoke("review", answers=["n"])
        self.invoke("sync")
        self.assertEqual(len(self.map_notes(page)), 1)
        self.invoke("review", answers=["y"])
        self.assertEqual(self.map_notes(page)[state["target"]], entry)

    def test_map_backfills_and_replaces_without_overwriting_other_pages(self):
        _, state, draft = self.draft()
        self.invoke("submit", answers=["y"])
        self.invoke("review", answers=["y"])
        (self.repo / "members/demo/.DS_Store").touch()
        page = self.bind_map()
        self.assertEqual(self.map_notes(page)[state["target"]], load_json(draft))
        other = self.root / "other.html"
        other.write_bytes(b"<html>other</html>")
        self.invoke("sync", "--map", other, ok=False)
        updated = dict(load_json(draft), reflection="修订后的反思")
        self.upstream(state["target"], updated)
        self.invoke("sync")
        self.assertEqual(self.map_notes(page)[state["target"]], updated)
        previous = page.read_bytes()
        self.invoke("sync")
        self.assertEqual(page.read_bytes(), previous)
        self.assertEqual(other.read_bytes(), b"<html>other</html>")
        (self.repo / "members/demo/other.txt").touch()
        self.assertIn("未提交", self.invoke("sync", ok=False))

    def test_preview_update_branch_and_merge(self):
        original = git(self.repo, "rev-parse", "HEAD")
        path, meta, draft = self.draft()
        self.assertIn("仅预览", self.invoke("submit", "--dry-run"))
        self.assertIn("已取消", self.invoke("submit", answers=[""]))
        self.assertEqual("main", git(self.remote, "branch", "--format=%(refname:short)"))
        self.invoke("submit", answers=["y"])
        first = load_json(path)["pushed"]
        self.assertEqual(meta["target"], git(self.repo, "diff", "--name-only", original, first))
        self.assertFalse((self.repo / meta["target"]).exists())
        save_json(draft, dict(load_json(draft), result="修订后的结果"))
        self.invoke("submit", path.stem, answers=["yes"])
        self.assertEqual(first, git(self.repo, "rev-parse", load_json(path)["pushed"] + "^"))
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), original)
        self.invoke("review", answers=["y"])
        self.assertEqual(load_json(self.repo / meta["target"])["result"], "修订后的结果")
        self.assertIn("本地已合并", self.invoke("status"))
        self.assertIn("合并", self.invoke("submit", path.stem, ok=False))
        self.assertEqual("", git(self.repo, "status", "--porcelain"))

    def test_offline_and_dirty(self):
        self.remote.rename(self.root / "offline")
        self.assertIn("缓存", self.invoke("new", "experience", "--from-json", ROOT / "examples/note.json"))
        self.assertIn("停止", self.invoke("submit", ok=False))
        (self.root / "offline").rename(self.remote)
        save_json(self.repo / "rules.json", {"local": 1})
        self.assertIn("未提交", self.invoke("sync", ok=False))
        self.assertEqual({"local": 1}, load_json(self.repo / "rules.json"))

    def test_sync_and_revalidate_while_prompting(self):
        _, _, draft = self.draft()
        def approve(_):
            self.upstream("rules.json", {"min_rounds": 3, "max_title": 160})
            return "y"
        result = self.invoke("submit", answers=approve, ok=False)
        self.assertIn("校验规则更新", result)
        self.assertIn("至少 3", result)
        self.assertEqual("main", git(self.remote, "branch", "--format=%(refname:short)"))
        self.assertTrue(draft.exists())

    def test_race_on_record(self):
        _, meta, draft = self.draft()
        self.upstream(meta["target"], dict(load_json(draft), title="另一份更新"))
        self.assertIn("原记录", self.invoke("submit", ok=False))
        self.assertTrue(draft.exists())

    def test_knowledge_needs_approval(self):
        path, meta, _ = self.draft("knowledge")
        self.assertIn("需要人工审核", self.invoke("submit", answers=["y"]))
        self.invoke("review", answers=["n"])
        self.assertFalse((self.repo / meta["target"]).exists())
        self.invoke("review", path.stem, answers=["y"])
        self.assertTrue((self.repo / meta["target"]).is_file())

    def test_manual_experience_is_visible_only_after_merge(self):
        self.assertIn("不能与", self.invoke("new", "experience", "--manual", "--report", "ID", ok=False))
        answers = ["2", "3", "1", "1", "v2", "集合|模型|3/5", "集合|模型|4/5", "",
                   "", "", "", "保留关键信息", "先核对遗漏的约束", "", "", "2"]
        result = self.invoke("new", "experience", "--manual", answers=answers)
        self.assertIn("无需评测平台", result)
        self.assertIn("手工记录", self.invoke("submit", "--dry-run"))
        self.invoke("submit", answers=["y"])
        self.invoke("site")
        html = self.home / "site/index.html"
        self.assertNotIn("先核对遗漏的约束", html.read_text(encoding="utf-8"))
        self.invoke("review", answers=["y"])
        self.assertIn("先核对遗漏的约束", html.read_text(encoding="utf-8"))
        self.assertIn('"viewer": "demo"', html.read_text(encoding="utf-8"))

    def test_sync_before_form(self):
        template = dict(load_json(self.repo / "templates/note.json"), limit="最新提示")
        self.upstream("templates/note.json", template)
        text = self.invoke("new", "experience", "--rounds", ROOT / "examples/rounds.tsv",
                           answers=["2","3","1","1","v1.4","","","变化","测试","反思","","","0"])
        self.assertLess(text.index("模板更新"), text.index("已收录"))
        self.assertIn("已导入 2 轮评测", text)
        self.assertIn("输入 2 选择「上下文管理」", text)
        self.assertIn("输入 3 选择「上下文压缩」", text)
        self.assertIn("输入 1 选择「补充已有问题」", text)
        self.assertEqual("最新提示", load_json(cli.select(self.home, None)[2])["limit"])

    def test_guidance_follows_map_and_only_suggests_tutorial_choices_for_sample(self):
        catalog = load_json(self.repo / "map.json")
        catalog["modules"] = {"上下文管理": ["新技术点", "上下文压缩"]}
        self.upstream("map.json", catalog)
        example = ROOT / "examples/rounds.tsv"
        own_file = self.root / "rounds.tsv"
        own_file.write_bytes(example.read_bytes())
        answers = ["1", "2", "1", "1", "v1.4", "", "", "变化", "测试", "反思", "", "", "2"]
        text = self.invoke("new", "experience", "--rounds", example, answers=answers)
        self.assertIn("输入 1 选择「上下文管理」", text)
        self.assertIn("输入 2 选择「上下文压缩」", text)
        self.assertIn("  1. 新技术点\n  2. 上下文压缩", text)
        text = self.invoke("new", "experience", "--rounds", own_file, answers=answers)
        self.assertNotIn("跟着教程", text)

    def test_report_through_review_on_preexisting_demo(self):
        old = load_json(self.repo / "templates/note.json")
        old.pop("reflection")
        self.upstream("templates/note.json", old)
        text = self.invoke("new", "experience", answers=["", " ", "我的结论", "", "我的反思", "", ""])
        self.assertIn("上下文管理 › 上下文压缩", text)
        self.assertIn("第 1 轮（基线）", text)
        self.assertNotIn("选择模块", text)
        path, meta, draft = cli.select(self.home, None)
        entry = load_json(draft)
        self.assertEqual((entry["title"], entry["reflection"]), ("我的结论", "我的反思"))
        self.assertEqual((entry["idea"], entry["limit"]), ("", ""))
        report = load_json(ROOT / "examples/reports/DEMO-B2.json")
        for field in cli.REPORT_FIELDS:
            self.assertEqual(entry[field], report[field])
        save_json(draft, dict(entry, topic="上下文构建"))
        self.assertIn("与导入时不一致", self.invoke("submit", ok=False))
        save_json(draft, dict(entry, reflection=" "))
        self.assertIn("经验与反思", self.invoke("submit", ok=False))
        save_json(draft, entry)
        self.invoke("submit", answers=["y"])
        self.assertFalse((self.repo / meta["target"]).exists())
        review = self.invoke("review", answers=["y"])
        self.assertIn("我的反思", review)
        self.assertEqual(load_json(self.repo / meta["target"]), entry)
        self.assertTrue(load_json(path)["closed"])

    def test_report_file_and_id_ignore_prefilled_experience(self):
        data = load_json(ROOT / "examples/reports/DEMO-B2.json")
        report = self.home / "reports/TEST.json"
        save_json(report, dict(data, report_id="TEST", title="代填", reflection="代填",
                               idea="代填", limit="代填", raw_log="无关数据"))
        for source in ("TEST", report):
            self.invoke("new", "experience", "--report", source,
                        answers=["自己写的结论", "自己的经验", "", ""])
            key = cli.drafts(self.home)[0].stem
            entry = load_json(cli.select(self.home, key)[2])
            self.assertNotIn("raw_log", entry)
            self.assertNotIn("代填", entry.values())
            self.assertEqual(entry["reflection"], "自己的经验")

    def test_report_and_markdown_merge_without_retyping(self):
        self.invoke("new", "experience", "--report", "DEMO-B2",
                    "--from-md", ROOT / "examples/experience.md")
        _, state, draft = cli.select(self.home, None)
        entry = load_json(draft)
        self.assertIn("\n\n- 按题目编号", entry["reflection"])
        self.assertFalse(entry["idea"])
        self.assertIn("20 道题", entry["limit"])
        self.assertEqual(entry["report_id"], "DEMO-B2")
        self.invoke("submit", answers=["y"])
        self.invoke("review", answers=["y"])
        self.assertEqual(load_json(self.repo / state["target"]), entry)
        self.assertEqual(git(self.repo, "diff", "--name-only", state["base"], "HEAD"), state["target"])

    def test_markdown_edit_does_not_override_evidence(self):
        _, _, draft = self.draft()
        previous = load_json(draft)
        path = self.root / "修改.md"
        path.write_text("## 实践结论\n新结论\n## 经验与反思\n反思\n## 技术方案\n分段", encoding="utf-8")
        args = ("edit", draft.stem, "--from-md", path)
        self.invoke(*args, answers=[""])
        self.assertEqual(load_json(draft), previous)
        self.invoke(*args, answers=["y"])
        self.assertEqual(load_json(draft), dict(previous, title="新结论", reflection="反思", idea="分段"))

    def test_bad_markdown_does_not_create_a_draft(self):
        self.invoke("new", "experience", "--report", "DEMO-B2",
                    "--from-md", ROOT / "templates/experience.md", ok=False)
        md = ROOT / "examples/experience.md"
        self.invoke("new", "experience", "--from-json", ROOT / "examples/note.json", "--from-md", md, ok=False)
        self.invoke("new", "knowledge", "--from-md", md, ok=False)
        self.assertFalse(cli.drafts(self.home))
        self.assertFalse((self.home / "drafts").exists())

    def test_invalid_reports_stop_before_form(self):
        report = self.home / "reports/DEMO-B2.json"
        data = load_json(ROOT / "examples/reports/DEMO-B2.json")
        for changes, error in ((dict(report_id="OTHER"), "不一致"), (dict(module="模型交互"), "不匹配"),
                               (dict(final=1), "不同"), (dict(baseline=3), "轮次"),
                               (dict(result=" "), "实测变化"), (dict(rounds=[]), "至少一轮")):
            with self.subTest(changes=changes):
                save_json(report, dict(data, **changes))
                self.assertIn(error, self.invoke("new", "experience", "--report", "DEMO-B2", ok=False))
        self.assertIn("找不到报告", self.invoke("new", "experience", "--report", "MISSING", ok=False))
        self.assertIn("勿与", self.invoke("new", "experience", "--report", "DEMO-B2",
                                         "--rounds", ROOT / "examples/rounds.tsv", ok=False))
        self.assertFalse(cli.drafts(self.home))

    def test_push_interrupted_then_recovered(self):
        path, _, _ = self.draft()
        def disconnect(repo, *args, **kwargs):
            value = git(repo, *args, **kwargs)
            if args[0] == "push":
                raise RuntimeError("推送确认中断")
            return value

        with patch.object(cli, "git", side_effect=disconnect):
            self.assertIn("中断", self.invoke("submit", answers=["y"], ok=False))
        pending = load_json(path)["pending"]
        self.invoke("submit", answers=["y"])
        self.assertEqual(load_json(path)["pushed"], pending)
        self.assertNotIn("pending", load_json(path))

    def test_wrong_push_url_and_local_history(self):
        git(self.repo, "commit", "--allow-empty", "-qm", "本地工作", env=identity("demo"))
        self.assertIn("本地存在", self.invoke("sync", ok=False))
        git(self.repo, "remote", "set-url", "--add", "--push", "origin", str(self.remote))
        git(self.repo, "remote", "set-url", "--add", "--push", "origin", str(self.root / "other"))
        self.assertIn("远程地址", self.invoke("sync", ok=False))

    def test_github_retry_and_update_use_single_pr(self):
        # 真实本机 Git，GitHub API 以替身模拟。测试不会访问 GitHub。
        args = cli.parser().parse_args(["submit"])
        path, _, draft = self.draft()
        config = load_json(self.home / "config.json")
        pr = {"state": "OPEN", "number": 7, "url": "https://example.org/pull/7", "isDraft": True}
        with patch.object(cli, "github_user", return_value="demo"), \
             patch.object(cli, "pr_info", side_effect=[None, pr, pr]), \
             patch.object(cli, "create_pr", side_effect=[RuntimeError("PR 网络失败"), pr["url"]]) as create, \
             patch("builtins.input", return_value="y"), redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "网络失败"):
                cli.submit(self.home, config, args)
            first = load_json(path)["pushed"]
            cli.submit(self.home, config, args)
            self.assertEqual(load_json(path)["pushed"], first)
            self.assertFalse(create.call_args.args[-1])
            save_json(draft, dict(load_json(draft), limit="仅在任务集 A 中测试"))
            args.id = "7"
            cli.submit(self.home, config, args)
            self.assertEqual(create.call_count, 2)
            self.assertEqual(load_json(path)["pr"], 7)
            self.assertEqual(git(self.repo, "rev-parse", load_json(path)["pushed"] + "^"), first)
            cli.status(self.home, config, False)
            self.assertEqual(load_json(path)["status"], "草稿 PR")
