"""Read-only spoken weather and dated headlines for the personal Mac server."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import http.client
import re
from threading import Lock
from time import time
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

FEEDS = {"world":"world","us":"us-news","business":"business","technology":"technology"}
_CACHE = {}
_LOCKS = {topic:Lock() for topic in FEEDS}
TOPIC = r"(?:world|international|us|u\.s\.|business|tech(?:nology)?)"
NEWS = rf"(?:(?:the |today's |latest |current |top )*(?:{TOPIC} )?(?:news|headlines|current events)(?: today)?|what(?:'s| is) (?:in the news|(?:happening|going on)(?: in the world)?))"
WEATHER = r"(?:the |today.s )?weather(?: forecast)?(?: today)?"
PREFIX = r"(?:(?:hey jarvis[, ]+)?(?:please )?(?:(?:catch me up on|brief me on|what's|what is|what are|tell me|give me|read me|read|show me) )?)"


def intent(text):
    text = " ".join(text.casefold().replace("’","'").strip(" .!?,").split())
    if len(text)>150:
        return None
    parts = re.split(r"(?:\s*,\s*(?:and\s+)?|\s+and\s+)",text.removeprefix("hey jarvis, ").removeprefix("hey jarvis "))
    kinds=set()
    topics=[]
    for part in parts:
        if re.fullmatch(PREFIX+NEWS,part):
            kinds.add("news")
            match=re.search(r"\b(world|international|us|u\.s\.|business|tech(?:nology)?)(?= (?:news|headlines|current events))",part)
            name=match[1] if match else "world"
            topic={"u.s.":"us","tech":"technology","international":"world"}.get(name,name)
            if topic not in topics:
                topics.append(topic)
        elif re.fullmatch(PREFIX+WEATHER,part):
            kinds.add("weather")
        else:
            return None
    return kinds,tuple(topics)


def story_url(url):
    try:
        u=urlsplit(url)
        return u.scheme=="https" and u.netloc in {"www.theguardian.com","theguardian.com"} and u.path.startswith("/")
    except ValueError:
        return False


def parse(raw, now):
    if len(raw)>524288 or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("Unsupported feed.")
    rows={}
    for item in ET.fromstring(raw).findall("./channel/item"):
        title=" ".join((item.findtext("title") or "").split())
        url=(item.findtext("link") or "").strip()
        try:
            date=parsedate_to_datetime(item.findtext("pubDate") or "")
            if date.tzinfo is None:
                continue
            stamp=date.timestamp()
        except (ValueError,TypeError,OverflowError):
            continue
        if title and len(title)<=350 and story_url(url) and now-72*3600<=stamp<=now+300:
            rows.setdefault(url,{"title":title,"url":url,"published":date.astimezone(timezone.utc).isoformat()})
    return sorted(rows.values(),key=lambda r:r["published"],reverse=True)[:3]


def fetch(topic):
    conn=http.client.HTTPSConnection("www.theguardian.com",timeout=4)
    try:
        conn.request("GET","/"+FEEDS[topic]+"/rss",headers={"User-Agent":"Daybook personal RSS reader","Accept":"application/rss+xml, application/xml"})
        response=conn.getresponse()
        if response.status!=200:
            raise ValueError("Feed unavailable.")
        return response.read(524289)
    finally:
        conn.close()


def headlines(topic):
    with _LOCKS[topic]:
        now=time()
        saved,rows=_CACHE.get(topic,(0,[]))
        stale=False
        cached=bool(rows) and now-saved<300
        if not cached:
            try:
                fresh=parse(fetch(topic),now)
                if not fresh:
                    raise ValueError("No recent dated stories.")
                saved,rows=now,fresh
                _CACHE[topic]=(saved,rows)
            except (OSError,ValueError,http.client.HTTPException,ET.ParseError):
                if not rows or now-saved>7200:
                    return "I couldn’t verify recent "+topic+" headlines from The Guardian.", []
                stale=True
        stamp=datetime.fromtimestamp(saved,timezone.utc).strftime("%b %d at %H:%M UTC")
        prefix="Live update unavailable. Last checked" if stale else "Last checked" if cached else "Checked"
        return f"The Guardian, {topic} headlines. {prefix} {stamp}. "+" ".join(f"{i}. {r['title']}" for i,r in enumerate(rows,1)),rows


def weather():
    from day_tools import forecast
    try:
        data=forecast({})
        obs=data.get("current") or {}
        if data.get("status")=="available" and data.get("city") and (obs.get("condition") or obs.get("temperature") is not None):
            value=obs.get("temperature")
            detail=obs.get("condition") or ""
            if value is not None:
                detail+=(", " if detail else "")+f"{value:g} degrees Fahrenheit"
            return f"In {data['city']}, {detail}. Updated {obs.get('localTime','')}."
    except (ValueError,OSError):
        pass
    return "I couldn’t verify the current weather."


def briefing(request):
    kinds,topics=request
    lines=[]
    stories=[]
    if "weather" in kinds:
        lines.append(weather())
    for topic in topics:
        spoken,section=headlines(topic)
        lines.append(spoken)
        stories.extend(section)
    stories=list({story["url"]:story for story in stories}.values())
    return {"content":" ".join(lines),"news_stories":stories}
