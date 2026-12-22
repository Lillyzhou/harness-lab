"""用已合并的数据生成 GitHub 上可直接阅读的 Markdown 目录。"""
from collections import defaultdict
from pathlib import Path
import re
from urllib.parse import quote

from .entries import _url


# 只允许生成器添加排版和链接。投稿中的 Markdown 及 HTML 均显示为原文。
_ENTITIES = str.maketrans({c: f"&#{ord(c)};" for c in r"\*_[]()<>#+!|~=$@:&`"})


def _text(value):
    escaped = str(value).translate(_ENTITIES)
    escaped = re.sub(r"(?m)^([ \t]*)-", r"\1&#45;", escaped)
    escaped = re.sub(r"(?im)(\bwww|^[ \t]*\d+)\.", r"\1&#46;", escaped)
    return "<br>".join(escaped.splitlines())


def _external(label, url):
    if not url or not _url(url) or re.search(r"[\\\x00-\x1f\x7f]", url):
        return _text(label)
    target = quote(url, safe=":/?#%&=+.,;-").replace("&", "&amp;")
    return f"[{_text(label)}]({target})"


def _save(output, path, blocks):
    file = output / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


def _detail(note, author, topic, links):
    adopted = note.get("adopt")
    status = f"已采纳第 {adopted} 轮" if adopted else "未采纳"
    blocks = [f"[技术地图](../README.md) › {topic}", "# " + _text(note["title"]),
              f"{author} · Harness {_text(note['version'])} · {status}",
              "**技术问题**　" + _text(note["issue"]), "**实测变化**　" + _text(note["result"])]
    if note.get("ref") in links:
        blocks.append("[查看借鉴的实践](../" + links[note["ref"]] + ")")
    for field, label in (("reflection", "经验与反思"), ("idea", "技术方案"), ("limit", "适用边界")):
        if note.get(field):
            blocks.extend(["## " + label, _text(note[field])])
    blocks.append(f"## 评测过程 · {len(note['rounds'])} 轮")
    for i, row in enumerate(note["rounds"], 1):
        labels = [label for key, label in (("baseline", "基线"), ("final", "最终"), ("adopt", "采纳"))
                  if note.get(key) == i]
        blocks.append(" · ".join([f"### 第 {i} 轮", *labels]))
        report = row.get("report", "")
        fields = [f"- {label}　{_text(row[key])}" for key, label in
                  (("method", "方法"), ("dataset", "数据集"), ("condition", "评测条件"), ("metric", "结果"))
                  if row.get(key)]
        fields.append("- 评测报告　" + (_external(report, report) if report else "手工记录"))
        blocks.append("\n".join(fields))
    return blocks


def write_portal(output: Path, data: dict) -> None:
    names = {member["login"]: _text(member["name"]) for member in data["members"]}
    by_member = defaultdict(list)
    by_topic = defaultdict(lambda: defaultdict(list))
    links = {}
    for item in data["notes"]:
        login, note, path = item["login"], item["entry"], item["path"]
        links[path] = f"notes/{login}__{Path(path).stem}.md"
        by_member[login].append(item)
        by_topic[note["module"], note["topic"]][note["issue"].strip()].append(item)

    def author(login, prefix="../"):
        return f"[{names[login]} ({_text(login)})]({prefix}people/{login}.md)"

    def summary(item):
        note = item["entry"]
        return (f"[{_text(note['title'])}](../{links[item['path']]})  \n"
                f"{_text(note['version'])} · {len(note['rounds'])} 轮评测 · {_text(note['result'])}")

    nav = "[公共知识库](knowledge.md) · [下载互动版](index.html)"
    if data["repo"]:
        nav += f" · [投稿指南](https://github.com/{data['repo']}/blob/main/README.md)"
    home = ["# Harness Lab", nav, "打开互动版文件页后，点击下载并在本地浏览器打开。",
            f"已合并 {len(links)} 条实践 · {len(data['knowledge'])} 条知识 · main {data['commit'][:8]}",
            "## 技术地图", "点击带数字的技术点，按问题查看成员实践。"]
    topic_links = {}
    for i, (module, topics) in enumerate(data["map"]["modules"].items(), 1):
        row = []
        for j, topic in enumerate(topics, 1):
            issues = by_topic[module, topic]
            if not issues:
                row.append(_text(topic))
                continue
            path = f"topics/{i}-{j}.md"
            count = sum(map(len, issues.values()))
            row.append(f"[{_text(topic)} {count}]({path})")
            topic_links[module, topic] = f"{_text(module)} › [{_text(topic)}](../{path})"
            blocks = ["[技术地图](../README.md)", f"# {_text(module)} › {_text(topic)}"]
            for issue, items in issues.items():
                blocks.append("## " + _text(issue))
                blocks.extend(author(item["login"]) + " · " + summary(item) for item in items)
            _save(output, path, blocks)
        home.append(f"**{_text(module)}**  \n" + " · ".join(row))

    home.append("## 成员 Harness")
    for login, name in names.items():
        items = by_member[login]
        home.append(f"{author(login, '')} · {len(items)} 条实践")
        blocks = ["[技术地图](../README.md)", f"# {name} 的 Harness", f"共 {len(items)} 条实践"]
        for item in items:
            note = item["entry"]
            topic = topic_links[note["module"], note["topic"]]
            blocks.extend(["## " + topic, summary(item)])
            _save(output, links[item["path"]], _detail(note, author(login), topic, links))
        _save(output, f"people/{login}.md", blocks)
    if not names:
        home.append("暂未登记成员。")
    if not data["repo"]:
        home.extend(["## 投稿指南", "在源仓库 main 分支打开 README.md 查看投稿步骤。"])
    _save(output, "README.md", home)

    library = ["[技术地图](README.md)", "# 公共知识库", f"共 {len(data['knowledge'])} 条已合并资料"]
    for item in data["knowledge"]:
        entry = item["entry"]
        labels = [_text(entry["type"]), author(item["login"], "")]
        if entry.get("tag"):
            labels.insert(1, _text(entry["tag"]))
        library.extend(["## " + _external(entry["title"], entry.get("url")),
                        " · ".join(labels), _text(entry["idea"])])
    _save(output, "knowledge.md", library)
