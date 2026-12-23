import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from harness_lab.entries import create, load_json, load_markdown, load_rounds, report_fields, validate

ROOT = Path(__file__).resolve().parents[1]
AUTHOR = "tester"
TARGET = "members/tester/experiences/EXP-001.json"
BOOK = "knowledge/tester/KN-001.json"
ROWS = [
    dict(dataset="工具任务", condition="模型 M1", metric="14/20", report="RUN-001"),
    dict(dataset="工具任务", condition="模型 M1", metric="15/20", report="RUN-002"),
]
NOTE = dict(kind="note", title="工具任务中输入量降低", issue="如何减少输入量？",
            module="上下文管理", topic="上下文压缩", version="v1.3",
            result="多通过 1 题，输入减少 24%", reflection="压缩历史时要保留原始任务约束。", rounds=ROWS)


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

    def test_menu_prompts_keep_context_and_retry_invalid_topic(self):
        answers = ["2", "7", "上下文压缩", NOTE["issue"], "v1.4", "", "",
                   "变化", "结论", "  ", "反思", "", "", "2"]
        output = io.StringIO()
        with redirect_stdout(output), patch("sys.stdin", io.StringIO("\n".join(answers) + "\n")):
            entry, _ = create(self.repo, AUTHOR, "note", rounds=ROWS)
        text = output.getvalue()
        self.assertIn("请输入模块编号（1–9）", text)
        self.assertIn("已选模块「上下文管理」", text)
        self.assertRegex(text, r"\n  3\. 上下文压缩.*摘要.*\n  4\. 历史信息卸载")
        self.assertEqual(text.count("请输入技术点编号（1–6）"), 2)
        self.assertIn("没有这个技术点", text)
        self.assertIn("上下文管理 › 上下文压缩", text)
        self.assertNotIn("跟着教程", text)
        self.assertEqual((entry["module"], entry["topic"]), ("上下文管理", "上下文压缩"))
        self.assertIn("经验与反思", text)
        self.assertEqual(entry["reflection"], "反思")

    @patch("builtins.print")
    def test_new_and_revise(self, _):
        answers = ["2", "3", NOTE["issue"], "v1.3",
                   "工具任务 | 模型 M1 | 14/20 | RUN-001", "工具任务 | 模型 M1 | 15/20 | RUN-002", "",
                   "", "", NOTE["result"], NOTE["title"], NOTE["reflection"], "", "", "2"]
        with patch("builtins.input", side_effect=answers):
            entry, path = create(self.repo, AUTHOR, "note")
        self.assertIsNone(path)
        self.assertEqual((entry["baseline"], entry["final"], entry["adopt"]), (1, 2, 2))
        self.assertEqual(entry["rounds"], ROWS)
        for key in ("title", "result", "reflection"):
            self.assertEqual(entry[key], NOTE[key])
        self.assertFalse(entry["idea"])
        self.assertFalse(entry["limit"])
        validate(self.repo, entry, AUTHOR, TARGET)
        self.put(TARGET, entry)
        with patch("builtins.input", side_effect=["2", "3", "3", "", "", "", "", "修正", "", "", "", "", ""]):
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
            answers = ["2", "3", option, "1", "v2", "", "", "指标", "结论", "反思", "", "", ""]
            with patch("builtins.input", side_effect=answers):
                entry, path = create(self.repo, "other", "note", rounds=ROWS)
            self.assertIsNone(path)
            self.assertEqual(entry["issue"], NOTE["issue"])
            self.assertEqual(entry["reflection"], "反思")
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

    def test_reflection_must_be_nonempty_text(self):
        missing = NOTE.copy()
        missing.pop("reflection")
        for entry in (missing, dict(NOTE, reflection="  "), dict(NOTE, reflection=42)):
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, "经验与反思"):
                validate(self.repo, entry, AUTHOR, TARGET)

    def test_markdown_preserves_paragraphs_and_code(self):
        file = self.repo / "个人经验.markdown"
        body = "### 教训\n\n- 逐题比对\n- 复查输入\n\n~~~text\n## 技术方案\n~~~"
        text = "# 实践经验\n## 实践结论（必填）\n减少输入\n## 经验与反思\n<!-- 提示 -->\n" + body
        file.write_bytes(text.replace("\n", "\r\n").encode("utf-8-sig"))
        self.assertEqual(load_markdown(file), dict(title="减少输入", reflection=body))

    def test_markdown_rejects_incomplete_and_ambiguous_sections(self):
        with self.assertRaisesRegex(ValueError, "实践结论"):
            load_markdown(ROOT / "templates/experience.md")
        file = self.repo / "note.md"
        for body, message in (("<!-- 提示 -->", "经验与反思"), ("", "经验与反思"),
                              ("原文\n## 经验与反思（必填）\n另一段", "重复"),
                              ("原文\n## 评测结果\n伪造", "二级标题"),
                              ("~~~\n未结束", "未闭合")):
            file.write_text("## 实践结论\n结论\n## 经验与反思\n" + body, encoding="utf-8")
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, message):
                load_markdown(file)

    def test_bad_data(self):
        for overrides in (dict(kind="library"), dict(issue=" "), dict(result=None), dict(title=" "),
                          dict(adopt=True), dict(final=3), dict(baseline=0),
                          dict(author="other"), dict(rounds=[]), dict(rounds=[dict(ROWS[0], report=[])]),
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
        path.write_text("A\tB\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_rounds(path)

    def test_manual_rounds_without_reports(self):
        answers = ["2", "3", NOTE["issue"], "branch-x", "数据集\t评测条件\t实测指标",
                   "工具任务 | M1 | 14/20", "工具任务\tM1\t15/20\t", "", "", "", "",
                   NOTE["title"], NOTE["reflection"], "", "", ""]
        out = io.StringIO()
        with redirect_stdout(out), patch("sys.stdin", io.StringIO("\n".join(answers) + "\n")):
            entry, _ = create(self.repo, AUTHOR, "note")
        self.assertIn("手工记录", out.getvalue())
        self.assertNotIn("report_id", entry)
        self.assertEqual([r["report"] for r in entry["rounds"]], ["", ""])
        self.assertEqual(entry["result"], "第 1 轮 14/20，第 2 轮 15/20")
        validate(self.repo, entry, AUTHOR, TARGET)

    @patch("builtins.print")
    def test_manual_tsv_and_single_round(self, _):
        rows = load_rounds(ROOT / "examples/manual-rounds.tsv")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["report"], "")
        path = self.repo / "table.tsv"
        path.write_text("dataset\tcondition\tmetric\nD1\tM1\t13/20\n方案\tD1\tM1\t14/20\t\n",
                        encoding="utf-8-sig")
        self.assertEqual(load_rounds(path)[1], dict(method="方案", dataset="D1", condition="M1",
                                                   metric="14/20", report=""))
        one = [dict(dataset="D1", condition="M1", metric="13/20")]
        with patch("builtins.input", side_effect=["2", "3", NOTE["issue"], "v2", "", "结论", "反思", "", "", ""]):
            entry, _ = create(self.repo, AUTHOR, "note", rounds=one)
        self.assertEqual(entry["result"], "13/20")
        self.assertEqual(entry["rounds"], one)
        validate(self.repo, entry, AUTHOR, TARGET)

    def test_report_mode_requires_round_references(self):
        for value in ("", None):
            row = dict(ROWS[0])
            if value is None:
                row.pop("report")
            else:
                row["report"] = value
            note = dict(NOTE, report_id="EVAL-1", rounds=[row])
            report = dict(note, kind="report")
            with self.subTest(report=value):
                with self.assertRaisesRegex(ValueError, "报告编号"):
                    validate(self.repo, note, AUTHOR, TARGET)
                with self.assertRaisesRegex(ValueError, "报告编号"):
                    report_fields(self.repo, report)
                with self.assertRaisesRegex(ValueError, "报告编号"):
                    load_rounds(self.put("report.json", report))

    def test_manual_records_still_require_measurements_and_safe_references(self):
        for changes in (dict(dataset=""), dict(condition="  "), dict(metric=""),
                        dict(metric="14/20\x1b[2J"), dict(report="file:///private/notes"),
                        dict(report="https://member:token@example.org/run")):
            row = dict(dataset="D1", condition="M1", metric="14/20")
            row.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(self.repo, dict(NOTE, rounds=[row]), AUTHOR, TARGET)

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
