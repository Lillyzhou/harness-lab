import io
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

    def test_sync_before_form(self):
        template = dict(load_json(self.repo / "templates/note.json"), limit="最新提示")
        self.upstream("templates/note.json", template)
        text = self.invoke("new", "experience", "--rounds", ROOT / "examples/rounds.tsv",
                           answers=["2","3","1","1","v1.4","","","测试","变化","","","0"])
        self.assertLess(text.index("模板更新"), text.index("已收录"))
        self.assertEqual("最新提示", load_json(cli.select(self.home, None)[2])["limit"])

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
