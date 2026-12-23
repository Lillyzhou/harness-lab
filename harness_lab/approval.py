"""发布前核对 GitHub 合并记录和人工批准。主分支权限仍须由管理员管理。"""
import json
import re

from .check_submission import submission_owner
from .entries import BOOK_PATH, NOTE_PATH, load_json, validate
from .repository import git, run


def _pages(repo, endpoint):
    pages = json.loads(run(repo, "gh", "api", endpoint, "--paginate", "--slurp"))
    return [item for page in pages for item in page]


def approved(pr, reviews, reviewers):
    # GitHub 按时间正序返回。普通评论不会撤销批准，修改请求和撤审会。
    decisions = {}
    author = pr["user"]["login"].lower()
    for review in reviews:
        actor = (review.get("user") or {}).get("login", "").lower()
        if actor == author or actor not in reviewers or (review.get("user") or {}).get("type") == "Bot":
            continue
        if review["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            decisions[actor] = (review["state"] == "APPROVED"
                                and review["commit_id"] == pr["head"]["sha"]
                                and bool(review.get("submitted_at"))
                                and review["submitted_at"] <= pr["merged_at"])
    return any(decisions.values())


def verify_changes(repo, slug, previous, reviewers):
    # 仅检查本次要新展示的版本。上次发布失败时，下次仍会重新核对所有积压变化。
    roots = ("--", "members", "knowledge")
    files = (git(repo, "diff", "--no-renames", "--name-only", "-z", previous, "HEAD", *roots)
             if previous else git(repo, "ls-tree", "-rz", "--name-only", "HEAD", *roots))
    endpoint = f"repos/{slug}"
    for path in filter(None, files.split("\0")):
        match = re.fullmatch(NOTE_PATH, path) or re.fullmatch(BOOK_PATH, path)
        if not match or not (repo / path).is_file():
            raise ValueError("投稿目录中存在删除、移动或非投稿文件，已保留原发布版本。")
        validate(repo, load_json(repo / path), match[1], path)
        change = git(repo, "log", "-1", "--first-parent", "--format=%H", "--", path)
        prs = _pages(repo, f"{endpoint}/commits/{change}/pulls")
        pr = next((p for p in prs if p.get("merged_at") and p["merge_commit_sha"] == change
                   and p["base"]["ref"] == "main" and p["base"]["repo"]["full_name"].lower() == slug.lower()), None)
        if not pr:
            raise ValueError(f"找不到作者与合并版本均匹配的投稿 PR，请检查 {path}")
        url = f"{endpoint}/pulls/{pr['number']}"
        changed = _pages(repo, url + "/files")
        if (len(changed) != 1 or changed[0]["filename"] != path
                or changed[0]["status"] not in ("added", "modified")
                or changed[0]["sha"] != git(repo, "rev-parse", f"HEAD:{path}")):
            raise ValueError(f"PR #{pr['number']} 必须只含这一条记录，合并时不可改写其内容。")
        member = submission_owner(repo, slug, pr, path, added=changed[0]["status"] == "added")
        if member != match[1]:
            raise ValueError(f"PR #{pr['number']} 的作者与投稿目录不一致。")
        if not approved(pr, _pages(repo, url + "/reviews"), reviewers - {member.lower()}):
            raise ValueError(f"PR #{pr['number']} 的最终版本未找到合并前的有效批准，已停止发布。")
        print(f"PR #{pr['number']} 审核与文件一致。")
