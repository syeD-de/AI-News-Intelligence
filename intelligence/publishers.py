"""Public publisher content only. Do not follow arbitrary URLs from RSS or access restricted pages."""
from datetime import datetime, timezone
import re
from urllib.parse import urljoin, urlsplit

from lxml import etree, html
import requests

from .engine import clean_content, clean_text


def page(url):
    with requests.get(url, stream=True, timeout=(5,12), allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError(f"Publisher HTTP {response.status_code}")
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > 5000000:
                raise ValueError("Page too large")
    return html.fromstring(bytes(data).decode("utf-8", "replace"))


def from_page(tree):
    for e in tree.xpath('//nav|//script|//style|//aside|//footer|//form|//noscript|//button'):
        e.drop_tree()
    for selector in (
        '//div[contains(concat(" ",normalize-space(@class)," ")," prose ")]//p',
        '//*[@id="pcl-full-content" or @itemprop="articleBody" or @id="story_details"]//p',
        '//*[contains(@class,"entry-content")]//p', '//article//p', '//main//p'
    ):
        ps = []
        for p in tree.xpath(selector):
            text = clean_text(p.text_content())
            previous = p.getprevious()
            if previous is not None and previous.tag == "h4":
                label = clean_text(previous.text_content())
                if label and len(label) <= 65 and not text.startswith(label):
                    text = f"{label} — {text}"
            ps.append(text)
        ps = [p for p in ps if len(p.split()) >= 5 and not re.search(
            r"(?i)^(?:sign up|subscribe|advertisement|join our|read more|also read|click here|follow us|the post .+ appeared first)", p)]
        if ps:
            return " ".join(dict.fromkeys(ps))
    return ""


def article(entry, link):
    summary = clean_content(entry.get("summary"))
    full = max((clean_content(c["value"]) for c in entry.get("content", []) if c.get("value")), default="", key=len)
    if len(full.split()) >= 90 and len(full) > len(summary):
        return full
    parsed = urlsplit(link)
    allowed = {"dailyaibrief.com", "indianexpress.com", "techcrunch.com", "www.therundown.ai",
               "openai.com", "blog.google", "arstechnica.com", "analyticsindiamag.com"}
    if parsed.scheme == "https" and parsed.netloc in allowed:
        try:
            tree = page(link)
            text = from_page(tree)
            meta = tree.xpath('//meta[@property="og:description" or @name="description"]/@content')
            return max([text, full, summary, *meta], key=len)
        except (requests.RequestException, ValueError, etree.Error):
            pass
    return max(summary, full, key=len)


def archive(url, now):
    host = urlsplit(url).hostname
    links = []
    if host == "www.therundown.ai":
        response = requests.get(url, timeout=15)
        response.raise_for_status()
        root = etree.fromstring(response.content, parser=etree.XMLParser(resolve_entities=False, no_network=True))
        for item in root:
            link = item.findtext("{*}loc", "")
            stamp = item.findtext("{*}lastmod", "")
            if link.endswith("/about") or not re.match(r"https://www\.therundown\.ai/(news|articles)/", link):
                continue
            # lastmod only narrows discovery. The article supplies the publication date.
            midnight = now.replace(hour=0, minute=0, second=0).astimezone(timezone.utc)
            if not stamp or stamp[:10] >= midnight.date().isoformat():
                links.append(link)
    else:
        tree = page(url)
        links = [urljoin(url,p) for p in tree.xpath('//a[starts-with(@href,"/p/")]/@href')]
        if not links:
            raise ValueError("Archive unavailable")

    def read(link):
        if urlsplit(link).netloc != host:
            return None
        tree = page(link)
        timestamps = tree.xpath('//meta[@property="article:published_time"]/@content') or tree.xpath('//time/@datetime')
        if not timestamps or not tree.xpath('//h1'):
            return None
        stamp = datetime.fromisoformat(timestamps[0])
        if not stamp.tzinfo:
            return None
        return dict(link=link,title=tree.xpath('//h1')[0].text_content(),
                    published_parsed=stamp.utctimetuple(),content=[{"value":from_page(tree)}])

    rows = []
    errors = 0
    for link in dict.fromkeys(links):
        try:
            row = read(link)
            if row:
                rows.append(row)
            else:
                errors += 1
        except (requests.RequestException, ValueError, etree.Error):
            errors += 1
    if errors and not rows:
        raise ValueError("No accessible issues")
    return rows, errors
