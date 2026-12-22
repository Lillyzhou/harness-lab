"""Harness Lab 的经验与知识表单，供命令行和仓库校验共用。"""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

ROUND_KEYS = ("method", "dataset", "condition", "metric", "report")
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


def _check_rounds(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("请提供至少一轮评测。")
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or row.keys() - set(ROUND_KEYS):
            raise ValueError(f"第 {i} 轮字段不符合评测模板。")
        for key in ROUND_KEYS:
            value = row.get(key, "")
            if not isinstance(value, str) or (key != "method" and not value.strip()) or re.search(r"[|｜\t\r\n]", value):
                raise ValueError(f"请检查第 {i} 轮的 {key} 字段。")
        report = row["report"]
        if re.search(r"[:/\s]", report) and not _url(report):
            raise ValueError(f"第 {i} 轮请提供报告编号或有效的 HTTP(S) 链接。")


def _split_row(line):
    cells = [s.strip() for s in re.split(r"[\t|｜]", line)]
    if len(cells) not in (4, 5):
        raise ValueError("每轮需要 4 列数据，可在最前面加一列技术方案。")
    return dict(zip(ROUND_KEYS[-len(cells):], cells))


def load_rounds(path: Path) -> list:
    """支持网页四列/五列 TSV 及 JSON 数组或含 rounds 的经验文件。"""
    if path.suffix.lower() == ".json":
        data = load_json(path)
        rows = data.get("rounds") if isinstance(data, dict) else data
    else:
        rows = [_split_row(s) for s in _read(path).splitlines() if s.strip()]
        if rows and (rows[0]["dataset"], rows[0]["condition"]) in (
            ("数据集", "评测条件"), ("dataset", "condition")
        ):
            rows.pop(0)
    _check_rounds(rows)
    return rows


def _records(repo, kind):
    pattern = "members/*/experiences/*.json" if kind == "note" else "knowledge/*/*.json"
    for path in sorted(repo.glob(pattern)):
        rel = path.relative_to(repo).as_posix()
        yield rel, _object(repo, rel)


def validate(repo: Path, entry: dict, login: str, target: str) -> None:
    if not isinstance(entry, dict):
        raise ValueError("提交内容应为 JSON 对象。")
    kind = entry.get("kind")
    template = _template(repo, kind)
    note = kind == "note"
    match = re.fullmatch(NOTE_PATH if note else BOOK_PATH, target)
    if not match or match[1] != login or (repo / target).resolve() != repo.resolve() / target:
        raise ValueError("只允许提交到本人的对应目录。")
    extra = entry.keys() - template.keys() - ({"ref", "baseline", "final"} if note else set())
    if extra:
        raise ValueError(f"包含模板以外的字段：{', '.join(sorted(extra))}")
    required = ("module", "topic", "version", "issue", "title", "result") if note else ("title", "type", "idea")
    for key in required:
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            raise ValueError(f"缺少必填内容：{key}")
    for key in (("idea", "limit", "ref") if note else ("url", "tag")):
        if not isinstance(entry.get(key, ""), str):
            raise ValueError(f"{key} 只能填写一项文本。")

    rules = _object(repo, "rules.json")
    catalog = _catalog(repo)
    if any(type(rules.get(k)) is not int or rules[k] < 1 for k in ("min_rounds", "max_title")):
        raise ValueError("请检查仓库的 rules.json。")
    title = entry["title"].strip()
    if len(title) > rules["max_title"]:
        raise ValueError(f"标题或实践结论不能超过 {rules['max_title']} 字。")
    if note:
        if entry["topic"] not in catalog["modules"].get(entry["module"], []):
            raise ValueError("技术点与最新地图不匹配，请重新选择。")
        rows = entry.get("rounds")
        _check_rounds(rows)
        if len(rows) < rules["min_rounds"]:
            raise ValueError(f"当前规则要求至少 {rules['min_rounds']} 轮评测。")
        for key, minimum in (("adopt", 0), ("baseline", 1), ("final", 1)):
            if key in entry and (type(entry[key]) is not int or not minimum <= entry[key] <= len(rows)):
                raise ValueError(f"{key} 指定的轮次不在评测记录中。")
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


def _pick(label, options, default=""):
    options = list(options)
    if not options:
        raise ValueError(f"公共地图中没有可用的{label}。")
    print("   ".join(f"{i}. {name}" for i, name in enumerate(options, 1)))
    while True:
        choice = _ask(label, default)
        if choice in options:
            return choice
        if choice.isdecimal() and 1 <= int(choice) <= len(options):
            return options[int(choice) - 1]
        print("请选择列表中的编号或名称。")


def _ask(label, default="", optional=False):
    hint = f" [{default}]" if default != "" else ""
    if optional:
        hint += "（选填，输入 - 清空）" if default else "（选填）"
    while True:
        value = input(f"{label}{hint} > ").strip()
        if value or default != "" or optional:
            return "" if optional and value == "-" else value or str(default)
        print("此项不能为空。")


def _choose_issue(repo, login, entry):
    notes = {path: row for path, row in _records(repo, "note")
             if all(entry[k] == row.get(k) for k in ("module", "topic"))}
    if notes:
        mine = [p for p in notes if p.split("/")[1] == login]
        issues = list(dict.fromkeys(n["issue"] for n in notes.values()))
        print(f"已收录 {len(issues)} 个问题、{len(notes)} 条实践")
        for path, n in notes.items():
            print(f"  {n['issue']}  @{path.split('/')[1]}  {n['title']}")
        modes = ["补充已有问题", "复现或迁移"] + (["修订我的经验"] if mine else []) + ["新增技术问题"]
        mode = _pick("提交类型", modes)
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
    entry["issue"] = _ask("新增技术问题")
    return None


def _number(label, low, high, default):
    while True:
        n = _ask(label, default)
        if n.isdecimal() and low <= int(n) <= high:
            return int(n)
        print(f"请输入 {low} 到 {high} 之间的轮次或编号。")


def _input_rounds(previous):
    print("逐轮粘贴：数据集 | 评测条件 | 指标结果 | 报告编号或链接。可在最前面加一列技术方案。")
    print("空行结束。" + ("直接回车保留原有评测。" if previous else ""))
    rows = []
    while line := input(f"第 {len(rows) + 1} 轮 > ").strip():
        try:
            row = _split_row(line)
            _check_rounds([row])
            rows.append(row)
        except ValueError as error:
            print(error)
    return rows or previous


def create(repo: Path, login: str, kind: str, *, data: dict | None = None,
           rounds: list | None = None) -> tuple[dict, str | None]:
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

    entry["module"] = _pick("模块", catalog["modules"])
    entry["topic"] = _pick("技术点", catalog["modules"][entry["module"]])
    revision = _choose_issue(repo, login, entry)
    if not revision:
        entry["version"] = _ask("Harness 版本", entry.get("version", ""))
    rows = rounds if rounds is not None else _input_rounds(entry["rounds"])
    _check_rounds(rows)
    entry["rounds"] = rows
    for i, r in enumerate(rows, 1):
        print(f"{i}. {r['dataset']} · {r['condition']} · {r['metric']} · {r['report']}")
    if len(rows) > 1:
        entry["baseline"] = _number("基线轮次", 1, len(rows), min(entry.get("baseline", 1), len(rows)))
        entry["final"] = _number("最终轮次", 1, len(rows), min(entry.get("final", len(rows)), len(rows)))
    else:
        entry.pop("baseline", None)
        entry.pop("final", None)
    entry["title"] = _ask("实践结论", entry["title"])
    entry["result"] = _ask("实测变化", entry["result"])
    entry["idea"] = _ask("技术方案", entry.get("idea", ""), True)
    entry["limit"] = _ask("适用边界", entry.get("limit", ""), True)
    adopted = entry.get("adopt", 0)
    entry["adopt"] = _number("采用轮次，0 表示未采用", 0, len(rows), adopted if adopted <= len(rows) else 0)
    return entry, revision
