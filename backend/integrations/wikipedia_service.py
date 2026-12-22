"""Wikipedia search service with word-boundary filler cleanup."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import wikipedia

logger = logging.getLogger("jarvis.integrations.wikipedia")

wikipedia.set_user_agent("JarvisVoiceAssistant/1.0 (local-user)")

_FILLER_PHRASES = (
    "according to wikipedia",
    "search wikipedia for",
    "search wikipedia",
    "on wikipedia",
    "from wikipedia",
    "according to",
    "tell me about",
    "search for",
    "wikipedia",
    "tell me",
    "what are",
    "what is",
    "who are",
    "who is",
    "define",
    "explain",
    "search",
    "please",
    "jarvis",
    "hello",
    "hey",
    "pls",
    "hi",
)


@dataclass(frozen=True)
class WikipediaResult:
    """Structured Wikipedia lookup outcome."""

    success: bool
    query: str
    title: str | None
    summary: str
    disambiguated: bool = False


def clean_wikipedia_query(query: str) -> str:
    """Strip wake word and filler phrases using word boundaries so words stay intact."""
    cleaned = (query or "").lower()
    for phrase in _FILLER_PHRASES:
        pattern = r"\b" + re.escape(phrase) + r"\b"
        cleaned = re.sub(pattern, " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _sanitize_summary(text: str) -> str:
    cleaned = re.sub(r"[\(\)\[\]\{\}\'\"“”–]", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


class WikipediaService:
    """Fetch concise spoken-friendly summaries from Wikipedia."""

    def __init__(self, sentences: int = 2) -> None:
        self._sentences = max(1, min(5, sentences))

    def search(self, raw_query: str) -> WikipediaResult:
        topic = clean_wikipedia_query(raw_query)
        if not topic:
            return WikipediaResult(
                success=False,
                query="",
                title=None,
                summary="Sorry, I did not catch the topic you would like me to look up on Wikipedia.",
            )

        logger.info("Searching Wikipedia for: %r", topic)
        try:
            summary = wikipedia.summary(topic, sentences=self._sentences)
            return WikipediaResult(
                success=True,
                query=topic,
                title=topic.title(),
                summary=_sanitize_summary(summary),
            )
        except wikipedia.exceptions.DisambiguationError as exc:
            first_option = exc.options[0] if exc.options else topic
            logger.info("Wikipedia disambiguation for %r -> %r", topic, first_option)
            try:
                summary = wikipedia.summary(first_option, sentences=self._sentences)
                return WikipediaResult(
                    success=True,
                    query=topic,
                    title=first_option,
                    summary=f"Showing results for {first_option}. {_sanitize_summary(summary)}",
                    disambiguated=True,
                )
            except Exception as inner_exc:
                logger.error("Wikipedia disambiguation lookup failed: %s", inner_exc)
                return WikipediaResult(
                    success=False,
                    query=topic,
                    title=None,
                    summary="Sorry, I encountered ambiguity and could not retrieve a clear Wikipedia summary.",
                )
        except wikipedia.exceptions.PageError:
            return WikipediaResult(
                success=False,
                query=topic,
                title=None,
                summary=f"Sorry, I could not find a Wikipedia page for {topic}.",
            )
        except Exception as exc:
            logger.error("Wikipedia connection error: %s", exc)
            return WikipediaResult(
                success=False,
                query=topic,
                title=None,
                summary="Sorry, I am having trouble connecting to Wikipedia at the moment.",
            )
