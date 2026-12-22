import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness_lab.entries import create, load_json, load_rounds, validate

ROOT = Path(__file__).resolve().parents[1]
AUTHOR = "zhouyiran"
TARGET = "members/zhouyiran/experiences/EXP-001.json"
BOOK = "knowledge/zhouyiran/KN-001.json"
ROWS = [
    dict(dataset="工具任务", condition="模型 M1", metric="14/20", report="RUN-001"),
    dict(dataset="工具任务", condition="模型 M1", metric="15/20", report="RUN-002"),
]
NOTE = dict(kind="note", title="工具任务中输入量降低", issue="如何减少输入量？",
            module="上下文管理", topic="上下文压缩", version="v1.3",
            result="多通过 1 题，输入减少 24%", rounds=ROWS)


class EntryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        for name in ("map.json", "rules.json"):
            shutil.copy(ROOT / name, self.repo)
        shutil.copytree(ROOT / "templates", self.repo / "templates")

    def put(self, path, data):
        file = self.repo / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(json.dumps(data), encoding="utf-8")
        return file

    @patch("builtins.print")
    def test_new_and_revise(self, _):
        answers = ["2", "3", NOTE["issue"], "v1.3",
                   "工具任务 | 模型 M1 | 14/20 | RUN-001", "工具任务 | 模型 M1 | 15/20 | RUN-002", "",
                   "", "", NOTE["title"], NOTE["result"], "", "", "2"]
        with patch("builtins.input", side_effect=answers):
            entry, path = create(self.repo, AUTHOR, "note")
        self.assertIsNone(path)
        self.assertEqual((entry["baseline"], entry["final"], entry["adopt"]), (1, 2, 2))
        self.assertEqual(entry["rounds"], ROWS)
        self.assertFalse(entry["idea"])
        validate(self.repo, entry, AUTHOR, TARGET)
        self.put(TARGET, entry)
        with patch("builtins.input", side_effect=["2", "3", "3", "", "", "", "", "", "修正", "", "", ""]):
            revised, path = create(self.repo, AUTHOR, "note")
        self.assertEqual(path, TARGET)
        self.assertEqual(revised, dict(entry, result="修正"))
        validate(self.repo, revised, AUTHOR, TARGET)
        with self.assertRaisesRegex(ValueError, "同名"):
            validate(self.repo, entry, AUTHOR, TARGET.replace("001", "002"))

    @patch("builtins.print")
    def test_supplement_and_reproduction(self, _):
        self.put(TARGET, NOTE)
        for option in ("1", "2"):
            answers = ["2", "3", option, "1", "v2", "", "", "结论", "指标", "", "", ""]
            with patch("builtins.input", side_effect=answers):
                entry, path = create(self.repo, "other", "note", rounds=ROWS)
            self.assertIsNone(path)
            self.assertEqual(entry["issue"], NOTE["issue"])
            self.assertEqual(entry.get("ref"), TARGET if option == "2" else None)
            validate(self.repo, entry, "other", TARGET.replace(AUTHOR, "other"))
        with self.assertRaisesRegex(ValueError, "同一技术点"):
            validate(self.repo, dict(entry, topic="信息选择"), "other", TARGET.replace(AUTHOR, "other"))

    def test_template_rules_and_map_reload(self):
        validate(self.repo, NOTE, AUTHOR, TARGET)
        self.put("rules.json", {"min_rounds": 3, "max_title": 160})
        with self.assertRaisesRegex(ValueError, "至少 3"):
            validate(self.repo, NOTE, AUTHOR, TARGET)
        self.put("map.json", {"modules":{"新模块":["新技术"]}, "tags":[], "types":["技术分享"]})
        with self.assertRaisesRegex(ValueError, "地图"):
            validate(self.repo, NOTE, AUTHOR, TARGET)
        template = load_json(self.repo / "templates/note.json")
        self.put("templates/note.json", dict(template, limit="新增默认值"))
        draft, _ = create(self.repo, AUTHOR, "note", data=NOTE)
        self.assertEqual(draft["limit"], "新增默认值")

    def test_bad_data(self):
        for overrides in (dict(kind="library"), dict(issue=" "), dict(result=None),
                          dict(adopt=True), dict(final=3), dict(baseline=0),
                          dict(author="other"), dict(rounds=[]), dict(rounds=[dict(ROWS[0], report="")]),
                          dict(rounds=[dict(ROWS[0], method=[])]), dict(ref="../../file")):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                validate(self.repo, dict(NOTE, **overrides), AUTHOR, TARGET)
        with self.assertRaisesRegex(ValueError, "本人"):
            validate(self.repo, NOTE, "other", TARGET)

    def test_tsv_json(self):
        path = self.repo / "rounds.tsv"
        path.write_text("数据集\t评测条件\t指标结果\t报告\n工具任务\t模型 M1\t14/20\tRUN-001\n"
                        "分段压缩\t工具任务\t模型 M1\t15/20\tRUN-002", encoding="utf-8-sig")
        self.assertEqual(load_rounds(path), [ROWS[0], dict(ROWS[1], method="分段压缩")])
        self.assertEqual(load_rounds(self.put("a.json", ROWS)), ROWS)
        self.assertEqual(load_rounds(self.put("b.json", NOTE)), ROWS)
        path.write_text("A\tB\tC\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_rounds(path)

    @patch("builtins.print")
    def test_knowledge(self, _):
        with patch("builtins.input", side_effect=["资料标题", "", "", "", "分享理由"]):
            entry, _ = create(self.repo, AUTHOR, "library")
        validate(self.repo, entry, AUTHOR, BOOK)
        for changes in (dict(type="论文"), dict(url="file:///tmp"), dict(tag=["A", "B"]), dict(idea="")):
            with self.assertRaises(ValueError):
                validate(self.repo, dict(entry, **changes), AUTHOR, BOOK)
        self.put(BOOK, entry)
        with self.assertRaisesRegex(ValueError, "已有相同"):
            validate(self.repo, entry, "other", BOOK.replace(AUTHOR, "other"))
