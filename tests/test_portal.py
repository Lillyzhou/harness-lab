import json
from pathlib import Path
import re
import tempfile
import unittest

from harness_lab.portal import write_portal

ROOT = Path(__file__).resolve().parents[1]


def load(relative):
    return json.loads((ROOT / relative).read_text(encoding="utf-8"))


def practice(login):
    return {"login": login, "path": f"members/{login}/experiences/EXP-1.json",
            "entry": load("examples/note.json")}


class PortalTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        (self.out / "index.html").write_text("interactive", encoding="utf-8")
        self.data = {"repo": "lab/harness", "commit": "a" * 40, "map": load("map.json"),
                     "members": [{"login": "alice", "name": "成员甲"}, {"login": "bob", "name": "成员乙"}],
                     "notes": [], "knowledge": []}

    def read(self, path):
        return (self.out / path).read_text(encoding="utf-8")

    def test_two_people_one_question(self):
        first, second = practice("alice"), practice("bob")
        second["entry"].update(title="我的复现", ref=first["path"], adopt=0)
        second["entry"]["rounds"][0].pop("report")
        self.data["notes"] = [first, second]
        write_portal(self.out, self.data)
        self.assertEqual(self.read("index.html"), "interactive")
        home = self.read("README.md")
        for module in self.data["map"]["modules"]:
            self.assertIn(module, home)
        self.assertIn("https://github.com/lab/harness/blob/main/README.md", home)
        self.assertIn("上下文压缩 2", home)
        topic = self.read("topics/2-3.md")
        self.assertEqual(topic.count(first["entry"]["issue"]), 1)
        self.assertIn("成员甲", topic)
        self.assertIn("我的复现", topic)
        self.assertNotIn("我的复现", self.read("people/alice.md"))
        alice = self.read("notes/alice__EXP-1.md")
        for value in (first["entry"]["reflection"], "第 1 轮 · 基线", "第 2 轮 · 最终 · 采纳",
                      "工具任务集 A", "M1", "14/20", "DEMO-A1"):
            self.assertIn(value, alice)
        bob = self.read("notes/bob__EXP-1.md")
        for value in ("手工记录", "未采纳", "alice__EXP-1.md"):
            self.assertIn(value, bob)
        for page in self.out.rglob("*.md"):
            for url in re.findall(r"\]\(([^)]*)\)", self.read(page)):
                if not url.startswith("https://"):
                    self.assertTrue((page.parent / url).is_file(), (page, url))

    def test_empty_portal(self):
        self.data["repo"] = ""
        write_portal(self.out, self.data)
        self.assertIn("0 条实践", self.read("people/alice.md"))
        self.assertIn("0 条", self.read("knowledge.md"))
        self.assertNotIn("github.com/", self.read("README.md"))

    def test_plain_text_except_explicit_links(self):
        unsafe = '![图](https://example.com/tracker)\n<script>alert(1)</script>\n# fake'
        self.data["members"][0]["name"] = unsafe
        note = practice("alice")
        note["entry"].update(title=unsafe, reflection=unsafe)
        self.data["notes"] = [note]
        book = load("examples/knowledge.json")
        book.update(idea=unsafe, url="https://example.org/page(a)?one=1&two=2")
        self.data["knowledge"] = [{"login": "alice", "entry": book},
                                  {"login": "bob", "entry": dict(book, url="javascript:alert(1)")}]
        write_portal(self.out, self.data)
        for page in self.out.rglob("*.md"):
            for literal in ("![", "<script", "\n# fake", "javascript:", "https://example.com/tracker"):
                self.assertNotIn(literal, self.read(page))
        self.assertIn("](https://example.org/page%28a%29?one=1&amp;two=2)", self.read("knowledge.md"))
