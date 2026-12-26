import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app


class TestBrief(unittest.TestCase):
    def test_stale_ranking_pr_first(self):
        now = datetime(2026, 12, 26, tzinfo=timezone.utc)
        stale_issue = {"updated_at": "2026-11-01T00:00:00Z"}
        stale_pr = {"updated_at": "2026-11-20T00:00:00Z", "pull_request": {}}
        fresh_pr = {"updated_at": "2026-12-25T00:00:00Z", "pull_request": {}}
        ranked = sorted([fresh_pr, stale_issue, stale_pr],
                        key=lambda i: app.attention_score(i, now), reverse=True)
        self.assertIs(ranked[0], stale_pr)
        self.assertIs(ranked[1], stale_issue)
        self.assertIs(ranked[2], fresh_pr)

    def test_age_days(self):
        now = datetime(2026, 12, 26, tzinfo=timezone.utc)
        self.assertEqual(app.age_days("2026-12-12T00:00:00Z", now), 14)
        self.assertIsNone(app.age_days(None, now))
        self.assertIsNone(app.age_days("garbage", now))

    def test_build_brief_with_fixture(self):
        fixture = {
            "/user": {"login": "octo", "html_url": "https://github.com/octo",
                      "avatar_url": "", "public_repos": 1, "followers": 2},
            "/user/repos?sort=updated&per_page=30&type=owner": [
                {"full_name": "octo/demo", "html_url": "https://github.com/octo/demo",
                 "description": "<script>x</script>", "stargazers_count": 3,
                 "forks_count": 1, "open_issues_count": 1,
                 "pushed_at": "2026-12-20T00:00:00Z", "fork": False, "archived": False},
            ],
            "/repos/octo/demo/issues?state=open&per_page=30": [
                {"number": 7, "title": "Old <b>bug</b>",
                 "html_url": "https://github.com/octo/demo/issues/7",
                 "updated_at": "2026-11-01T00:00:00Z", "comments": 4},
            ],
        }
        original = app.gh
        app.gh = lambda path: fixture[path]
        try:
            brief = app.build_brief(datetime(2026, 12, 26, tzinfo=timezone.utc))
        finally:
            app.gh = original
        self.assertEqual(brief["totals"]["stars"], 3)
        self.assertEqual(brief["totals"]["stale_items"], 1)
        page = app.render(brief, cached=False)
        self.assertIn("STALE", page)
        self.assertNotIn("<script>x</script>", page)
        self.assertNotIn("Old <b>bug</b>", page)


if __name__ == "__main__":
    unittest.main()
