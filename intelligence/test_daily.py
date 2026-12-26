"""Offline checks for daily collection, weekly rollovers, attribution and verified delivery."""
from datetime import date, datetime
import hashlib
from itertools import permutations
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from docx import Document
from . import collect, daily, drive, engine, report

NOW = datetime(2026, 12, 26, 21, tzinfo=ZoneInfo("Asia/Kolkata"))
START = "2026-12-21"


def entry(title, stamp):
    return dict(title=title, link="https://a.example/" + title,
                summary="News", published_parsed=datetime.fromisoformat(stamp).utctimetuple())


class DailyTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory())
        self.root = Path(self.temp)

    def test_midnight_ist_and_future(self):
        entries = [entry("old","2026-12-25T18:29:59Z"), entry("today","2026-12-25T18:30:00Z"),
                   entry("future","2026-12-26T15:30:01Z")]
        with patch.object(collect,"read_feed",return_value=entries):
            rows, _, _ = collect.collect_source(("news","Test","https://a.example"), NOW, {})
        self.assertEqual([r["title"] for r in rows], ["today"])
        self.assertEqual(rows[0]["date"], "2026-12-26")

    def test_no_three_item_limit(self):
        entries = [entry(str(i),"2026-12-26T10:00:00Z") for i in range(14)]
        with patch.object(collect,"read_feed",return_value=entries):
            rows, _, _ = collect.collect_source(("news","Test","https://a.example"), NOW, {})
        self.assertEqual(len(rows),14)

    def test_india_routing(self):
        self.assertTrue(collect.india_story(dict(title="Bengaluru chip lab")))
        self.assertTrue(collect.india_story(dict(title="An update",summary="India AI conference")))
        self.assertFalse(collect.india_story(dict(title="Indiana research summit")))

    def test_week_rollover(self):
        for day, expected in [("2026-12-27","Week 1/Sunday"),("2026-12-28","Week 2/Monday"),
                              ("2027-01-04","Week 3/Monday")]:
            path = report.report_path(self.root,"Local News",date.fromisoformat(day),START)
            self.assertTrue(path.parent.as_posix().endswith(expected))
            self.assertEqual({p.name for p in path.parent.parent.iterdir()},set(drive.DAYS))

    def test_recurring_headlines(self):
        rows=[dict(title="AI Weekly",url=f"https://example.org/{i}",date=f"2026-01-0{i}") for i in [1,8]]
        with patch.object(engine.urllib.request,"urlopen",side_effect=AssertionError):
            self.assertEqual(len(engine.deduplicate_articles(rows)),2)

    def test_real_headline_order_regression(self):
        rows=[dict(title=t, url=f"https://example.org/{i}",date="2024-07-18")
              for i,t in enumerate(["GPT‑4o mini: advancing cost-efficient intelligence",
              "OpenAI unveils GPT-4o mini, a smaller and cheaper AI model",
              "Hello GPT‑4o", "Apple Intelligence is available today on iPhone, iPad, and Mac"])]
        from .test_intelligence import reply
        def response(req, **kwargs):
            prompt=json.loads(req.data)["messages"][0]["content"]
            return reply("YES" if "A: GPT" in prompt and "B: OpenAI" in prompt else "NO")
        with patch.object(engine.urllib.request,"urlopen",side_effect=response):
            for order in permutations(rows):
                stories=engine.deduplicate_articles(order)
                self.assertEqual(sorted(len(r["references"]) for r in stories),[1,1,2])

    def test_caption_failure(self):
        data=entry("sample","2026-12-26T00:00:00Z")
        data["yt_videoid"]="abcdefghijk"
        with patch.object(collect,"read_feed",return_value=[data]), patch.object(
                collect,"captions",side_effect=TimeoutError):
            rows,_,_=collect.collect_source(("video","A","UC"+"a"*22),NOW,{"caption_languages":["en"]})
        self.assertFalse(rows[0]["transcript_available"])

    def test_blank_day_and_offline(self):
        (self.root / "sources.json").write_text(json.dumps(dict(timezone="Asia/Kolkata",first_monday=START)))
        groups={"Global News":[],"Local News":[]}
        with patch.object(daily,"collect",return_value=(groups,[],{"a":0},False)):
            record=daily.run(NOW,self.root)
            self.assertEqual(len(record["reports"]),2)
        with patch.object(daily,"collect",return_value=(groups,[],{"a":0},True)):
            with self.assertRaises(RuntimeError):
                daily.run(NOW,self.root)

    def test_word_source_links(self):
        path=report.report_path(self.root,"Global News",NOW.date(),START)
        row=dict(title="Story",ai_summary="A new model.",references=[
            dict(url="https://example.org/a",date="2026-12-26",source="A"),
            dict(url="https://example.org/b",date="2026-12-26",source="B")])
        report.make_report(path,"Global News",NOW,[row],[],2)
        links={h.url for p in Document(path).paragraphs for h in p.hyperlinks}
        self.assertEqual(links,{r["url"] for r in row["references"]})

    def test_drive_verification_and_duplicates(self):
        path=report.report_path(self.root,"Local News",NOW.date(),START)
        path.write_bytes(b"abc")
        paths=[dict(Path=f"Local News/Week 1/{day}",IsDir=True) for day in drive.DAYS]
        meta=dict(Path=path.relative_to(self.root).as_posix(),Size=3,IsDir=False,ID="one",
                  Hashes={"sha256":hashlib.sha256(b"abc").hexdigest()})
        for files in ([meta],[],[meta,meta],[dict(meta,Size=4)],[dict(meta,Hashes={})]):
            with patch.object(drive,"rclone",side_effect=[b"",json.dumps(paths+files)]):
                if files==[meta]:
                    self.assertEqual(drive.deliver([path]),{path.name:"one"})
                else:
                    with self.assertRaises(RuntimeError):
                        drive.deliver([path])

    def test_summary_targets(self):
        from .brief import choose, lines
        points = [f"Researchers published their results in city {i}." for i in range(35)]
        for target in (20, 25, 30):
            selected = choose(points, target)
            self.assertEqual(sum(map(lines, selected)), target)
            self.assertEqual(len(set(selected)), len(selected))
            self.assertEqual(choose(points[:2], target), points[:2])

    def test_changed_facts_rejected(self):
        from .brief import supported
        original = "Researchers may receive 40 million dollars from the fund."
        self.assertTrue(supported(original, original))
        for before, after in [("40", "50"), ("million", "billion"), ("may", "will")]:
            self.assertFalse(supported(original.replace(before, after), original))

    def test_original_sources(self):
        from urllib.parse import urlsplit
        config = json.loads((daily.ROOT / "sources.json").read_text(encoding="utf-8-sig"))
        hosts = {urlsplit(url).hostname for url in config["feeds"].values()}
        self.assertTrue({"www.therundown.ai","newsletter.stayingahead.com","dailyaibrief.com"} <= hosts)

    def test_roundup_attribution(self):
        from lxml import html
        from .publishers import from_page
        from .brief import supported
        sentence = "This company launched a new AI processor in June."
        article = html.fromstring(f"<article><h4>Example Labs</h4><p>{sentence}</p></article>")
        evidence = from_page(article)
        self.assertEqual(evidence, "Example Labs — " + sentence)
        self.assertFalse(supported(sentence, evidence))

    def test_drive_quota_retries_listing(self):
        from subprocess import CompletedProcess
        limited = CompletedProcess([], 1, b"", b"Error 403 rateLimitExceeded")
        done = CompletedProcess([], 0, b"[]", b"")
        with patch.object(drive.subprocess, "run", side_effect=[limited, done]), \
             patch.object(drive.time, "sleep") as sleep:
            self.assertEqual(drive.rclone("lsjson", drive.REMOTE), b"[]")
            sleep.assert_called_once_with(35)
        denied = CompletedProcess([], 1, b"", b"invalid_grant")
        with patch.object(drive.subprocess, "run", return_value=denied), \
             patch.object(drive.time, "sleep") as sleep:
            with self.assertRaises(RuntimeError):
                drive.rclone("copy", "source", drive.REMOTE)
            sleep.assert_not_called()

    def test_long_article_defaults_to_detail(self):
        text = " ".join(f"Lab{i} announced project{i} with partner{i} in city{i} to study technology{i}."
                        for i in range(40))
        row = dict(title="Lab updates", url="https://example.org/report", summary=text)
        result = engine.process_articles([row], {"model_unavailable"})[0]
        self.assertGreater(len(result["key_points"]), 5)
        self.assertEqual(result["ai_summary"], "\n".join(result["key_points"]))

    def test_qualified_amounts_and_abbreviations(self):
        from .brief import candidates, supported
        source = "Example Labs raised up to $5 million at its U.S. HQ in Virginia."
        self.assertEqual(candidates(source, "Example Labs"), [source])
        self.assertFalse(supported(source.replace("up to ", ""), source))
