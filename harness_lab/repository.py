"""只操作专用副本和临时索引。草稿、成员的开发工作区均不参与 Git 暂存。"""
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .entries import load_json


def run(cwd, *args, stdin=None, env=None):
    settings = {k: v for k, v in os.environ.items()
                if k not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"}}
    settings.update(GIT_TERMINAL_PROMPT="0", GH_PROMPT_DISABLED="1", GIT_NO_REPLACE_OBJECTS="1")
    settings.update(env or {})
    try:
        result = subprocess.run(args, input=stdin, cwd=cwd, env=settings, timeout=60,
                                capture_output=True, text=True, encoding="utf-8")
    except FileNotFoundError as exc:
        raise RuntimeError(f"找不到 {args[0]}，请检查安装和工作目录。") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{args[0]} 超时，请稍后重试。") from exc
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip() or f"{args[0]} 执行失败。")
    return result.stdout.strip()


def git(repo, *args, **options):
    # 不覆盖成员电脑上的全局凭据配置。
    auth = ["-c", "credential.https://github.com.helper=",
            "-c", "credential.https://github.com.helper=!gh auth git-credential"]
    return run(repo, "git", *auth, *args, **options)


def identity(login):
    return {"GIT_AUTHOR_NAME": login, "GIT_COMMITTER_NAME": login,
            "GIT_AUTHOR_EMAIL": f"{login}@users.noreply.github.com",
            "GIT_COMMITTER_EMAIL": f"{login}@users.noreply.github.com"}


def save_json(path, data):
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as tmp:
        file = Path(tmp) / "record"
        file.write_text(text, encoding="utf-8")
        file.replace(path)


def check_copy(repo, config):
    if not (repo / ".git").is_dir():
        raise ValueError(f"找不到独立公共仓库副本：{repo}")
    if any(git(repo, "remote", "get-url", "--all", *opts, "origin") != config["url"]
           for opts in ([], ["--push"])):
        raise ValueError("公共副本的远程地址已变更，请检查 origin。")
    if git(repo, "branch", "--show-current") != config["branch"]:
        raise ValueError(f"公共副本不在 {config['branch']} 分支，请先检查 {repo}。")
    changes = git(repo, "status", "--porcelain", "-z", "--untracked-files=all").split("\0")
    # 访达会在浏览过的目录写入 .DS_Store。已跟踪文件的任何改动仍会阻止同步。
    if any(row and not (row.startswith("?? ") and Path(row[3:]).name == ".DS_Store") for row in changes):
        raise ValueError(f"公共副本存在未提交的修改，已停止同步。请先保留或处理这些改动：{repo}")


def update_summary(repo, old, new):
    changes = git(repo, "diff", "--name-only", "--no-renames", old, new, "--").splitlines()
    details = []
    if "map.json" in changes:
        def points(ref):
            catalog = json.loads(git(repo, "show", f"{ref}:map.json"))
            return {(m, t) for m, topics in catalog["modules"].items() for t in topics}

        before, after = points(old), points(new)
        details.append(f"地图更新（技术点新增 {len(after-before)}，移除 {len(before-after)}）")
    for key, title in [("members/", "经验"), ("knowledge/", "知识"),
                       ("templates/", "模板"), ("rules.json", "校验规则")]:
        count = sum(p.startswith(key) for p in changes)
        if count:
            details.append(f"{title}更新 {count} 项")
    if any(p.startswith("harness_lab/") for p in changes):
        details.append("工具有更新，已安装的 CLI 可重新安装升级")
    return "，".join(details) or f"更新了 {len(changes)} 个文件"


def questions(repo):
    result = set()
    for path in repo.glob("members/*/experiences/*.json"):
        if path.resolve() != path:
            raise ValueError("经验目录中存在链接，请检查公共仓库。")
        note = load_json(path)
        result.add((note["module"], note["topic"], note["issue"].strip()))
    return result


def sync(repo, config, allow_cache=False):
    print("正在检查公共仓库更新…", flush=True)
    check_copy(repo, config)
    branch = config["branch"]
    old = git(repo, "rev-parse", "HEAD")
    try:
        git(repo, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "origin",
            f"refs/heads/{branch}")
    except RuntimeError as exc:
        if not allow_cache:
            raise RuntimeError(f"未能核对远程版本，本次操作已停止。{exc}") from exc
        print(f"无法连接远程仓库，暂用缓存 {old[:8]} 创建本地草稿，提交时将重新检查。")
        return old
    new = git(repo, "rev-parse", "FETCH_HEAD")
    if old == new:
        print(f"公共仓库已是最新版本 · {branch} {old[:8]}")
        return old
    if git(repo, "merge-base", old, new) != old:
        raise ValueError(f"本地存在独有提交或历史已分叉，未覆盖任何修改。请检查 {repo}。")
    count = git(repo, "rev-list", "--count", f"{old}..{new}")
    summary = update_summary(repo, old, new)
    before = questions(repo)
    git(repo, "merge", "--ff-only", "--quiet", new)
    added = questions(repo) - before
    if added:
        summary += f"，新增技术问题 {len(added)} 个"
    print(f"已同步 {count} 个提交 · {new[:8]}  {summary}")
    return new


def make_commit(repo, parent, target, entry, login):
    """基于指定提交创建单文件变更，全程不切换分支。"""
    content = json.dumps(entry, ensure_ascii=False, indent=2) + "\n"
    if len(content.encode()) > 500_000:
        raise ValueError("单条提交不得超过 500 KB。")
    blob = git(repo, "hash-object", "-w", "--stdin", stdin=content)
    with TemporaryDirectory() as temp:
        index = {"GIT_INDEX_FILE": str(Path(temp) / "index")}
        git(repo, "read-tree", parent, env=index)
        git(repo, "update-index", "--add", "--cacheinfo", "100644", blob, target, env=index)
        tree = git(repo, "write-tree", env=index)
    if tree == git(repo, "rev-parse", parent + "^{tree}"):
        return parent
    return git(repo, "commit-tree", tree, "-p", parent, "-m", entry["title"], env=identity(login))


def remote_tip(repo, branch):
    rows = git(repo, "ls-remote", "--heads", "origin", f"refs/heads/{branch}")
    return rows.split()[0] if rows else None


def github_user(home):
    return run(home, "gh", "api", "--hostname", "github.com", "user", "--jq", ".login")


def pr_info(repo, config, branch):
    fields = "number,url,state,isDraft,reviewDecision,statusCheckRollup"
    rows = json.loads(run(repo, "gh", "pr", "list", "-R", config["repo"],
                          "--head", branch, "--base", config["branch"], "--state", "all",
                          "--limit", "1", "--json", fields))
    return rows[0] if rows else None


def create_pr(repo, config, branch, entry, target, ready):
    kind = "经验" if entry["kind"] == "note" else "知识"
    return run(repo, "gh", "pr", "create", "-R", config["repo"],
               "--base", config["branch"], "--head", branch,
               "--title", f"{kind} · {entry['title']}",
               "--body", f"提交文件：{target}\n\n" + (
                   "公共知识需经过人工审核后合并。" if kind == "知识" else
                   "请核对实践结论与各轮数据集、评测条件和指标。若附有报告，请一并核实。"),
               *([] if ready else ["--draft"]))
