"""在公共仓库的可信基线上校验单条贡献，不检出待审核分支。"""

import argparse
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from typing import Optional

if __package__:
    from .entries import load_json, validate
else:
    from entries import load_json, validate


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def check(author: str, ref: str, *, allow_maintenance: bool = False) -> Optional[str]:
    head = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    base = git("merge-base", "HEAD", head).decode().strip()
    # 禁用重命名检测，让跨路径移动显示为一次删除和一次新增。
    changes = git("diff", "--raw", "--no-abbrev", "--no-renames", "-z", base, head, "--")
    fields = changes.split(b"\0")
    # 只在显式允许时跳过纯维护 PR。本地演练的投稿审核始终要求一条实际记录。
    if allow_maintenance and changes and not any(
        path.partition(b"/")[0].lower() in (b"members", b"knowledge") for path in fields[1::2]
    ):
        return None
    if len(fields) != 3:
        raise ValueError("每次 PR 只能新增或修订一条经验或知识资料。")
    meta, name, _ = fields
    _, mode, _, blob, status = meta.decode().split()
    if status not in ("A", "M") or mode != "100644":
        raise ValueError("只允许新增或修改普通 JSON 文件，不支持删除、软链接或可执行文件。")
    target = name.decode()
    login = re.escape(author)
    if not re.fullmatch(rf"(?:members/{login}/experiences|knowledge/{login})/[A-Za-z0-9_-]+\.json", target):
        raise ValueError("文件必须位于 PR 提交人自己的经验或知识目录，且为 JSON 文件。")
    if git("diff", "--name-only", base, "HEAD", "--", target):
        raise ValueError("这条记录已在公共仓库更新，请同步后再提交。")
    if int(git("cat-file", "-s", blob)) > 500_000:
        raise ValueError("单条记录不得超过 500 KB。")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "entry.json"
        path.write_bytes(git("cat-file", "blob", blob))
        entry = load_json(path)
    validate(Path.cwd(), entry, author, target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--author", required=True, help="PR 发起人的 GitHub 登录名")
    parser.add_argument("--head", required=True, help="待校验的提交或分支")
    parser.add_argument("--allow-maintenance", action="store_true", help="允许未改动投稿目录的纯维护 PR")
    args = parser.parse_args()
    try:
        target = check(args.author, args.head, allow_maintenance=args.allow_maintenance)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit("校验失败，请检查提交。" + " ".join(str(exc).splitlines())) from None
    if target is None:
        print("纯维护变更，未改动成员经验或知识资料，无需投稿校验。")
    elif target.startswith("knowledge/"):
        print("知识资料格式校验通过，仍需人工审核后合并。")
    else:
        print("经验格式与引用校验通过，未核验评测平台上的实验结果。")
