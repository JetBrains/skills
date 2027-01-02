import unittest
from unittest.mock import patch

import fetch_comments


def page(nodes, cursor=None):
    return {"nodes": nodes, "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor}}


def comments(thread, start, stop):
    return [{"id": f"{thread}-{i}"} for i in range(start, stop)]


def pull_request(threads):
    pr = {
        "number": 1, "title": "Test", "url": "url", "state": "OPEN",
        "comments": page([]), "reviews": page([]), "reviewThreads": page(threads),
    }
    return {"data": {"repository": {"pullRequest": pr}}}


class ThreadPaginationTest(unittest.TestCase):
    @patch("fetch_comments._run_json")
    def test_independent_comment_cursors(self, run):
        threads = [
            {"id": "a", "comments": page(comments("a", 0, 100))},
            {"id": "b", "comments": page(comments("b", 0, 100), "b100")},
            {"id": "c", "comments": page(comments("c", 0, 100), "c100")},
        ]
        pages = {
            ("b", "b100"): page(comments("b", 100, 101)),
            ("c", "c100"): page(comments("c", 100, 200), "c200"),
            ("c", "c200"): page(comments("c", 200, 201)),
        }

        def respond(cmd, stdin):
            if stdin == fetch_comments.QUERY:
                return pull_request(threads)
            args = dict(arg.split("=", 1) for arg in cmd if "=" in arg)
            next_page = pages.pop((args["threadId"], args["cursor"]))
            return {"data": {"node": {"comments": next_page}}}

        run.side_effect = respond
        result = fetch_comments.fetch_all("owner", "repo", 1)
        self.assertEqual(result["review_threads"], [
            {"id": key, "comments": {"nodes": comments(key, 0, count)}}
            for key, count in (("a", 100), ("b", 101), ("c", 201))
        ])
        self.assertFalse(pages)

    @patch("fetch_comments._run_json")
    def test_finished_threads_are_not_replayed_when_reviews_continue(self, run):
        thread = {"id": "a", "comments": page(comments("a", 0, 1))}
        first, second = pull_request([thread]), pull_request([thread])
        first["data"]["repository"]["pullRequest"]["reviews"] = page([{"id": 1}], "more")
        second["data"]["repository"]["pullRequest"]["reviews"] = page([{"id": 2}])
        run.side_effect = [first, second]
        result = fetch_comments.fetch_all("owner", "repo", 1)
        self.assertEqual(result["reviews"], [{"id": 1}, {"id": 2}])
        self.assertEqual(len(result["review_threads"]), 1)

    @patch("fetch_comments._run_json")
    def test_repeated_cursor_reports_incomplete_results(self, run):
        thread = {"id": "stuck", "comments": page(comments("stuck", 0, 100), "same")}
        run.side_effect = [pull_request([thread]), {"data": {"node": {"comments": page([], "same")}}}]
        with self.assertRaisesRegex(RuntimeError, "stuck"):
            fetch_comments.fetch_all("owner", "repo", 1)

    @patch("fetch_comments._run_json")
    def test_missing_thread_reports_incomplete_results(self, run):
        thread = {"id": "lost", "comments": page(comments("lost", 0, 100), "next")}
        run.side_effect = [pull_request([thread]), {"data": {"node": None}}]
        with self.assertRaisesRegex(RuntimeError, "lost"):
            fetch_comments.fetch_all("owner", "repo", 1)
