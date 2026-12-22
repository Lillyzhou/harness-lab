"""Harness Lab 的经验与知识表单，供命令行和仓库校验共用。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

ROUND_KEYS = ("method", "dataset", "condition", "metric", "report")
EVALUATION_TEXT = ("module", "topic", "version", "issue", "result")
REPORT_FIELDS = ("report_id", *EVALUATION_TEXT, "rounds", "baseline", "final", "adopt")
NOTE_PATH = r"members/([A-Za-z0-9-]+)/experiences/[A-Za-z0-9_-]+\.json"
BOOK_PATH = r"knowledge/([A-Za-z0-9-]+)/[A-Za-z0-9_-]+\.json"


def _read(path: Path) -> str:
    try:
        if not path.is_file() or path.stat().st_size > 500_000:
            raise ValueError(f"请检查文件是否存在且不超过 500 KB：{path}")
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as err:
        raise ValueError(f"无法读取 UTF-8 文件：{path}") from err


def load_json(path: Path):
    try:
        return json.loads(_read(path))
    except (json.JSONDecodeError, RecursionError) as err:
        raise ValueError(f"请检查 JSON 格式：{path}") from err


def load_markdown(path: Path) -> dict:
    """读取实践模板，仅允许四个手写字段，保留各节内的 Markdown 原文。"""
    if path.suffix.lower() not in (".md", ".markdown"):
        raise ValueError("请选择填写好的 .md 或 .markdown 文件。")
    keys = {"实践结论": "title", "经验与反思": "reflection", "技术方案": "idea", "适用边界": "limit"}
    sections = {}
    current = None
    fence = ""
    for line in _read(path).splitlines():
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence) and not stripped.rstrip(fence[0]) and line.index(fence[0]) <= 3:
                fence = ""
        elif stripped.startswith("<!--") and stripped.endswith("-->"):
            continue
        elif match := re.fullmatch(r" {0,3}##(?:[ \t]+|$)(.*)", line):
            label = re.sub(r"\s*[（(](必填|选填)[）)]$", "", match[1].strip()).strip()
            if label not in keys:
                raise ValueError(f"无法识别二级标题「{label[:28]}」。请保留模板标题，正文小标题请用 ###。")
            current = keys[label]
            if current in sections:
                raise ValueError(f"二级标题「{label}」重复，请合并为一节。")
            sections[current] = []
            continue
        elif current is None:
            if not stripped or stripped.startswith("# "):
                continue
            raise ValueError("请将正文写在模板的二级标题下，例如「## 实践结论」。")
        elif match := re.match(r" {0,3}(`{3,}|~{3,})", line):
            fence = match[1]
        sections[current].append(line)
    if fence:
        raise ValueError("Markdown 代码块未闭合，请检查结束标记。")
    fields = {key: "\n".join(lines).strip() for key, lines in sections.items()}
    _required_text(fields, ("title", "reflection"))
    if "\n" in fields["title"]:
        raise ValueError("实践结论请写成一行，详细内容可以放到「经验与反思」。")
    return {key: value for key, value in fields.items() if value}


def _object(repo, relative):
    path = repo / relative
    if path.resolve() != repo.resolve() / relative:
        raise ValueError(f"仓库文件不能通过链接读取：{relative}")
    data = load_json(path)
    if not isinstance(data, dict):
        raise ValueError(f"{relative} 应为 JSON 对象。")
    return data


def _template(repo, kind):
    if kind not in ("note", "library"):
        raise ValueError("只支持实践经验 note 或知识资料 library。")
    template = _object(repo, f"templates/{kind}.json")
    if template.get("kind") != kind or (kind == "note" and not {"rounds", "title", "result"} <= template.keys()):
        raise ValueError("模板与记录类型不匹配。")
    return template


def _catalog(repo):
    catalog = _object(repo, "map.json")
    modules = catalog.get("modules")
    if not isinstance(modules, dict) or not modules or not all(modules.values()):
        raise ValueError("请检查 map.json 中的模块和技术点。")
    for names in (*modules.values(), catalog.get("tags"), catalog.get("types")):
        if not isinstance(names, list) or not all(isinstance(s, str) and s.strip() for s in names):
            raise ValueError("map.json 中的技术点、标签、类型均应为名称列表。")
    return catalog


def _url(text):
    try:
        u = urlsplit(text)
        return u.scheme in ("http", "https") and u.hostname and u.username is None and not re.search(r"\s", text)
    except ValueError:
        return False


def _check_rounds(rows, *, require_report=False):
    if not isinstance(rows, list) or not rows:
        raise ValueError("请提供至少一轮评测。")
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or row.keys() - set(ROUND_KEYS):
            raise ValueError(f"第 {i} 轮字段不符合评测模板。")
        for key in ROUND_KEYS:
            value = row.get(key, "")
            if not isinstance(value, str) or re.search(r"[|｜\x00-\x1f\x7f]", value):
                raise ValueError(f"请检查第 {i} 轮的 {key} 字段。")
            if key in ("dataset", "condition", "metric") and not value.strip():
                raise ValueError(f"第 {i} 轮需要填写数据集、评测条件和实测指标。")
        report = row.get("report", "")
        if require_report and not report.strip():
            raise ValueError(f"第 {i} 轮缺少报告编号或链接。")
        if re.search(r"[:/\s]", report) and not _url(report):
            raise ValueError(f"第 {i} 轮请提供报告编号或有效的 HTTP(S) 链接。")


def _split_row(line):
    cells = [s.strip() for s in re.split(r"[\t|｜]", line)]
    if len(cells) == 3:
        cells.append("")
    elif len(cells) not in (4, 5):
        raise ValueError("每轮至少填写「数据集 | 评测条件 | 实测指标」。第 4 列可填报告，5 列时首列为技术方案。")
    return dict(zip(ROUND_KEYS[-len(cells):], cells))


def _is_header(row):
    return (row["dataset"], row["condition"]) in (("数据集", "评测条件"), ("dataset", "condition"))


def load_rounds(path: Path) -> list:
    """支持三至五列 TSV、JSON 数组及含 rounds 的经验或报告。"""
    require_report = False
    if path.suffix.lower() == ".json":
        data = load_json(path)
        rows = data.get("rounds") if isinstance(data, dict) else data
        require_report = isinstance(data, dict) and ("report_id" in data or data.get("kind") == "report")
    else:
        rows = [_split_row(s) for s in _read(path).splitlines() if s.strip()]
        if rows and _is_header(rows[0]):
            rows.pop(0)
    _check_rounds(rows, require_report=require_report)
    return rows


def _records(repo, kind):
    pattern = "members/*/experiences/*.json" if kind == "note" else "knowledge/*/*.json"
    for path in sorted(repo.glob(pattern)):
        rel = path.relative_to(repo).as_posix()
        yield rel, _object(repo, rel)


def _required_text(entry, keys):
    labels = {"title": "实践结论", "reflection": "经验与反思", "result": "实测变化"}
    for key in keys:
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            label = labels.get(key, key) if entry.get("kind") != "library" else key
            raise ValueError(f"缺少必填内容：{label}。")


def _rules(repo):
    rules = _object(repo, "rules.json")
    if any(type(rules.get(k)) is not int or rules[k] < 1 for k in ("min_rounds", "max_title")):
        raise ValueError("请检查仓库的 rules.json。")
    return rules


def _check_evaluation(entry, catalog, rules):
    _required_text(entry, EVALUATION_TEXT)
    if entry["topic"] not in catalog["modules"].get(entry["module"], []):
        raise ValueError("模块与技术点不匹配，请核对评测报告或最新地图。")
    rows = entry.get("rounds")
    _check_rounds(rows, require_report="report_id" in entry)
    if len(rows) < rules["min_rounds"]:
        raise ValueError(f"当前规则要求至少 {rules['min_rounds']} 轮评测。")
    for key, minimum in (("adopt", 0), ("baseline", 1), ("final", 1)):
        if key in entry and (type(entry[key]) is not int or not minimum <= entry[key] <= len(rows)):
            raise ValueError(f"{key} 指定的轮次不在评测记录中。")
    if "report_id" in entry:
        _required_text(entry, ("report_id",))
        if len(rows) > 1 and (not {"baseline", "final"} <= entry.keys()
                              or entry["baseline"] == entry["final"]):
            raise ValueError("多轮评测报告须标明不同的基线轮次 baseline 和最终轮次 final。")


def report_fields(repo, report, expected_id=None):
    """仅取评测事实，忽略报告中的代填文字及与投稿无关的原始数据。"""
    if not isinstance(report, dict) or report.get("kind") != "report":
        raise ValueError("请提供 kind 为 report 的评测报告 JSON。完整经验请用 --from-json。")
    _required_text(report, ("report_id",))
    if expected_id and report["report_id"] != expected_id:
        raise ValueError("文件内的报告 ID 与输入的编号不一致，请核对后重新导入。")
    _check_evaluation(report, _catalog(repo), _rules(repo))
    fields = {key: report[key] for key in REPORT_FIELDS if key in report}
    fields.setdefault("adopt", 0)
    fields.setdefault("baseline", 1)
    fields.setdefault("final", 1)
    return fields


def validate(repo: Path, entry: dict, login: str, target: str) -> None:
    if not isinstance(entry, dict):
        raise ValueError("提交内容应为 JSON 对象。")
    kind = entry.get("kind")
    template = _template(repo, kind)
    note = kind == "note"
    match = re.fullmatch(NOTE_PATH if note else BOOK_PATH, target)
    if not match or match[1] != login or (repo / target).resolve() != repo.resolve() / target:
        raise ValueError("只允许提交到本人的对应目录。")
    # 已初始化的本地演练仓库可能仍使用旧模板。
    extra = entry.keys() - template.keys() - ({"ref", "baseline", "final", "reflection", "report_id"} if note else set())
    if extra:
        raise ValueError(f"包含模板以外的字段：{', '.join(sorted(extra))}")
    _required_text(entry, ("title", "reflection") if note else ("title", "type", "idea"))
    for key in (("idea", "limit", "ref") if note else ("url", "tag")):
        if not isinstance(entry.get(key, ""), str):
            raise ValueError(f"{key} 只能填写一项文本。")

    rules = _rules(repo)
    catalog = _catalog(repo)
    title = entry["title"].strip()
    if len(title) > rules["max_title"]:
        raise ValueError(f"标题或实践结论不能超过 {rules['max_title']} 字。")
    if note:
        _check_evaluation(entry, catalog, rules)
        ref = entry.get("ref")
        if ref:
            if not re.fullmatch(NOTE_PATH, ref) or ref == target:
                raise ValueError("请提供另一条原始实践的仓库路径。")
            original = _object(repo, ref)
            if any(original.get(k) != entry[k] for k in ("module", "topic")):
                raise ValueError("复现或迁移只能引用同一技术点的原始记录。")
    else:
        if entry["type"] not in catalog["types"] or (entry.get("tag") and entry["tag"] not in catalog["tags"]):
            raise ValueError("请使用有效的资料类型，最多选择一个已有标签。")
        url = entry.get("url", "")
        if (url or entry["type"] != "技术分享") and not _url(url):
            raise ValueError("请提供有效的 HTTP(S) 链接，技术分享可留空。")
    for path, other in _records(repo, kind):
        if path == target:
            continue
        same_title = title == other.get("title", "").strip()
        if note:
            if same_title and path.split("/")[1] == login and all(other.get(k) == entry[k] for k in ("module", "topic", "version")):
                raise ValueError(f"同版本已有同名经验，请修订原记录：{path}")
        elif same_title or (url and url == other.get("url")):
            raise ValueError(f"已有相同标题或链接的知识资料：{path}")


# 提示仅用于解释选项，名称和顺序仍以同步后的 map.json 为准。
MODULE_HINTS = {
    "任务与规划": "理解目标、拆分任务、调整计划",
    "上下文管理": "组织每轮输入，控制上下文长度",
    "记忆与会话": "保存状态，跨轮次或会话恢复进度",
    "模型交互": "选择模型、发送请求、解析回复",
    "核心循环": "决定下一步动作、出错后如何继续、何时停止",
    "工具与环境": "接入工具、执行操作、返回结果",
    "预算与权限": "限制运行成本，控制可执行的操作",
    "任务验证": "检查实际产物是否满足要求",
    "轨迹与评测": "记录运行过程，对比和复现实验",
}

TOPIC_HINTS = {
    "任务解析": "提取任务目标和约束",
    "验收条件": "把预期结果写成可检查的条件",
    "任务拆解": "拆分步骤，确定先后顺序和依赖",
    "动态重规划": "遇到阻碍或获得新信息后调整计划",
    "上下文构建": "把指令、对话和工具结果组合成一次输入",
    "信息选择": "按相关性筛选本轮要带上的材料",
    "上下文压缩": "用摘要等方式缩短历史记录，保留关键事实",
    "历史信息卸载": "把长内容存到外部，只在输入中保留引用",
    "动态检索": "需要时再查找并读回相关原文",
    "预算分配": "为指令、历史、工具结果和输出分配窗口空间",
    "短期状态": "记住本次运行的进度和已知事实",
    "会话恢复": "中断后从上次保存的进度继续",
    "长期记忆": "保存可跨会话复用的知识",
    "记忆失效": "更新或移除过期、冲突的记忆",
    "模型适配": "适配不同模型的消息格式和接口",
    "响应解析": "区分文本、工具请求和格式错误",
    "流式处理": "接收并拼接模型分段返回的内容",
    "模型路由": "按任务要求选择模型",
    "循环调度": "根据当前状态安排下一轮模型或工具调用",
    "动作分发": "把模型给出的动作交给对应的执行方",
    "错误恢复": "出错后重试或让模型纠正",
    "运行终止": "判断何时结束运行，记录结束原因",
    "工具注册": "向模型提供可用工具和参数定义",
    "参数校验": "执行前检查参数是否完整、有效",
    "沙箱执行": "隔离运行环境，限制读写范围",
    "结果反馈": "把工具输出和错误返回给模型",
    "调用预算": "限制模型调用次数",
    "时间预算": "控制运行时长，预留收尾时间",
    "权限校验": "检查能否使用某个工具或访问某个路径",
    "操作审批": "在需要授权的操作前暂停并请求确认",
    "完成条件检查": "逐项检查所需文件、字段或变更是否齐全",
    "独立验收": "用独立检查器验证实际产物",
    "回归验证": "重跑已有任务，检查改动是否引入退化",
    "失败回传": "把未通过的检查和证据反馈给模型",
    "事件记录": "按时间记录模型、工具和环境的动作",
    "用量统计": "统计耗时、调用次数和 Token 用量",
    "同题对照": "在相同条件下比较同一组题的实验结果",
    "交叉复现": "由其他成员复测，或换项目验证效果",
}


def _pick(label, options, default="", *, hints=None, example=None):
    options = list(options)
    if not options:
        raise ValueError(f"公共地图中没有可用的{label}。")
    width = max((len(name) for name in options if hints and name in hints), default=0)
    for i, name in enumerate(options, 1):
        line = f"  {i}. {name}"
        if hints and name in hints:
            line += "　" * (width - len(name) + 1) + hints[name]
        print(line)
    if example in options:
        print(f"跟着教程练习时，输入 {options.index(example) + 1} 选择「{example}」。")
    numbers = f"1–{len(options)}" if len(options) > 1 else "1"
    prompt = f"请输入{label}编号（{numbers}）或完整名称，按回车确认"
    while True:
        choice = _ask(prompt, default)
        if choice in options:
            return choice
        if choice.isdecimal() and 1 <= int(choice) <= len(options):
            return options[int(choice) - 1]
        print(f"没有这个{label}，请按上面的列表重新选择。")


def _ask(label, default="", optional=False):
    hint = f" [回车使用 {default}]" if default != "" else ""
    if optional:
        hint += "（选填，输入 - 清空）" if default else "（选填，回车跳过）"
    while True:
        value = input(f"{label}{hint} > ").strip()
        if value or default != "" or optional:
            return "" if optional and value == "-" else value or str(default)
        print("此项不能为空。")


def _choose_issue(repo, login, entry, tutorial):
    notes = {path: row for path, row in _records(repo, "note")
             if all(entry[k] == row.get(k) for k in ("module", "topic"))}
    if notes:
        mine = [p for p in notes if p.split("/")[1] == login]
        issues = list(dict.fromkeys(n["issue"] for n in notes.values()))
        print(f"已收录 {len(issues)} 个问题、{len(notes)} 条实践")
        for path, n in notes.items():
            print(f"  {n['issue']}  @{path.split('/')[1]}  {n['title']}")
        modes = ["补充已有问题", "复现或迁移"] + (["修订我的经验"] if mine else []) + ["新增技术问题"]
        print("这次实验和已有实践有什么关系？")
        mode = _pick("提交类型", modes, hints={
            "补充已有问题": "用自己的实验回答同一个问题",
            "复现或迁移": "选一条已有实践，复测或换场景验证",
            "修订我的经验": "更新自己已提交的记录",
            "新增技术问题": "记录列表里还没有的问题",
        }, example="补充已有问题" if tutorial else None)
        if mode == "补充已有问题":
            entry["issue"] = _pick("技术问题", issues)
            return None
        if mode != "新增技术问题":
            paths = mine if mode == "修订我的经验" else list(notes)
            for i, path in enumerate(paths, 1):
                n = notes[path]
                print(f"  {i}. @{path.split('/')[1]}  {n['version']}  {n['title']}")
            path = paths[_number("原始实践编号", 1, len(paths), 1) - 1]
            if mode == "修订我的经验":
                entry.update(notes[path])
                return path
            entry.update(ref=path, issue=notes[path]["issue"])
            return None
    else:
        print("该技术点还没有实践，你可以提出第一个问题。")
    entry["issue"] = _ask("新增技术问题（这次实验想解决什么问题？）")
    return None


def _number(label, low, high, default):
    while True:
        n = _ask(label, default)
        if n.isdecimal() and low <= int(n) <= high:
            return int(n)
        print(f"请输入 {low} 到 {high} 之间的轮次或编号。")


def _input_rounds(previous):
    print("每轮一行，输入「数据集 | 评测条件 | 实测指标」，也可直接粘贴表格。")
    print("例如　工具任务集 A | 模型 M1 | 通过 14/20 题")
    print("第 4 列可附报告编号或链接。若要补充技术方案，请用 5 列，首列填方案，末列报告可留空。")
    print("空行结束。" + ("直接回车保留原有评测。" if previous else ""))
    rows = []
    while True:
        line = input(f"第 {len(rows) + 1} 轮 > ")
        if not line.strip():
            if rows or previous:
                return rows or previous
            print("请至少录入一轮实测数据。")
            continue
        try:
            row = _split_row(line)
            if not rows and _is_header(row):
                continue
            _check_rounds([row])
            rows.append(row)
        except ValueError as error:
            print(error)


def _write_experience(entry, *, revision=False, written=None):
    if written is not None:
        entry.update(written)
        print(f"已从 Markdown 导入实践结论和经验与反思。\n实践结论　{entry['title']}")
        return
    print("请用自己的话写下两项内容，无需重复填写评测数字。")
    entry["title"] = _ask("实践结论（必填）这次实验有什么发现？", entry.get("title", "") if revision else "")
    entry["reflection"] = _ask("经验与反思（必填）有什么教训或建议值得同伴借鉴？",
                               entry.get("reflection", "") if revision else "")
    entry["idea"] = _ask("技术方案", entry.get("idea", ""), True)
    entry["limit"] = _ask("适用边界", entry.get("limit", ""), True)


def show_report(entry):
    print(f"\n评测报告 {entry['report_id']} · Harness {entry['version']}")
    print(f"技术归属　{entry['module']} › {entry['topic']}")
    print(f"技术问题　{entry['issue']}")
    for i, row in enumerate(entry["rounds"], 1):
        labels = [name for key, name in (("baseline", "基线"), ("final", "最终"), ("adopt", "采用"))
                  if entry.get(key) == i]
        suffix = "（" + "、".join(labels) + "）" if labels else ""
        print(f"  第 {i} 轮{suffix}　" + " · ".join(row[k] for k in ROUND_KEYS if row.get(k)))
    print(f"实测变化　{entry['result']}")


def create_from_report(repo, fields, *, written=None):
    entry = _template(repo, "note")
    entry.update(fields)
    print("\n第 1/2 步 · 核对报告自动带入的内容")
    show_report(entry)
    if written is None:
        print("若技术归属或结果不对，请按 Ctrl+C 退出，核对报告后再导入。")
        print("\n第 2/2 步 · 撰写实践经验")
    else:
        print("\n第 2/2 步 · 导入实践经验")
    _write_experience(entry, written=written)
    return entry


def create(repo: Path, login: str, kind: str, *, data: dict | None = None,
           rounds: list | None = None, tutorial: bool = False,
           written: dict | None = None) -> tuple[dict, str | None]:
    """返回本次条目和可选的修订路径。由调用方生成新路径，再调用 validate。"""
    entry = _template(repo, kind)
    if rounds is not None:
        if kind != "note":
            raise ValueError("只有实践经验可以导入评测记录。")
        _check_rounds(rounds)
    if data is not None:
        if not isinstance(data, dict) or data.get("kind") != kind:
            raise ValueError("请检查导入文件的 kind 与提交类型是否匹配。")
        entry.update(data)
        if rounds is not None:
            if entry.get("report_id"):
                raise ValueError("已有报告 ID 的经验不能单独替换轮次，请重新导入完整报告。")
            entry["rounds"] = rounds
        return entry, None

    catalog = _catalog(repo)
    if kind == "library":
        entry["title"] = _ask("资料标题")
        entry["type"] = _pick("类型", catalog["types"], entry.get("type", ""))
        tag = _pick("知识标签", ["不加标签", *catalog["tags"]], "不加标签")
        entry["tag"] = "" if tag == "不加标签" else tag
        entry["url"] = _ask("来源链接", optional=entry["type"] == "技术分享")
        entry["idea"] = _ask("分享理由或技术内容")
        print("知识资料需人工审核并合并后进入公共知识库。")
        return entry, None

    print("\n创建经验草稿 · 填完后保存在本机，提交需另行确认。")
    if rounds is not None:
        print(f"已导入 {len(rounds)} 轮评测，稍后核对。")
    print("\n第 1/5 步 · 选择模块")
    print("这次实验主要改进了 Harness 的哪一部分？")
    entry["module"] = _pick("模块", catalog["modules"], hints=MODULE_HINTS,
                            example="上下文管理" if tutorial else None)
    print(f"\n第 2/5 步 · 选择技术点　已选模块「{entry['module']}」")
    print("具体改了什么？请选择最符合这次实验的一项。")
    tutorial = tutorial and entry["module"] == "上下文管理"
    entry["topic"] = _pick("技术点", catalog["modules"][entry["module"]], hints=TOPIC_HINTS,
                           example="上下文压缩" if tutorial else None)
    print(f"\n第 3/5 步 · 关联技术问题　{entry['module']} › {entry['topic']}")
    revision = _choose_issue(repo, login, entry, tutorial and entry["topic"] == "上下文压缩")
    if revision and entry.get("report_id"):
        if rounds is not None:
            raise ValueError("已有报告 ID 的经验不能单独替换轮次，请重新导入完整报告。")
        print("\n第 4/5 步 · 核对原评测报告")
        show_report(entry)
        print("\n第 5/5 步 · 修订实践经验")
        _write_experience(entry, revision=True, written=written)
        return entry, revision
    print(f"\n第 4/5 步 · 核对评测　{entry['issue']}")
    print("手工记录 · 请提供实测数据，无需评测平台或报告 ID。")
    if not revision:
        entry["version"] = _ask("本次实验的 Harness 版本（例如 v1.4）", entry.get("version", ""))
    previous = (entry["rounds"], entry.get("baseline"), entry.get("final"))
    rows = rounds if rounds is not None else _input_rounds(entry["rounds"])
    _check_rounds(rows)
    entry["rounds"] = rows
    for i, r in enumerate(rows, 1):
        print(f"{i}. " + " · ".join(r[k] for k in ROUND_KEYS if r.get(k)))
    if len(rows) > 1:
        print("基线轮次用作对照，最终轮次用来和基线比较。")
        entry["baseline"] = _number("基线轮次", 1, len(rows), min(entry.get("baseline", 1), len(rows)))
        entry["final"] = _number("最终轮次", 1, len(rows), min(entry.get("final", len(rows)), len(rows)))
        baseline, final = entry["baseline"], entry["final"]
        summary = f"第 {baseline} 轮 {rows[baseline - 1]['metric']}，第 {final} 轮 {rows[final - 1]['metric']}"
    else:
        entry.pop("baseline", None)
        entry.pop("final", None)
        summary = rows[0]["metric"]
    if revision and previous == (rows, entry.get("baseline"), entry.get("final")):
        summary = entry["result"]
    entry["result"] = _ask("实测变化（可直接确认或改写）", summary)
    print("\n第 5/5 步 · 总结实践经验")
    _write_experience(entry, revision=bool(revision), written=written)
    adopted = entry.get("adopt", 0)
    entry["adopt"] = _number("你的 Harness 实际采用了哪一轮？未采用填 0", 0, len(rows), adopted if adopted <= len(rows) else 0)
    return entry, revision
