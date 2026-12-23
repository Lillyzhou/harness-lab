import json
import os
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from harness_lab.approval import approved
from harness_lab.cli import local_site
from harness_lab.entries import load_json
from harness_lab.publish import BRANCH, publish
from harness_lab.repository import git, identity, make_commit, remote_tip, save_json
from harness_lab.site import build

ROOT = Path(__file__).resolve().parents[1]


class SiteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.remote = self.root / "origin.git"
        self.repo = self.root / "repository"
        self.repo.mkdir()
        git(self.root, "init", "-q", "-b", "main", "--bare", str(self.remote))
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "remote", "add", "origin", str(self.remote))
        for name in ("map.json", "rules.json", "web/index.html", "templates/experience.md",
                     "templates/note.json", "templates/library.json"):
            (self.repo / name).parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / name, self.repo / name)
        save_json(self.repo / "team.json", {"members": {"alice": "成员甲"}})
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "start", env=identity("admin"))
        git(self.repo, "push", "-q", "origin", "main")
        self.head = git(self.repo, "rev-parse", "HEAD")

    def merge(self, parent, path, data, user):
        commit = make_commit(self.repo, parent, path, data, user)
        git(self.repo, "merge", "--ff-only", commit)
        git(self.repo, "push", "-q", "origin", "main")
        return commit

    def snapshot(self, head, name):
        path = self.root / name
        build(self.repo, head, path, slug="team/lab")
        return path

    def api(self, user, path, head):
        pr = dict(number=1, base={"ref": "main", "repo": {"full_name": "team/lab"}},
                  user={"login": user}, head={"sha": "approved-head"},
                  merge_commit_sha=head, merged_at="2026-08-09T13:00:00Z")
        file = dict(filename=path, status="added", sha=git(self.repo, "rev-parse", f"{head}:{path}"))
        review = dict(user={"login": "team"}, state="APPROVED", commit_id="approved-head",
                      submitted_at="2026-08-09T12:00:00Z")
        return [[pr], [file], [review]]

    def test_approval_must_match_final_version(self):
        pr = dict(user={"login": "alice"}, head={"sha": "a"}, merged_at="2026-03-01")
        good = dict(user={"login": "team"}, state="APPROVED", commit_id="a", submitted_at="2026-02-01")
        trusted = {"team", "alice"}
        self.assertTrue(approved(pr, [good], trusted))
        for reviews in ([], [dict(good, user={"login": "alice"})], [dict(good, user={"login": "bob"})],
                        [good, dict(good, state="DISMISSED")], [good, dict(good, state="CHANGES_REQUESTED")],
                        [dict(good, submitted_at="2026-04-01")], [dict(good, commit_id="stale")]):
            self.assertFalse(approved(pr, reviews, trusted))

    @patch.dict(os.environ, HARNESS_APP_BOT="lab[bot]", HARNESS_REVIEWERS="alice,review[bot]")
    @patch("harness_lab.approval._pages")
    def test_web_publication_requires_human_review_and_same_attribution(self, pages):
        ticket = "EXP-20261223-a0b1c2d3"
        path = f"members/alice/experiences/{ticket}.json"
        head = self.merge(self.head, path, load_json(ROOT / "examples/note.json"), "lab[bot]")
        output = self.snapshot(head, "web")
        prs, files, reviews = self.api("lab[bot]", path, head)
        pr = prs[0]
        pr["user"]["type"] = "Bot"
        pr["base"]["repo"]["private"] = True
        pr["head"].update(ref=f"web/alice/{ticket}", repo=pr["base"]["repo"])
        for reviewer in (dict(login="alice", type="User"), dict(login="review[bot]", type="Bot")):
            pages.side_effect = [prs, files, [dict(reviews[0], user=reviewer)]]
            with self.assertRaisesRegex(ValueError, "有效批准"):
                publish(self.repo, output, "team/lab")
        pages.side_effect = [prs, [dict(files[0], status="modified")], reviews]
        with self.assertRaisesRegex(ValueError, "新增"):
            publish(self.repo, output, "team/lab")
        wrong = dict(pr, head=dict(pr["head"], ref=f"web/bob/{ticket}"))
        pages.side_effect = [[wrong], files, reviews]
        with self.assertRaisesRegex(ValueError, "名单"):
            publish(self.repo, output, "team/lab")
        self.assertIsNone(remote_tip(self.repo, BRANCH))
        pages.side_effect = [prs, files, reviews]
        publish(self.repo, output, "team/lab")
        self.assertIn("成员甲", git(self.remote, "show", f"{BRANCH}:people/alice.md"))

    @patch("harness_lab.approval._pages")
    def test_team_publication_across_two_merges(self, pages):
        note = load_json(ROOT / "examples/note.json")
        note["reflection"] = '</script><img src="x">'
        head = self.merge(self.head, "members/alice/experiences/EXP-1.json", note, "alice")
        book = load_json(ROOT / "examples/knowledge.json")
        path = "knowledge/bob/KN-1.json"
        pending = make_commit(self.repo, head, path, book, "bob")
        git(self.repo, "push", "-q", "origin", f"{pending}:refs/heads/draft")
        save_json(self.repo / "members/alice/experiences/local.json", dict(note, title="本地草稿"))
        first = self.snapshot(head, "one")
        pages.side_effect = self.api("alice", "members/alice/experiences/EXP-1.json", head)
        publish(self.repo, first, "team/lab")
        old = remote_tip(self.repo, BRANCH)
        html = git(self.remote, "show", f"{old}:index.html")
        self.assertNotIn(book["title"], html)
        self.assertNotIn("本地草稿", html)
        self.assertNotIn(note["reflection"], html)
        self.assertNotIn("map.json", git(self.remote, "ls-tree", "--name-only", old))
        self.assertEqual(old, git(self.remote, "rev-list", old))
        publish(self.repo, first, "team/lab")
        self.assertEqual(old, remote_tip(self.repo, BRANCH))

        new = self.merge(head, path, book, "bob")
        with self.assertRaisesRegex(ValueError, "不一致"):
            publish(self.repo, first, "team/lab")
        second = self.snapshot(new, "two")
        pages.side_effect = [[]]
        with self.assertRaisesRegex(ValueError, "投稿 PR"):
            publish(self.repo, second, "team/lab")
        pages.side_effect = self.api("bob", path, new)[:2] + [[]]
        with self.assertRaisesRegex(ValueError, "有效批准"):
            publish(self.repo, second, "team/lab")
        wrong = self.api("bob", path, new)
        wrong[1][0]["sha"] = "other"
        pages.side_effect = wrong
        with self.assertRaisesRegex(ValueError, "不可改写"):
            publish(self.repo, second, "team/lab")
        self.assertEqual(remote_tip(self.repo, BRANCH), old)
        local_site(self.root, dict(repo="team/lab", login="bob", name="成员乙"), new, demo=False)
        local = (self.root / "site/index.html").read_text(encoding="utf-8")
        self.assertNotIn(book["title"], local)
        self.assertIn("成员乙", local)
        pages.side_effect = self.api("bob", path, new)
        publish(self.repo, second, "team/lab")
        html = git(self.remote, "show", f"{BRANCH}:index.html")
        data = json.loads(re.search(r'<script id="team-data" type="application/json">(.*?)</script>', html)[1])
        self.assertEqual(data["members"], [{"login": "alice", "name": "成员甲"}, {"login": "bob", "name": "bob"}])
        self.assertEqual(data["notes"][0]["entry"], note)
        self.assertEqual(data["knowledge"], [dict(login="bob", path=path, entry=book)])
        self.assertEqual(git(self.remote, "rev-parse", BRANCH + "^"), old)
        self.assertEqual(git(self.remote, "rev-parse", "main"), new)
        self.assertEqual(git(self.repo, "diff", "--cached"), "")
        self.assertIn(note["title"], git(self.remote, "show", f"{BRANCH}:people/alice.md"))
        self.assertIn(book["title"], git(self.remote, "show", f"{BRANCH}:knowledge.md"))

    def test_refuse_unknown_branch_and_dirty_output(self):
        git(self.repo, "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}")
        output = self.snapshot(self.head, "site")
        with self.assertRaisesRegex(ValueError, "浏览分支"):
            publish(self.repo, output, "team/lab")
        self.assertEqual(remote_tip(self.repo, BRANCH), self.head)
        with self.assertRaisesRegex(ValueError, "空目录"):
            self.snapshot(self.head, "site")

    def test_unmapped_record_stops_publication(self):
        note = dict(load_json(ROOT / "examples/note.json"), topic="未登记的技术点")
        head = self.merge(self.head, "members/alice/experiences/EXP-1.json", note, "alice")
        with self.assertRaisesRegex(ValueError, "技术点"):
            self.snapshot(head, "broken")
        self.assertIsNone(remote_tip(self.repo, BRANCH))
