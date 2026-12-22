import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TARGET = "members/Alice/experiences/EXP-01.json"
NOTE = {
    "kind": "note", "module": "上下文管理", "topic": "上下文压缩", "version": "v1.3",
    "issue": "如何控制输入？", "title": "压缩后平均输入减少", "result": "从 25k 降至 19k",
    "rounds": [{"dataset": "A", "condition": "M1", "metric": "19k", "report": "RUN-01"}],
    "adopt": 0,
}


class SubmissionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        for name in ("map.json", "rules.json"):
            shutil.copy(ROOT / name, self.repo)
        shutil.copytree(ROOT / "templates", self.repo / "templates")
        self.git("init", "-q", "-b", "base")
        self.git("config", "user.name", "Alice")
        self.git("config", "user.email", "alice@example.invalid")
        self.commit()
        self.git("switch", "-qc", "candidate")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True)

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")

    def write(self, path, data):
        file = self.repo / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(json.dumps(data), encoding="utf-8")

    def check(self, author="Alice", *, ok=True):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "harness_lab/check_submission.py"),
             "--author", author, "--head", "candidate"],
            cwd=self.repo, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout if ok else result.stderr

    def test_identity_and_stale_update(self):
        self.write(TARGET, NOTE)
        self.commit()
        self.git("switch", "-q", "base")
        self.assertIn("校验通过", self.check())
        self.assertIn("提交人", self.check("Bob", ok=False))
        self.write(TARGET, dict(NOTE, title="由其他提交更新"))
        self.commit()
        self.assertIn("同步", self.check(ok=False))

    def test_knowledge_requires_review_and_only_one_file(self):
        self.write("knowledge/Alice/K-001.json", {
            "kind": "library", "title": "窗口与压缩", "type": "技术分享",
            "idea": "比较不同数据集上的压缩效果。", "tag": "", "url": "",
        })
        self.commit()
        self.git("switch", "-q", "base")
        self.assertIn("人工审核", self.check())
        self.git("switch", "-q", "candidate")
        self.write("rules.json", {})
        self.commit()
        self.git("switch", "-q", "base")
        self.assertIn("一条", self.check(ok=False))

    def test_reject_symlink_and_invalid_content(self):
        file = self.repo / TARGET
        file.parent.mkdir(parents=True)
        file.symlink_to("../../../rules.json")
        self.commit()
        self.git("switch", "-q", "base")
        self.assertIn("软链接", self.check(ok=False))
        self.git("switch", "-q", "candidate")
        file.unlink()
        self.write(TARGET, dict(NOTE, rounds=[]))
        self.commit()
        self.git("switch", "-q", "base")
        self.assertIn("校验失败", self.check(ok=False))
