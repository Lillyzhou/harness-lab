"""只从指定的 Git 提交构建团队浏览页，不读取工作区中的草稿或其他分支。"""
import argparse
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .entries import BOOK_PATH, NOTE_PATH, _check_evaluation, _required_text, _url
from .portal import write_portal
from .repository import git

MARKER = '<script id="team-data" type="application/json"></script>'
ROOT = Path(__file__).resolve().parents[1]


def _snapshot(repo, commit, slug, viewer):
    if slug and not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", slug):
        raise ValueError("请使用 GitHub 账号/仓库名，不要填写带凭据的网址。")
    tree = git(repo, "ls-tree", "-rz", commit, "--", "members", "knowledge", "team.json",
               "map.json", "web/index.html", "templates/experience.md")
    blobs = {}
    for row in tree.split("\0"):
        if not row:
            continue
        meta, path = row.split("\t", 1)
        mode, kind, oid = meta.split()
        if mode != "100644" or kind != "blob":
            raise ValueError(f"浏览页只接受普通文件，请检查 {path}")
        blobs[path] = oid

    def read(path):
        if path in blobs:
            return git(repo, "cat-file", "blob", blobs[path]).lstrip("\ufeff")
        # 兼容没有网页和 Markdown 模板的早期本机演练仓库。
        if not slug and path in ("web/index.html", "templates/experience.md"):
            return (ROOT / path).read_text(encoding="utf-8")
        raise ValueError(f"缺少 {path}，请先同步新版仓库。")

    catalog = json.loads(read("map.json"))
    names = json.loads(read("team.json"))["members"] if "team.json" in blobs else {}
    if not isinstance(names, dict):
        raise ValueError("team.json 中的 members 应是 GitHub 登录名到姓名的映射。")
    if viewer:
        names.setdefault(viewer, viewer)
    notes, knowledge = [], []
    for path in blobs:
        if not path.startswith(("members/", "knowledge/")) or path.endswith("/.gitkeep"):
            continue
        is_note = path.startswith("members/")
        match = re.fullmatch(NOTE_PATH if is_note else BOOK_PATH, path)
        if not match:
            raise ValueError(f"不支持的投稿路径 {path}")
        login = match[1]
        entry = json.loads(read(path))
        if not isinstance(entry, dict) or entry.get("kind") != ("note" if is_note else "library"):
            raise ValueError(f"路径与记录类型不符 {path}")
        _required_text(entry, ("title",) if is_note else ("title", "type", "idea"))
        if is_note:
            # 旧经验没有反思字段。当前投稿规则不应阻止阅读以前已合并的实验。
            _check_evaluation(entry, catalog, {"min_rounds": 1})
        elif entry.get("url") and not _url(entry["url"]):
            raise ValueError(f"知识链接格式错误 {path}")
        names.setdefault(login, login)
        group = notes if is_note else knowledge
        group.append(dict(path=path, login=login, entry=entry))

    members = []
    seen = set()
    for login, name in names.items():
        if (not re.fullmatch("[A-Za-z0-9-]+", login) or login.lower() in seen
                or not isinstance(name, str) or not name.strip()):
            raise ValueError(f"请检查 team.json 的姓名和 GitHub 账号大小写，账号为 {login}")
        seen.add(login.lower())
        members.append(dict(login=login, name=name.strip()))
    data = dict(repo=slug, commit=commit, map=catalog, members=members, notes=notes,
                knowledge=knowledge, viewer=viewer, template=read("templates/experience.md").strip() + "\n")
    return data, read("web/index.html")


def build(repo, commit, output, *, slug, viewer="", viewer_name="", interactive_only=False):
    if not re.fullmatch("[a-f0-9]{40,64}", commit):
        raise ValueError("构建必须指定完整的 Git 提交号。")
    data, html = _snapshot(repo, commit, slug, viewer)
    if interactive_only and viewer and viewer_name:
        for member in data["members"]:
            if member["login"] == viewer:
                member["name"] = viewer_name
    if html.count(MARKER) != 1:
        raise ValueError("交互网页缺少唯一的数据区域。")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    html = html.replace(MARKER, MARKER.replace("</script>", payload + "</script>"))
    output.mkdir(parents=True, exist_ok=True)
    if not interactive_only:
        if any(output.iterdir()) or viewer:
            raise ValueError("发布团队目录时必须使用空目录且不指定个人身份。")
        write_portal(output, data)
        (output / ".harness-team-view").write_text(commit + "\n", encoding="ascii")
    with TemporaryDirectory(dir=output) as temp:
        path = Path(temp) / "index.html"
        path.write_text(html, encoding="utf-8")
        path.replace(output / "index.html")
    print(f"已生成 {len(data['members'])} 位成员、{len(data['notes'])} 条经验、{len(data['knowledge'])} 条知识。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    build(Path.cwd(), git(Path.cwd(), "rev-parse", "HEAD"), args.output, slug=args.repo)
