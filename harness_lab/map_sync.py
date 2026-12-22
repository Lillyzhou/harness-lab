"""把演练主分支中已合并的实践写入本机技术地图的数据区。"""
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .entries import NOTE_PATH, load_json
from .repository import git, save_json


MARKER = '<script id="harness-git-data" type="application/json">'


def _merged_notes(repo, commit):
    # 只读同一个已确认的提交，不从工作区、草稿或投稿分支取数据。
    notes = []
    for line in git(repo, "ls-tree", "-r", commit, "--", "members/").splitlines():
        metadata, path = line.split("\t", 1)
        if not re.fullmatch(NOTE_PATH, path) or not metadata.startswith("100644 blob "):
            continue
        entry = json.loads(git(repo, "show", f"{commit}:{path}"))
        if not isinstance(entry, dict) or entry.get("kind") != "note":
            raise ValueError(f"经验格式不正确，未更新网页：{path}")
        notes.append({"path": path, "entry": entry})
    return notes


def sync_map(home, config, commit, page=None):
    binding = home / "map-target.json"
    if page is None:
        if not binding.exists():
            return
        page = Path(load_json(binding)["page"])
    page = page.expanduser().absolute()
    if (page.is_symlink() or not page.is_file() or page.suffix.lower() != ".html"
            or (home / "repository") in page.resolve().parents):
        raise ValueError("请指定独立于仓库副本的本机技术地图 HTML 文件。")
    before = page.read_bytes()
    html = before.decode("utf-8")
    prefix, _, tail = html.partition(MARKER)
    previous, end, suffix = tail.partition("</script>")
    if html.count(MARKER) != 1 or not end:
        raise ValueError("没有找到唯一的技术地图数据区，未修改 HTML。请检查页面版本。")
    if previous.strip() and not isinstance(json.loads(previous), dict):
        raise ValueError("技术地图数据区格式有误，已保留原页面。")

    notes = _merged_notes(home / "repository", commit)
    payload = {"login": config["login"], "commit": commit, "notes": notes}
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    if data != previous:
        with TemporaryDirectory(dir=page.parent) as tmp:
            output = Path(tmp) / page.name
            output.write_bytes((prefix + MARKER + data + end + suffix).encode("utf-8"))
            output.chmod(page.stat().st_mode & 0o777)
            if page.read_bytes() != before:
                raise ValueError("技术地图刚被修改，请重新同步。")
            output.replace(page)
    target = {"page": str(page)}
    if not binding.exists() or load_json(binding) != target:
        save_json(binding, target)
    print(f"已同步技术地图和个人经验池 · main {commit[:8]} · {len(notes)} 条已合并实践")
