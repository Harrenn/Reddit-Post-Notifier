"""Decision-model post classifier (default: jev via 9Router).

The classifier tags each submission as JOB, SELLING, or OTHER:

- JOB:     the poster is hiring / seeking workers (incl. [task] gigs)
- SELLING: the poster is selling a physical item
- OTHER:   everything else (selling services, looking for work,
           buying/wanted, discussion)

Only JOB and SELLING posts are sent to Telegram (subreddits configured
with ``exempt: true`` bypass the classifier entirely). If the decision
model is unreachable or returns something unparseable, ``classify``
returns ``None`` and the caller falls back to deterministic
flair/title rules (see ``fallback_category``).
"""

import json
import re
import urllib.error
import urllib.request

CATEGORIES = ("JOB", "SELLING", "OTHER")

_PROMPT = """Classify this Reddit post into exactly one category:
- JOB: the poster is hiring or seeking workers. Includes [task] gigs
  where someone pays another person to do something.
- SELLING: the poster is selling a physical item (an object/goods
  for sale, e.g. flair "Item for sale" or title tags [FS]/[WTS]).
- OTHER: everything else. In particular: selling services (flair
  "For Hire", "Offer", "Freelancers", titles with "FOR HIRE"),
  people looking for work/a job, buying/wanted posts, discussion,
  questions, and anything you are unsure about.

Reply with exactly one word: JOB, SELLING, or OTHER.

Subreddit: {subreddit}
Flair: {flair}
Title: {title}
Body: {body}"""


def parse_tag(text):
    """Extract a category from a classifier reply, or None."""
    if not text:
        return None
    match = re.search(r"\b(JOB|SELLING|OTHER)\b", str(text).upper())
    return match.group(1) if match else None


def fallback_category(subreddit, title, flair):
    """Deterministic JOB/SELLING/OTHER guess from flair and title.

    Used only when the decision model is unavailable. Mirrors the
    physical-items-only policy: service selling (For Hire/Offer)
    and job seeking never count as JOB or SELLING.
    """
    flair_l = (flair or "").strip().lower()
    title_l = (title or "").lower()
    sub_l = (subreddit or "").lower()

    if "hiring" in flair_l or flair_l == "task":
        return "JOB"
    if "for sale" in flair_l:
        return "SELLING"
    if "[task]" in title_l or "[hiring]" in title_l or "hiring" in title_l:
        return "JOB"
    if "[fs]" in title_l or "for sale" in title_l or "[wts]" in title_l:
        return "SELLING"
    # Legacy OnlineJobsPH title signals (see config.yaml): posts that
    # passed the old title filter are treated as hiring posts.
    if sub_l == "onlinejobsph" and any(
        term in title_l
        for term in ("need help", "lf", "looking for", "hiring", "statistician")
    ):
        return "JOB"
    return "OTHER"


class DecisionClassifier:
    """OpenAI-compatible chat client for the decision model."""

    def __init__(self, base_url, model, api_key="", timeout=30):
        self.base_url = (base_url or "").rstrip("/")
        self.model = model
        self.api_key = api_key or ""
        self.timeout = timeout

    def classify(self, subreddit, title, flair, body=""):
        """Return JOB/SELLING/OTHER, or None if the model is unusable."""
        if not self.base_url or not self.model:
            return None
        prompt = _PROMPT.format(
            subreddit=subreddit or "",
            flair=flair or "",
            title=title or "",
            body=(body or "")[:1000],
        )
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [{"role": "user", "content": prompt}],
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                data = json.load(resp)
            content = data["choices"][0]["message"]["content"]
        except Exception as exception:  # HTTP, URL, JSON, timeout, ...
            print(f"Classifier error ({self.model}): {exception}")
            return None
        tag = parse_tag(content)
        if tag is None:
            print(f"Classifier returned unparseable reply: {content!r}")
        return tag
