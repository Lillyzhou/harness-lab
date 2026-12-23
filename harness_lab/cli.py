"""命令行投稿。公共副本用于读取，草稿与提交状态只留在本机。"""
import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .entries import (REPORT_FIELDS, create, create_from_report, load_json, load_markdown,
                      load_rounds, report_fields, show_report, validate)
from .map_sync import sync_map
from .repository import (create_pr, git, github_user, identity, make_commit,
                         pr_info, remote_tip, run, save_json, sync)

DEFAULT_REPO = "Lillyzhou/harness-lab"
ROOT = Path(__file__).resolve().parents[1]


def demo_origin(home):
    """从随源码提供的示例创建离线 Git 远端，绝不使用真实项目的 origin。"""
    src = ROOT if (ROOT / "map.json").is_file() else Path.cwd()
    if not (src / "examples/note.json").is_file():
        raise ValueError("请在 harness-lab 源码目录运行演练。")
    bare = home / "demo.git"
    if not bare.exists():
        with TemporaryDirectory(dir=home) as tmp:
            seed = Path(tmp)
            git(seed, "init", "-q", "-b", "main")
            for name in ("map.json", "rules.json", "templates/note.json", "templates/library.json"):
                save_json(seed / name, load_json(src / name))
            save_json(seed / "members/alice/experiences/EXP-demo.json", load_json(src / "examples/note.json"))
            git(seed, "add", "map.json", "rules.json", "templates", "members")
            git(seed, "commit", "-qm", "本地演练基线", env=identity("demo"))
            git(home, "clone", "--quiet", "--bare", "--no-hardlinks", str(seed), str(bare))
    return str(bare)


def initialize(home, args):
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    if (home / "config.json").exists() or (home / "repository").exists():
        raise ValueError(f"已有工作目录 {home}，请用 sync 同步，切换配置请另设 HARNESS_LAB_HOME。")
    if args.demo:
        url, login, slug = demo_origin(home), "demo", "本地演练"
    else:
        slug = args.repo
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", slug):
            raise ValueError("仓库请用 账号/仓库名 格式。")
        login = github_user(home)
        url = f"https://github.com/{slug}.git"
    name = args.name or input(f"成员姓名 [{login}] > ").strip() or login
    with TemporaryDirectory(dir=home) as tmp:
        repo = Path(tmp) / "copy"
        git(home, "clone", "--quiet", "--no-hardlinks", "--", url, str(repo))
        for file in ("map.json", "rules.json", "templates/note.json", "templates/library.json"):
            if not (repo / file).is_file() or (repo / file).is_symlink():
                raise ValueError(f"该仓库缺少 {file}，请确认已初始化公共仓库。")
        branch = git(repo, "branch", "--show-current")
        repo.rename(home / "repository")
    save_json(home / "config.json", dict(login=login, name=name, repo=slug, url=url, branch=branch))
    print(f"已初始化 {slug} · {branch} · {name} (@{login})\n工作目录 {home}")


def read_report(repo, home, source, demo):
    if source.lower().endswith(".json") or "/" in source:
        if "://" in source:
            raise ValueError("尚未连接评测平台，请先导出报告，输入本地 JSON 文件路径。")
        return report_fields(repo, load_json(Path(source).expanduser()))
    if not re.fullmatch(r"[\w-][\w.-]*", source):
        raise ValueError("请输入本地报告 ID 或报告 JSON 文件路径。")
    path = home / "reports" / f"{source}.json"
    if demo and source == "DEMO-B2" and not path.exists():
        src = ROOT if (ROOT / "map.json").is_file() else Path.cwd()
        path = src / "examples/reports/DEMO-B2.json"
    if not path.is_file():
        raise ValueError(f"本机找不到报告 {source}。可直接输入导出的 JSON 文件路径，或将文件放到 {path}。")
    return report_fields(repo, load_json(path), source)


def new(home, config, args):
    repo = home / "repository"
    base = sync(repo, config, allow_cache=True)
    kind = "note" if args.kind == "experience" else "library"
    source = args.report
    if args.manual and (kind != "note" or source is not None or args.rounds or args.source):
        raise ValueError("--manual 仅用于手填实践经验，不能与报告、轮次文件或完整记录同时使用。")
    if source is not None and (kind != "note" or args.source or args.rounds):
        raise ValueError("--report 只用于实践经验，请勿与 --rounds 或 --from-json 同用。")
    if args.from_md and (kind != "note" or args.source):
        raise ValueError("--from-md 只用于实践经验，不能与完整记录 --from-json 同用。")
    written = load_markdown(args.from_md.expanduser()) if args.from_md else None
    if args.demo and kind == "note" and not (args.manual or args.source or args.rounds or source):
        print("本机可使用示例报告，输入 - 可手动录入。")
        source = input("评测报告 ID 或 JSON 文件路径 [回车使用演练报告 DEMO-B2] > ").strip() or "DEMO-B2"
    if source and source != "-":
        fields = read_report(repo, home, source, args.demo)
        entry, revision = create_from_report(repo, fields, written=written), None
    else:
        tutorial = (args.demo and args.rounds is not None
                    and args.rounds.resolve() == (ROOT / "examples/rounds.tsv").resolve())
        entry, revision = create(repo, config["login"], kind,
                                 tutorial=tutorial, written=written,
                                 data=load_json(args.source) if args.source else None,
                                 rounds=load_rounds(args.rounds) if args.rounds else None)
    login = config["login"]
    prefix = "EXP" if kind == "note" else "KN"
    key = f"{prefix}-{date.today():%Y%m%d}-{uuid4().hex[:8]}"
    folder = f"members/{login}/experiences" if kind == "note" else f"knowledge/{login}"
    target = revision or f"{folder}/{key}.json"
    path = home / "drafts" / f"{key}.json"
    if written is not None:
        validate(repo, entry, login, target)
    save_json(path, entry)
    state = dict(base=base, target=target)
    if entry.get("report_id"):
        state["report"] = {k: entry.get(k) for k in REPORT_FIELDS}
    save_json(home / "state" / f"{key}.json", state)
    print(f"已保存本地草稿 {key} · {entry.get('title', '')}\n{path}")
    if written is None:  # 交互输入先保存，用户可以继续修正未通过校验的内容。
        validate(repo, entry, login, target)
    command = "./harness-lab" if Path("./harness-lab").is_file() else "harness-lab"
    print(f"下一步预览草稿　{command} {'--demo ' if args.demo else ''}submit {key} --dry-run")


def drafts(home):
    return sorted((home / "state").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)


def select(home, key):
    paths = drafts(home)
    if key:
        paths = [p for p in paths if p.stem == key or str(load_json(p).get("pr", "")) == key.lstrip("#")]
    else:
        paths = [p for p in paths if not load_json(p).get("closed")]
    if not paths:
        raise ValueError("未找到可操作的草稿。用 status 查看记录，或先创建草稿。")
    if len(paths) > 1:
        for i, path in enumerate(paths, 1):
            print(f"{i}. {path.stem}  {load_json(path)['target']}")
        index = input("选择草稿编号 > ").strip()
        if not index.isdecimal() or not 1 <= int(index) <= len(paths):
            raise ValueError("请选择有效编号。")
        paths = [paths[int(index) - 1]]
    state = load_json(paths[0])
    if state.get("closed"):
        raise ValueError("提交已合并或关闭，请新建修订。")
    return paths[0], state, home / "drafts" / paths[0].name


def branch_for(config, state_path):
    return f"codex/{config['login']}/{state_path.stem}"


def describe_pr(info, state):
    state["pr"] = info["number"]
    state["closed"] = info["state"] != "OPEN"
    if state["closed"]:
        return "已合并" if info["state"] == "MERGED" else "已关闭"
    if info.get("reviewDecision") == "CHANGES_REQUESTED":
        return "需修改"
    checks = info.get("statusCheckRollup") or []
    if any(c.get("conclusion") in ("FAILURE", "TIMED_OUT", "CANCELLED")
           or c.get("state") in ("FAILURE", "ERROR") for c in checks):
        return "检查未通过"
    if info.get("isDraft"):
        return "草稿 PR"
    if any(c.get("status") in ("QUEUED", "IN_PROGRESS") for c in checks):
        return "校验中"
    return "已批准，待合并" if info.get("reviewDecision") == "APPROVED" else "待审核"


def status(home, config, demo):
    paths = drafts(home)
    if not paths:
        print("还没有投稿记录。")
    for path in paths:
        state = load_json(path)
        label = state.get("status", "本地草稿")
        url = ""
        if state.get("pushed") and not demo and not state.get("closed"):
            try:
                info = pr_info(home / "repository", config, branch_for(config, path))
                if info:
                    url = info["url"]
                    label = state["status"] = describe_pr(info, state)
                    save_json(path, state)
            except RuntimeError:
                label += "（未能更新，显示缓存）"
        number = f"PR #{state['pr']}" if state.get("pr") else ""
        print(path.stem, number, label, url or state["target"])


def ensure_current(repo, state, head):
    if git(repo, "diff", "--name-only", state["base"], head, "--", state["target"]):
        raise ValueError("原记录在创建草稿后已有更新。草稿已保留，请对照最新内容重新修订。")


def reconcile(repo, path, state, branch):
    # 网络中断时推送有可能已到达远端。先确认再重试，绝不强推。
    tip = remote_tip(repo, branch)
    if tip and tip == state.get("pending"):
        state.update(pushed=state.pop("pending"), status="已推送，待创建 PR")
        save_json(path, state)
    if tip != state.get("pushed"):
        raise ValueError(f"远程投稿分支 {branch} 有其他变化，请先核对，未覆盖。")


def validate_draft(repo, entry, login, state):
    validate(repo, entry, login, state["target"])
    if any(entry.get(k) != v for k, v in state.get("report", {}).items()):
        raise ValueError("草稿的评测信息与导入时不一致。请还原报告字段，或重新导入正确的报告。")


def submit(home, config, args):
    repo, login = home / "repository", config["login"]
    head = sync(repo, config)
    path, state, draft = select(home, args.id)
    target = state["target"]
    entry = load_json(draft)
    validate_draft(repo, entry, login, state)
    ensure_current(repo, state, head)
    branch = branch_for(config, path)
    if not args.demo and github_user(home) != login:
        raise ValueError(f"当前 GitHub 账号与 @{login} 不一致，请先切换账号。")
    reconcile(repo, path, state, branch)
    info = None
    if not args.demo and state.get("pushed"):
        info = pr_info(repo, config, branch)
        if info and info["state"] != "OPEN":
            state["status"] = describe_pr(info, state)
            save_json(path, state)
            raise ValueError("原 PR 已关闭或合并，请通过 new 创建新的修订。")
    print(f"目标 {config['repo']} · {branch}\n只提交 {target}")
    print(json.dumps(entry, ensure_ascii=False, indent=2))
    print("格式校验通过。")
    if entry["kind"] == "library":
        print("知识资料需要人工审核。")
    elif entry.get("report_id"):
        print("使用本地报告，尚未在线核实评测结果。")
    else:
        print("手工记录，请核对各轮数据集、评测条件及指标，评测结果需人工审核。")
    if args.dry_run:
        print("仅预览，未创建提交或推送。")
        return
    action = "更新原 PR" if info else ("创建评审 PR" if args.ready else "创建草稿 PR")
    if args.demo:
        action = "提交到本机演练仓库"
    if input(f"确认{action}？[y/N] > ").strip().lower() not in ("y", "yes"):
        print("已取消，本地草稿保留。")
        return
    # 等待用户确认时上游也可能更新。
    latest = sync(repo, config)
    if latest != head:
        ensure_current(repo, state, latest)
        validate_draft(repo, entry, login, state)
    parent = state.get("pushed", latest)
    commit = make_commit(repo, parent, target, entry, login)
    if commit == parent and not state.get("pushed"):
        raise ValueError("本次内容与原记录一致，无需提交。")
    if commit != parent:
        state["pending"] = commit
        save_json(path, state)
        git(repo, "push", "--quiet", "origin", f"{commit}:refs/heads/{branch}")
    reconcile(repo, path, state, branch)
    if state.get("pushed") != commit:
        raise ValueError("尚未确认远端接收提交，请稍后重试。")
    if args.demo:
        state["status"] = "本地待审核"
        print("仅推送到本机 Git 远端，未连接 GitHub。可运行 harness-lab --demo review", path.stem)
    else:
        url = info["url"] if info else create_pr(repo, config, branch, entry, target, args.ready)
        state.update(pr=int(url.rstrip("/").split("/")[-1]), status="已提交")
        print(f"PR #{state['pr']}  {url}")
        if (info and info.get("isDraft")) or (not info and not args.ready):
            print("当前是草稿 PR。准备好后请在 GitHub 点击 Ready for review，交给负责人审核。")
    save_json(path, state)


def review_demo(home, config, key):
    """仅演练模式可模拟审核，真实仓库始终走 GitHub。"""
    path, state, _ = select(home, key)
    repo = home / "repository"
    if not state.get("pushed") or config["url"] != str(home / "demo.git"):
        raise ValueError("请选择已提交的本地演练记录。")
    head = sync(repo, config)
    ensure_current(repo, state, head)
    commit = state["pushed"]
    run(repo, sys.executable, "-B", str(Path(__file__).with_name("check_submission.py")),
        "--author", config["login"], "--head", commit)
    raw = git(repo, "show", f"{commit}:{state['target']}")
    entry = json.loads(raw)
    if entry.get("report_id"):
        show_report(entry)
        print(f"\n实践结论　{entry['title']}\n经验与反思　{entry['reflection']}")
        print(f"技术方案　{entry.get('idea') or '未填写'}\n适用边界　{entry.get('limit') or '未填写'}")
    else:
        print(raw)
    if input("以演练审核人身份批准并合并到本地 main？[y/N] > ").strip().lower() != "y":
        print("保留待审核状态。")
        return
    if git(repo, "merge-base", head, commit) != head:
        # 演练期间其他条目先合并时，保留其内容。
        tree = git(repo, "merge-tree", "--write-tree", head, commit)
        commit = git(repo, "commit-tree", tree, "-p", head, "-p", commit,
                     "-m", "演练合并", env=identity("demo"))
    git(repo, "push", "--quiet", "origin", f"{commit}:refs/heads/main")
    merged = sync(repo, config)
    state.update(status="本地已合并", closed=True)
    save_json(path, state)
    print("已合并到本地数据目录", repo / state["target"])
    try:
        sync_map(home, config, merged)
        if (home / "site/index.html").exists():
            local_site(home, config, merged, demo=True)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        print(f"Git 已合并，但技术地图未更新。请修复后运行 --demo sync，无需重新投稿。{exc}", file=sys.stderr)


def edit(home, config, args):
    _, state, draft = select(home, args.id)
    if args.from_md:
        entry = load_json(draft)
        if entry.get("kind") != "note":
            raise ValueError("只有实践经验草稿可以导入 Markdown。")
        written = load_markdown(args.from_md.expanduser())
        updated = dict(entry, **written)
        validate_draft(home / "repository", updated, config["login"], state)
        if any(entry.get(k) and entry[k] != v for k, v in written.items()):
            print(f"待更新草稿 {draft.stem} · {updated['title']}")
            if input("用 Markdown 中的内容替换对应的手写文字？[y/N] > ").strip().lower() not in ("y", "yes"):
                print("已取消，保留原草稿。")
                return
        save_json(draft, updated)
        print(f"已更新本地草稿 {draft.stem}，评测信息保持不变。请用 submit --dry-run 预览。")
        return
    editor = os.getenv("VISUAL") or os.getenv("EDITOR") or "vi"
    print("编辑草稿", draft)
    if subprocess.call([*shlex.split(editor), str(draft)]):
        raise ValueError("编辑器退出异常，请检查草稿。")
    validate_draft(home / "repository", load_json(draft), config["login"], state)
    print("已通过本地格式校验，运行 submit 重新提交。")


def local_site(home, config, commit, demo):
    from .site import build
    if not demo:
        from .publish import published_base
        _, released = published_base(home / "repository")
        if not released:
            raise ValueError("团队尚未首次发布，请在 GitHub Actions 查看「更新团队浏览页」进度。")
        if released != commit:
            print(f"最新合并尚未发布，仍使用已发布版本 {released[:8]}。")
        commit = released
    path = home / "site"
    build(home / "repository", commit, path, slug="" if demo else config["repo"],
          viewer=config["login"], viewer_name=config["name"], interactive_only=True)
    print(f"已更新本机交互网页，打开 {(path / 'index.html').as_uri()}")
    print("网页包含团队数据，请勿公开转发。再次运行 site 可同步最新版。")


def parser():
    cli = argparse.ArgumentParser(prog="harness-lab", description=__doc__)
    cli.add_argument("--demo", action="store_true", help="仅在本机演练，与真实仓库隔离")
    commands = cli.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="初始化独立的公共仓库副本")
    init.add_argument("--repo", default=DEFAULT_REPO, help="GitHub 账号/仓库名")
    init.add_argument("--name", help="仅在本机显示的姓名")
    update = commands.add_parser("sync", help="检查更新并快进同步")
    update.add_argument("--map", type=Path, help="关联本机技术地图 HTML，后续演练合并时自动更新")
    commands.add_parser("site", help="同步并生成本机可打开的交互网页，仅包含已合并记录")
    draft = commands.add_parser("new", help="同步最新模板并保存一条草稿")
    draft.add_argument("kind", choices=["experience", "knowledge"])
    draft.add_argument("--manual", action="store_true", help="手填实测数据，正式投稿默认使用，无需报告编号")
    draft.add_argument("--report", help="导入本地评测报告 ID 或 JSON 文件，只需补写实践经验")
    draft.add_argument("--from-md", type=Path, metavar="文件.md", help="导入填写好的 Markdown 实践经验模板")
    draft.add_argument("--from-json", dest="source", type=Path, help="使用网页兼容的 JSON 记录")
    draft.add_argument("--rounds", type=Path, help="导入三至五列 TSV，或 JSON 评测记录")
    commands.add_parser("status", help="查看本地草稿和 PR 进度")
    edit_cmd = commands.add_parser("edit", help="用本机编辑器修改草稿")
    edit_cmd.add_argument("id", help="草稿编号或 PR 号")
    edit_cmd.add_argument("--from-md", type=Path, metavar="文件.md", help="用 Markdown 更新经验草稿的手写内容")
    send = commands.add_parser("submit", help="再次同步，检查内容，确认后提交")
    send.add_argument("id", nargs="?", help="草稿编号或 PR 号")
    send.add_argument("--dry-run", action="store_true", help="只检查并预览")
    send.add_argument("--ready", action="store_true", help="新建可评审的 PR，默认新建草稿 PR")
    review = commands.add_parser("review", help="模拟人工审核合并（仅 --demo）")
    review.add_argument("id", nargs="?")
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    home = Path(os.getenv("HARNESS_LAB_HOME", "~/.harness-lab")).expanduser().resolve()
    if args.demo:
        home /= "demo"
        print("【本地演练】不向 GitHub 发送数据")
    try:
        if args.command == "init":
            initialize(home, args)
            return 0
        if not (home / "config.json").is_file():
            raise ValueError("请先运行 harness-lab " + ("--demo " if args.demo else "") + "init")
        config = load_json(home / "config.json")
        if args.demo != (config["url"] == str(home / "demo.git")):
            raise ValueError("工作目录与当前模式不符。")
        print(f"{config['name']} (@{config['login']}) · {config['repo']}")
        if args.command in ("sync", "site"):
            if args.command == "sync" and args.map and not args.demo:
                raise ValueError("仅 --demo 可关联本机演练地图。")
            head = sync(home / "repository", config)
            if args.command == "sync" and args.demo:
                sync_map(home, config, head, args.map)
            if args.command == "site" or (home / "site/index.html").exists():
                local_site(home, config, head, args.demo)
        elif args.command == "new":
            new(home, config, args)
        elif args.command == "status":
            status(home, config, args.demo)
        elif args.command == "edit":
            edit(home, config, args)
        elif args.command == "submit":
            submit(home, config, args)
        elif args.demo:
            review_demo(home, config, args.id)
        else:
            raise ValueError("仅本地演练支持 review，正式审核请在 GitHub 进行。")
    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
        print(f"未完成：{exc}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\n已退出。", file=sys.stderr)
        return 130
    return 0
