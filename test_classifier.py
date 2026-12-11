"""Tests for decision-model tagging/filtering. Run: python -m unittest"""

import datetime
import types
import unittest

from classifier import fallback_category, parse_tag
from config_schema import RedditConfig
import app as rpn


def make_submission(title="A post", flair=None, sub="phclassifieds", body=""):
    return types.SimpleNamespace(
        title=title,
        link_flair_text=flair,
        subreddit=types.SimpleNamespace(display_name=sub),
        permalink=f"/r/{sub}/comments/x/a_post/",
        created_utc=datetime.datetime.now(datetime.timezone.utc).timestamp(),
        selftext=body,
        id="x1",
    )


def make_reddit_config(subreddits, title="{CATEGORY} {SUBREDDIT} - {TITLE}"):
    return RedditConfig(
        client="c",
        secret="s",
        agent="test",
        notification_title=title,
        notification_body="{URL}",
        subreddits=subreddits,
    )


class FakeApprise:
    def __init__(self):
        self.sent = []

    def notify(self, title=None, body=None):
        self.sent.append((title, body))


class StubClassifier:
    """Classifier stub: returns a fixed tag, or None to simulate failure."""

    def __init__(self, tag):
        self.tag = tag
        self.calls = 0

    def classify(self, subreddit, title, flair, body=""):
        self.calls += 1
        return self.tag


class TestParseTag(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(parse_tag("JOB"), "JOB")
        self.assertEqual(parse_tag("selling"), "SELLING")
        self.assertEqual(parse_tag("OTHER."), "OTHER")

    def test_word_in_sentence(self):
        self.assertEqual(parse_tag("The category is SELLING."), "SELLING")

    def test_garbage(self):
        self.assertIsNone(parse_tag(""))
        self.assertIsNone(parse_tag(None))
        self.assertIsNone(parse_tag("maybe later"))


class TestFallbackCategory(unittest.TestCase):
    def test_job_flairs(self):
        self.assertEqual(fallback_category("phclassifieds", "x", "Hiring"), "JOB")
        self.assertEqual(fallback_category("slavelabour", "x", "Task"), "JOB")
        self.assertEqual(
            fallback_category("onlineservicesPH", "x", "Hiring"), "JOB"
        )

    def test_selling_flair(self):
        self.assertEqual(
            fallback_category("phclassifieds", "x", "Item for sale"), "SELLING"
        )

    def test_service_selling_is_other(self):
        self.assertEqual(
            fallback_category("onlineservicesPH", "x", "For Hire / Online Service"),
            "OTHER",
        )
        self.assertEqual(fallback_category("slavelabour", "x", "Offer"), "OTHER")

    def test_job_seeking_is_other(self):
        self.assertEqual(
            fallback_category("phclassifieds", "x", "Need a job"), "OTHER"
        )

    def test_title_signals(self):
        self.assertEqual(
            fallback_category("slavelabour", "[task] do thing", None), "JOB"
        )
        self.assertEqual(
            fallback_category("phclassifieds", "[FS] used phone", None), "SELLING"
        )
        self.assertEqual(
            fallback_category("OnlineJobsPH", "LF statistician", None), "JOB"
        )


class TestProcessSubmission(unittest.TestCase):
    def run_case(self, submission, subreddits, classifier=None):
        apprise = FakeApprise()
        rpn.process_submission(
            submission,
            make_reddit_config(subreddits),
            apprise,
            "false",
            classifier,
        )
        return apprise.sent

    def test_classifier_job_tag(self):
        sent = self.run_case(
            make_submission(title="Need a dev", flair="Whatever"),
            [{"phclassifieds": {}}],
            StubClassifier("JOB"),
        )
        self.assertEqual(sent[0][0], "[JOB] phclassifieds - Need a dev")

    def test_classifier_selling_tag(self):
        sent = self.run_case(
            make_submission(title="Used phone", flair="Whatever"),
            [{"phclassifieds": {}}],
            StubClassifier("SELLING"),
        )
        self.assertEqual(sent[0][0], "[SELLING] phclassifieds - Used phone")

    def test_classifier_other_skips(self):
        sent = self.run_case(
            make_submission(),
            [{"phclassifieds": {}}],
            StubClassifier("OTHER"),
        )
        self.assertEqual(sent, [])

    def test_exempt_uses_flair_and_skips_classifier(self):
        stub = StubClassifier("OTHER")
        sent = self.run_case(
            make_submission(
                title="Sulit find", flair="Sulit Shopping 🛍️", sub="AtinAtinLang"
            ),
            [{"AtinAtinLang": {"exempt": True}}],
            stub,
        )
        self.assertEqual(stub.calls, 0)
        self.assertEqual(
            sent[0][0], "[Sulit Shopping 🛍️] AtinAtinLang - Sulit find"
        )

    def test_fallback_when_classifier_fails(self):
        sent = self.run_case(
            make_submission(title="iPhone for sale", flair="Item for sale"),
            [{"phclassifieds": {"flair": ["Hiring", "Item for sale"]}}],
            StubClassifier(None),
        )
        self.assertEqual(sent[0][0], "[SELLING] phclassifieds - iPhone for sale")

    def test_fallback_blocks_service_selling(self):
        sent = self.run_case(
            make_submission(
                title="I will design your logo",
                flair="For Hire / Online Service",
                sub="onlineservicesPH",
            ),
            [{"onlineservicesPH": {"flair": ["Hiring"]}}],
            StubClassifier(None),
        )
        self.assertEqual(sent, [])

    def test_no_classifier_uses_fallback(self):
        sent = self.run_case(
            make_submission(title="[task] fix my PC", flair="Task", sub="slavelabour"),
            [{"slavelabour": {"title": ["[task]"]}}],
            classifier=None,
        )
        self.assertEqual(sent[0][0], "[JOB] slavelabour - [task] fix my PC")


if __name__ == "__main__":
    unittest.main()
