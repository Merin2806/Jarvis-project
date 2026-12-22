"""Live news intelligence with RSS (no API key needed) and optional NewsAPI/GNews adapters."""

from __future__ import annotations

import html
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

from backend.integrations.base import TTLCache, utc_now_iso

logger = logging.getLogger("jarvis.integrations.news")

# Curated reputable RSS feeds (Google News topic/regional RSS + established publishers).
RSS_CATEGORY_FEEDS: dict[str, list[tuple[str, str]]] = {
    "top": [
        ("Google News", "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en"),
        ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ],
    "india": [
        ("Google News India", "https://news.google.com/rss/headlines/section/topic/NATION?hl=en-IN&gl=IN&ceid=IN:en"),
        ("The Hindu", "https://www.thehindu.com/news/national/feeder/default.rss"),
    ],
    "maharashtra": [
        ("Google News Maharashtra", "https://news.google.com/rss/search?q=Maharashtra+news&hl=en-IN&gl=IN&ceid=IN:en"),
    ],
    "mumbai": [
        ("Google News Mumbai", "https://news.google.com/rss/search?q=Mumbai+OR+%22Navi+Mumbai%22&hl=en-IN&gl=IN&ceid=IN:en"),
    ],
    "world": [
        ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
        ("Google News World", "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-IN&gl=IN&ceid=IN:en"),
    ],
    "technology": [
        ("TechCrunch", "https://techcrunch.com/feed/"),
        ("BBC Tech", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    ],
    "ai": [
        ("Google News AI", "https://news.google.com/rss/search?q=artificial+intelligence+OR+AI+news&hl=en-IN&gl=IN&ceid=IN:en"),
    ],
    "science": [
        ("BBC Science", "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"),
    ],
    "business": [
        ("Google News Business", "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-IN&gl=IN&ceid=IN:en"),
    ],
    "sports": [
        ("Google News Sports", "https://news.google.com/rss/headlines/section/topic/SPORTS?hl=en-IN&gl=IN&ceid=IN:en"),
    ],
}

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG_RE.sub(" ", raw or ""))).strip()


def _safe_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return parsed.geturl()
    return ""


@dataclass(frozen=True)
class NewsArticle:
    headline: str
    source: str
    published_at: str
    summary: str
    url: str
    category: str

    def to_dict(self) -> dict[str, str]:
        return {
            "headline": self.headline,
            "source": self.source,
            "published_at": self.published_at,
            "summary": self.summary,
            "url": self.url,
            "category": self.category,
        }


@dataclass(frozen=True)
class NewsReport:
    success: bool
    category: str
    articles: list[NewsArticle] = field(default_factory=list)
    provider: str = "rss"
    updated_at: str = field(default_factory=utc_now_iso)
    cached: bool = False
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "category": self.category,
            "articles": [a.to_dict() for a in self.articles],
            "provider": self.provider,
            "updated_at": self.updated_at,
            "cached": self.cached,
            "error": self.error,
        }

    def to_speech_summary(self, *, max_items: int = 4) -> str:
        if not self.success or not self.articles:
            return self.error or f"Sorry, I could not retrieve {self.category} news at the moment."
        freshness = " (cached)" if self.cached else ""
        items = self.articles[:max_items]
        lines = [f"{i + 1}. {a.headline} ({a.source})" for i, a in enumerate(items)]
        return f"Here are the latest {self.category} headlines{freshness}: " + " ".join(lines)


def parse_rss_xml(xml_text: str, *, fallback_source: str, category: str) -> list[NewsArticle]:
    """Parse RSS 2.0 or Atom XML safely using stdlib ``xml.etree.ElementTree``."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        logger.warning("Malformed RSS feed from %s: %s", fallback_source, exc)
        return []

    articles: list[NewsArticle] = []

    # RSS 2.0 <item>
    for item in root.findall(".//item"):
        title = _strip_html(item.findtext("title") or "")
        link = _safe_url(item.findtext("link") or "")
        pub_date = (item.findtext("pubDate") or "").strip()
        desc = _strip_html(item.findtext("description") or "")[:240]
        source_el = item.find("source")
        source = (source_el.text.strip() if source_el is not None and source_el.text else "") or fallback_source
        if not title:
            continue
        articles.append(
            NewsArticle(
                headline=title,
                source=source,
                published_at=pub_date,
                summary=desc,
                url=link,
                category=category,
            )
        )

    # Atom <entry> fallback
    if not articles:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//atom:entry", ns) or root.findall(".//entry"):
            title = _strip_html(entry.findtext("atom:title", default="", namespaces=ns) or entry.findtext("title") or "")
            link_el = entry.find("atom:link", ns) or entry.find("link")
            link = _safe_url(link_el.attrib.get("href", "") if link_el is not None else "")
            pub_date = (entry.findtext("atom:updated", default="", namespaces=ns) or entry.findtext("updated") or "").strip()
            desc = _strip_html(entry.findtext("atom:summary", default="", namespaces=ns) or entry.findtext("summary") or "")[:240]
            if not title:
                continue
            articles.append(
                NewsArticle(
                    headline=title,
                    source=fallback_source,
                    published_at=pub_date,
                    summary=desc,
                    url=link,
                    category=category,
                )
            )
    return articles


class NewsService:
    """Multi-provider live news retriever (RSS default, optional NewsAPI/GNews)."""

    def __init__(
        self,
        *,
        provider: str = "rss",
        news_api_key: str | None = None,
        gnews_api_key: str | None = None,
        cache_ttl_seconds: int = 600,
        timeout: float = 12.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._provider = (provider or "rss").strip().lower()
        self._news_api_key = (news_api_key or "").strip() or None
        self._gnews_api_key = (gnews_api_key or "").strip() or None
        self._timeout = timeout
        self._client = client
        self._cache: TTLCache[NewsReport] = TTLCache(ttl_seconds=cache_ttl_seconds)

    @property
    def supported_categories(self) -> list[str]:
        return sorted(RSS_CATEGORY_FEEDS.keys())

    def _get_client(self) -> tuple[httpx.Client, bool]:
        if self._client is not None:
            return self._client, False
        return httpx.Client(timeout=self._timeout, follow_redirects=True), True

    def get_headlines(
        self,
        category: str = "top",
        *,
        limit: int = 5,
        use_cache: bool = True,
    ) -> NewsReport:
        norm_cat = (category or "top").strip().lower()
        if norm_cat == "tech":
            norm_cat = "technology"
        if norm_cat == "navi mumbai":
            norm_cat = "mumbai"
        if norm_cat not in RSS_CATEGORY_FEEDS:
            norm_cat = "top"

        limit = max(1, min(15, int(limit)))
        cache_key = f"{self._provider}:{norm_cat}:{limit}"
        if use_cache:
            cached = self._cache.get(cache_key)
            if cached is not None:
                return NewsReport(**{**cached.to_dict(), "articles": list(cached.articles), "cached": True})

        if self._provider == "newsapi" and self._news_api_key:
            report = self._fetch_newsapi(norm_cat, limit)
        elif self._provider == "gnews" and self._gnews_api_key:
            report = self._fetch_gnews(norm_cat, limit)
        else:
            report = self._fetch_rss(norm_cat, limit)

        if report.success:
            self._cache.set(cache_key, report)
        return report

    def _dedupe(self, articles: list[NewsArticle], limit: int) -> list[NewsArticle]:
        seen: set[str] = set()
        unique: list[NewsArticle] = []
        for article in articles:
            key = re.sub(r"[^a-z0-9]+", "", article.headline.lower())[:80]
            if not key or key in seen:
                continue
            seen.add(key)
            unique.append(article)
            if len(unique) >= limit:
                break
        return unique

    def _fetch_rss(self, category: str, limit: int) -> NewsReport:
        feeds = RSS_CATEGORY_FEEDS.get(category, RSS_CATEGORY_FEEDS["top"])
        collected: list[NewsArticle] = []
        client, owns_client = self._get_client()
        try:
            for source_name, feed_url in feeds:
                try:
                    resp = client.get(feed_url, headers={"User-Agent": "JarvisVoiceAssistant/1.0"})
                    if resp.status_code == 200:
                        collected.extend(parse_rss_xml(resp.text, fallback_source=source_name, category=category))
                except httpx.HTTPError as exc:
                    logger.warning("RSS feed '%s' unreachable: %s", source_name, exc)
        finally:
            if owns_client:
                client.close()

        articles = self._dedupe(collected, limit)
        if not articles:
            return NewsReport(
                success=False,
                category=category,
                provider="rss",
                error=f"Unable to retrieve live {category} news right now. Check your internet connection.",
            )
        return NewsReport(
            success=True,
            category=category,
            articles=articles,
            provider="rss",
            updated_at=utc_now_iso(),
        )

    def _fetch_newsapi(self, category: str, limit: int) -> NewsReport:
        client, owns_client = self._get_client()
        try:
            params: dict[str, Any] = {"pageSize": limit, "language": "en"}
            url = "https://newsapi.org/v2/top-headlines"
            if category in {"ai", "maharashtra", "mumbai"}:
                url = "https://newsapi.org/v2/everything"
                params["q"] = category
            elif category in {"india"}:
                params["country"] = "in"
            elif category in {"technology", "science", "business", "sports"}:
                params["category"] = category
            else:
                params["country"] = "in"

            resp = client.get(url, params=params, headers={"X-Api-Key": self._news_api_key or ""})
            if resp.status_code >= 400:
                return self._fetch_rss(category, limit)
            items = resp.json().get("articles") or []
            articles = [
                NewsArticle(
                    headline=_strip_html(str(it.get("title", ""))),
                    source=str((it.get("source") or {}).get("name", "NewsAPI")),
                    published_at=str(it.get("publishedAt", "")),
                    summary=_strip_html(str(it.get("description") or ""))[:240],
                    url=_safe_url(str(it.get("url", ""))),
                    category=category,
                )
                for it in items
                if it.get("title")
            ]
            return NewsReport(
                success=bool(articles),
                category=category,
                articles=self._dedupe(articles, limit),
                provider="newsapi",
                updated_at=utc_now_iso(),
            )
        except httpx.HTTPError:
            return self._fetch_rss(category, limit)
        finally:
            if owns_client:
                client.close()

    def _fetch_gnews(self, category: str, limit: int) -> NewsReport:
        client, owns_client = self._get_client()
        try:
            params: dict[str, Any] = {
                "lang": "en",
                "country": "in",
                "max": limit,
                "apikey": self._gnews_api_key,
            }
            if category in {"ai", "maharashtra", "mumbai"}:
                url = "https://gnews.io/api/v4/search"
                params["q"] = category
            else:
                url = "https://gnews.io/api/v4/top-headlines"
                topic_map = {"top": "general", "india": "nation", "world": "world", "technology": "technology", "science": "science", "business": "business", "sports": "sports"}
                params["topic"] = topic_map.get(category, "general")
            resp = client.get(url, params=params)
            if resp.status_code >= 400:
                return self._fetch_rss(category, limit)
            items = resp.json().get("articles") or []
            articles = [
                NewsArticle(
                    headline=_strip_html(str(it.get("title", ""))),
                    source=str((it.get("source") or {}).get("name", "GNews")),
                    published_at=str(it.get("publishedAt", "")),
                    summary=_strip_html(str(it.get("description") or ""))[:240],
                    url=_safe_url(str(it.get("url", ""))),
                    category=category,
                )
                for it in items
                if it.get("title")
            ]
            return NewsReport(
                success=bool(articles),
                category=category,
                articles=self._dedupe(articles, limit),
                provider="gnews",
                updated_at=utc_now_iso(),
            )
        except httpx.HTTPError:
            return self._fetch_rss(category, limit)
        finally:
            if owns_client:
                client.close()
