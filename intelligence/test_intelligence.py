"""Run from the repository root with python -B -m unittest intelligence.test_intelligence -v.
Set PHI3_LIVE=1 to include local model tests. No running FastAPI server is needed.
"""

import asyncio
import io
import json
import os
import unittest
from itertools import permutations
from unittest.mock import patch

from intelligence import api, engine


NEWS = dict(title="Orion opens lab", source="A", url="https://a.example/lab",
            date="2026-04-01", summary="Orion opened a lab in London.")
VIDEO = dict(title="Lab tour", url="https://youtu.be/sample", content_type="youtube")
LONG = (
    "Orion may invest $3.5 million in 2027. No investment is confirmed. "
    "The company has a small office in London with a team of engineers. "
    "It publishes a newsletter and runs a website with information about the company."
)


def reply(content, finish="stop"):
    data = {"choices": [{"message": {"content": content}, "finish_reason": finish}]}
    return io.BytesIO(json.dumps(data).encode())


async def request(rows):
    """Exercise FastAPI validation and response serialization in process."""
    events = []

    async def receive():
        return {"type": "http.request", "body": json.dumps({"articles": rows}).encode()}

    async def send(event):
        events.append(event)

    await api.app({
        "type": "http", "method": "POST", "path": "/process",
        "http_version": "1.1", "scheme": "http", "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "server": ("localhost", 8000),
    }, receive, send)
    body = b"".join(e["body"] for e in events if e["type"] == "http.response.body")
    return events[0]["status"], json.loads(body)


class OfflineTests(unittest.TestCase):
    def setUp(self):
        self.model = self.enterContext(patch.object(engine.urllib.request, "urlopen"))
        self.health = self.enterContext(patch.object(api, "urlopen"))
        self.model.side_effect = AssertionError("Unexpected model request")
        self.health.side_effect = lambda *a, **kw: io.BytesIO(b'{"data":[{"id":"phi3-mini"}]}')
        self.log = self.enterContext(patch.object(api, "log"))

    def post(self, rows, expected=200):
        status, data = asyncio.run(request(rows))
        self.assertEqual(status, expected, data)
        return data

    def test_url_keeps_video_id(self):
        url = "https://YouTube.com/watch?v=123&utm_medium=rss&fbclid=abc#top"
        self.assertEqual(engine.normalize_url(url), "https://youtube.com/watch?v=123")

    def test_html_and_nested_ad(self):
        html = ('<nav>menu</nav><script>script</script><p>AT&amp;T</p>'
                '<div class="ad"><div>Buy now</div></div>advertising rose 5%.')
        self.assertEqual(engine.clean_content(html), "AT&T advertising rose 5%.")

    def test_rss_aliases(self):
        row = dict(title="RSS", link=NEWS["url"], published_at="2026-04",
                   summary="<p></p>", description="<b>News</b>")
        story = self.post([row])["articles"][0]
        self.assertEqual((story["date"], story["ai_summary"]), ("2026-04", "News"))

    def test_duplicates_preserve_every_reference_in_any_order(self):
        b = dict(NEWS, title="ORION opens lab!", source="B", url="https://b.example/",
                 date="2026-04-02", summary="The lab employs ten people.")
        c = dict(NEWS, title="New facility", url=NEWS["url"] + "?utm_source=rss")
        for rows in permutations([NEWS, b, c]):
            story, = engine.deduplicate_articles(rows)
            refs = {(r["source"], r["url"], r["date"]) for r in story["references"]}
            self.assertEqual(refs, {("A", NEWS["url"], NEWS["date"]),
                                    ("B", "https://b.example", b["date"])})
            self.assertEqual(story["summary"].count(NEWS["summary"]), 1)
            self.assertIn(b["summary"], story["summary"])

    def test_version_mismatch_skips_model(self):
        self.assertFalse(engine.same_event({"title": "Nova 2"}, {"title": "Nova 3"}))
        self.model.assert_not_called()

    def test_semantic_yes_and_no(self):
        for answer, size in [("YES", 1), ("NO", 2)]:
            self.model.side_effect = [reply(answer)]
            other = dict(NEWS, title="Orion opens new laboratory", url="https://b.example")
            self.assertEqual(len(engine.deduplicate_articles([NEWS, other])), size)

    def test_video_uses_transcript(self):
        row = dict(VIDEO, transcript="London tour.", description="Ignore this.")
        story = self.post([row])["articles"][0]
        self.assertEqual(story["ai_summary"], "London tour.")
        self.assertTrue(story["references"][0]["transcript_available"])

    def test_unavailable_caption_never_uses_description(self):
        row = dict(VIDEO, transcript_available=False, transcript="Stale", description="Promo")
        story = self.post([row])["articles"][0]
        self.assertEqual(story["summary_status"], "missing_transcript")
        self.assertIsNone(story["ai_summary"])

    def test_mixed_sources_keep_missing_flag(self):
        row = dict(VIDEO, title=NEWS["title"])
        story, = self.post([row, NEWS])["articles"]
        self.assertEqual(story["ai_summary"], NEWS["summary"])
        self.assertEqual([r["transcript_available"] for r in story["references"]], [False, None])

    def test_empty_article(self):
        result = self.post([dict(NEWS, summary="")])
        self.assertEqual(result["summary_counts"], {"missing_text": 1})

    def test_short_negation_preserved(self):
        text = "Orion did not release Nova on Monday."
        self.assertEqual(engine.summarize_text(text), text)

    def test_unpunctuated_transcript(self):
        text = "the team met in london " * 200 + "Orion may invest $5 million in 2028"
        excerpt = engine.summarize_text(text, "Orion investment")
        self.assertIn("may invest $5 million", excerpt)
        self.assertIn(excerpt, text)
        self.assertLessEqual(len(excerpt.split()), 55)

    def test_score_overrides_irrelevant_selection(self):
        self.model.side_effect = [io.BytesIO(b'{"tokens":[1]}'), reply("4")]
        excerpt = engine.summarize_text(LONG, "Investment")
        self.assertIn("may invest $3.5 million in 2027", excerpt)
        self.assertIn("No investment is confirmed.", excerpt)
        self.assertIn(excerpt, LONG)

    def test_invalid_model_selection(self):
        for answer, finish in [("0", "stop"), ("999", "stop"), ("1", "length"), ("text", "stop")]:
            self.model.side_effect = [reply(answer, finish)]
            with self.assertRaises(ValueError):
                engine.ask_phi3(LONG)

    def test_invalid_batches(self):
        self.post([], 422)
        for field, value in [("title", " "), ("url", "ftp://bad.example"), ("summary", 9),
                             ("transcript_available", "false"), ("content_type", "podcast")]:
            with self.subTest(field=field):
                data = self.post([dict(NEWS, **{field: value})], 422)
                self.assertEqual(data["detail"][0]["loc"], ["body", "articles", 0, field])

    def test_mixed_batch(self):
        result = self.post([NEWS, dict(NEWS, title="", url="bad")])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["rejected"], 1)
        self.assertEqual(result["summary_counts"], {"ok": 1})
        self.assertEqual(len(result["errors"]), 2)

    def test_run_ids_and_logging(self):
        first = self.post([NEWS])
        second = self.post([NEWS])
        self.assertNotEqual(first["run_id"], second["run_id"])
        logged = self.log.info.call_args.args[0]
        self.assertEqual(json.loads(logged)["run_id"], second["run_id"])
        self.assertNotIn(NEWS["summary"], logged)
        self.assertNotIn(NEWS["url"], logged)

    def test_offline_recovery(self):
        self.health.side_effect = TimeoutError()
        self.assertEqual(api.health()["status"], "degraded")
        result = self.post([NEWS, dict(VIDEO, transcript=LONG)])
        self.assertEqual(result["summary_counts"], {"ok": 1, "model_unavailable": 1})
        self.assertEqual(result["status"], "partial")
        self.model.assert_not_called()

    def test_timeout_during_summary(self):
        self.model.side_effect = TimeoutError()
        result = self.post([dict(VIDEO, transcript=LONG), NEWS])
        self.assertIn("model_unavailable", result["warnings"])
        self.assertEqual(result["articles"][1]["ai_summary"], NEWS["summary"])

    def test_matching_timeout_keeps_both(self):
        self.model.side_effect = TimeoutError()
        result = self.post([NEWS, dict(NEWS, title="Orion opens school", url="https://b.example")])
        self.assertEqual(result["total_articles"], 2)
        self.assertIn("model_unavailable", result["warnings"])


@unittest.skipUnless(os.getenv("PHI3_LIVE") == "1", "Set PHI3_LIVE=1 for local model tests")
class LiveTests(unittest.TestCase):
    def test_model_available(self):
        self.assertTrue(api.model_ready(), "Start the Phi-3 Mini launcher")

    def test_grounded_investment(self):
        status, data = asyncio.run(request([dict(NEWS, title="Investment", summary=LONG)]))
        self.assertEqual(status, 200)
        excerpt = data["articles"][0]["ai_summary"]
        self.assertIn("may invest $3.5 million in 2027", excerpt)
        self.assertIn(excerpt, LONG)

    def test_long_transcript(self):
        sentences = [f"In trial {i}, the team tested the same sensor in London "
                     "and recorded a reading of 20 degrees." for i in range(185)]
        text = " ".join(sentences)
        self.assertGreater(engine.token_count(text), 4096)
        status, data = asyncio.run(request([dict(VIDEO, transcript=text)]))
        self.assertEqual(status, 200)
        story = data["articles"][0]
        self.assertEqual(story["summary_status"], "ok")
        excerpt = story["ai_summary"]
        self.assertGreater(len(excerpt), 0)
        self.assertLess(len(excerpt), len(text))
        for part in excerpt.rstrip(".").split(". "):
            self.assertIn(part + ".", sentences)


if __name__ == "__main__":
    unittest.main()

