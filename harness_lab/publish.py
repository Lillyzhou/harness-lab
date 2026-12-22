"""在同一仓库更新独立的浏览分支。仅由 main 的发布工作流调用。"""
import argparse
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .approval import verify_changes
from .repository import git, identity, remote_tip

BRANCH = "codex/team-view"
MARKER = ".harness-team-view"


def published_base(repo):
    old = remote_tip(repo, BRANCH)
    if not old:
        return None, None
    git(repo, "fetch", "--no-tags", "--no-recurse-submodules", "origin", f"refs/heads/{BRANCH}")
    if git(repo, "rev-parse", "FETCH_HEAD") != old or not git(repo, "ls-tree", old, "--", MARKER):
        raise ValueError("浏览分支已改变或不是自动生成的分支，已停止发布。")
    base = git(repo, "show", f"{old}:{MARKER}")
    if not re.fullmatch("[a-f0-9]{40}", base) or git(repo, "merge-base", base, "HEAD") != base:
        raise ValueError("已发布版本与本地主分支历史不一致，请重新同步。")
    return old, base


def publish(repo, output, slug):
    head = git(repo, "rev-parse", "HEAD")
    if (output / MARKER).read_text(encoding="ascii").strip() != head:
        raise ValueError("浏览页与当前代码版本不一致。")
    old, previous = published_base(repo)
    parents = ["-p", old] if old else []
    trusted = {slug.split("/")[0].lower()}
    trusted.update(os.environ.get("HARNESS_REVIEWERS", "").lower().replace(",", " ").split())
    verify_changes(repo, slug, previous, trusted)
    # 独立索引仅收录生成目录，分支历史不包含源仓库、草稿或凭据文件。
    with TemporaryDirectory() as temp:
        env = {"GIT_DIR": git(repo, "rev-parse", "--absolute-git-dir"),
               "GIT_WORK_TREE": str(output.resolve()), "GIT_INDEX_FILE": str(Path(temp) / "index")}
        git(output, "add", "--force", "--all", "--", ".", env=env)
        tree = git(output, "write-tree", env=env)
    if old and tree == git(repo, "rev-parse", old + "^{tree}"):
        print("浏览页已是最新版。")
        return
    commit = git(repo, "commit-tree", tree, *parents, "-m", f"更新技术地图和经验池 · {head[:8]}",
                 env=identity("github-actions[bot]"))
    if remote_tip(repo, "main") != head:
        raise ValueError("main 已有新版本，跳过旧版发布。")
    git(repo, "push", "origin", f"{commit}:refs/heads/{BRANCH}")
    print(f"浏览页已更新至 {head[:8]}。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    publish(Path.cwd(), parser.parse_args().output, os.environ["GITHUB_REPOSITORY"])
