"""Collect public feed excerpts and available captions. Never use cookies or work around access restrictions."""
import calendar
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import re
from urllib.parse import urlsplit

import feedparser
import requests
from youtube_transcript_api import YouTubeTranscriptApi

from .engine import clean_content, normalize_url
from .publishers import archive, article


class TimedSession(requests.Session):
    def request(self, *args, **kwargs):
        kwargs["timeout"] = (5, 15)
        return super().request(*args, **kwargs)


def captions(video_id, languages):
    with TimedSession() as session:
        track = YouTubeTranscriptApi(http_client=session).fetch(video_id, languages=languages)
        return " ".join(s.text for s in track).strip()


def read_feed(url):
    with TimedSession() as session:
        retry = requests.adapters.Retry(total=1, status_forcelist=[502, 503, 504],
                                       respect_retry_after_header=False)
        session.mount("https://", requests.adapters.HTTPAdapter(max_retries=retry))
        with session.get(url, stream=True) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > 8000000:
                    raise ValueError("Feed exceeds 8 MB")
    parsed = feedparser.parse(bytes(data))
    if not parsed.version or (parsed.bozo and not parsed.entries):
        raise ValueError("Invalid feed")
    return parsed.entries


def collect_source(job, now, config):
    kind, name, address = job
    video = kind == "video"
    label = name + (" on YouTube" if video else "")
    notes, rows, seen = [], [], set()
    try:
        if video:
            if not re.fullmatch(r"UC[\w-]{22}", address):
                raise ValueError("Invalid channel")
            address = "https://www.youtube.com/feeds/videos.xml?channel_id=" + address
        if urlsplit(address).scheme != "https":
            raise ValueError("HTTPS feeds required")
        skipped = 0
        if name == "The Rundown AI":
            entries, skipped = archive(address, now)
        elif name == "Staying Ahead with AI":
            try:
                entries, skipped = archive(address, now)
            except Exception:
                entries = read_feed("https://news.google.com/rss/search?q=site%3Anewsletter.stayingahead.com&hl=en-IN&gl=IN&ceid=IN:en")
                notes.append("Staying Ahead blocked direct access. Only publicly indexed Google News entries were checked.")
        else:
            entries = read_feed(address)
    except Exception as exc:
        return [], [f"{label} could not be read ({type(exc).__name__})."], True

    candidates = []
    for entry in entries:
        try:
            stamp = entry.get("published_parsed")
            if not stamp:
                raise ValueError("Missing date")
            when = datetime.fromtimestamp(calendar.timegm(stamp), timezone.utc)
            if when > now or when.astimezone(now.tzinfo).date() != now.date():
                continue
            title = clean_content(entry.get("title"))
            link = entry.get("link", "")
            if not title or urlsplit(link).scheme not in {"http", "https"} or not urlsplit(link).hostname:
                raise ValueError("Missing fields")
            candidates.append((when, title, link, entry))
        except (TypeError, ValueError, OverflowError):
            skipped += 1
    for when, title, link, entry in sorted(candidates, key=lambda r: r[0], reverse=True):
        key = normalize_url(link)
        if key in seen:
            continue
        seen.add(key)
        item = dict(title=title, source=label, url=link, date=when.astimezone(now.tzinfo).date().isoformat())
        if video:
            vid = entry.get("yt_videoid") or entry.get("id", "").split(":")[-1]
            try:
                if not re.fullmatch(r"[\w-]{11}", vid):
                    raise ValueError("Invalid video ID")
                text = captions(vid, config["caption_languages"])
            except Exception:
                text = ""
            item.update(content_type="youtube", transcript=text, transcript_available=bool(text))
        else:
            item.update(content_type="article", summary=article(entry, link))
        rows.append(item)
    if skipped:
        notes.append(f"{label} had {skipped} entries with missing or invalid metadata.")
    return rows, notes, bool(skipped or notes)


INDIA = re.compile(
    r"\b(india(?:n|ns)?|bengaluru|bangalore|mumbai|delhi|noida|hyderabad|chennai|"
    r"goa|tirupati|pune|kolkata|kerala|gurugram|gurgaon|lucknow|indian rupee|upi|meity|isro|aadhaar|"
    r"indiaai|jio|airtel|tcs|infosys|swiggy|zomato|paytm|flipkart|ola electric|zerodha|"
    r"rupees|crore|lakh|pib|iit|reliance industries|dpiit|rbi|sebi|trai|bharat)\b|₹|\.in/", re.I
)


def india_story(row, domestic=False):
    text = f"{row['title']} {clean_content(row.get('summary'))[:650]} {row.get('url','')}"
    # India-specific newsrooms also cover some global stories.
    return bool(INDIA.search(text)) or (domestic and row['source'] in {"Inc42", "MediaNama"})


def collect(now, config):
    jobs = [(kind, name, value) for kind, section in (("news", "feeds"), ("video", "channels"), ("india", "india"))
            for name, value in config[section].items()]
    items, notes, counts = {"Global News": [], "Local News": []}, [], {}
    partial = False
    with ThreadPoolExecutor(max_workers=5) as pool:
        for job, (rows, messages, failed) in zip(jobs, pool.map(lambda j: collect_source(j, now, config), jobs)):
            for row in rows:
                local = india_story(row, job[0] == "india")
                items["Local News" if local else "Global News"].append(row)
            notes.extend(messages)
            counts[f"{job[0]}/{job[1]}"] = len(rows)
            partial |= failed
    return items, notes, counts, partial
