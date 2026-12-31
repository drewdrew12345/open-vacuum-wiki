"""Keep troubleshooting instructions, model notes and source references together."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "site"))
from build import Html, features


class TroubleshootingGuideTests(unittest.TestCase):
    def setUp(self):
        self.model = dict(id="machine", name="Machine")
        self.html = Html(dict(unrendered=[], part_listings={}, known={}, recalls={}, models={},
                              brands=[]), ROOT)
        self.html._ref_notes = []

    def test_robot_guide_keeps_the_note_with_its_issue_and_support_source(self):
        ref = dict(src="support", quote="Source text", loc="line 1")
        issue = dict(symptom="Robot stops", notes="Keep <clear> & wait", refs=[ref],
                     causes=[dict(cause="Obstacle", fix="Check the path")])
        other = dict(issue, symptom="Robot turns", notes=None)
        self.html.wiki["sources"] = {
            "support": dict(source_type="oem_web", title="Robot help", url="https://example.org/help")
        }
        self.html.trouble_by_topic = {"robot-errors": [(self.model, "model", row) for row in (issue, other)]}
        with patch.object(self.html, "a", return_value="Robot"), patch.object(self.html, "write") as write:
            features.trouble_topic_page(self.html, "robot-errors", "Robot errors")
        body = write.call_args.args[2]
        first, second = body.split("Robot turns")
        self.assertIn("Keep &lt;clear&gt; &amp; wait", first)
        self.assertNotIn("Keep", second)
        self.assertNotIn("<clear>", body)
        self.assertIn("Robot help", first)
        self.assertIn("Source text", first)
        self.assertNotIn("troubleshooting table", body)
        self.assertNotIn("from the manuals", body)

    def test_guide_examples_link_to_complete_entries_instead_of_isolated_fixes(self):
        cause = dict(cause="Low battery", fix="Use the specified dock")
        issue = dict(symptom="Robot stopped", causes=[cause, cause], notes="Check voltage")
        first = dict(id="a", name="A & B")
        second = dict(id="b", name="Family <B>")
        self.html.trouble_by_topic = {"robot-errors": [
            (first, "model", dict(symptom="Robot stalled", causes=[])),
            (first, "model", issue), (first, "model", issue), (second, "family", issue),
        ]}
        with patch.object(self.html, "a", return_value="Machine"), patch.object(self.html, "write") as write:
            features.trouble_topic_page(self.html, "robot-errors", "Robot errors")
        summary, details = write.call_args.args[2].split('<h2 id="by-model">')
        self.assertIn("3 of 4", summary)
        self.assertNotIn("Use the specified dock", summary)
        self.assertEqual(summary.count('href="#issue-'), 2)
        for anchor, name in (("issue-model-a-2", "A &amp; B"), ("issue-family-b-1", "Family &lt;B&gt; (family)")):
            self.assertIn(f'<a href="#{anchor}">{name}</a>', summary)
            row = details.split(f'<tr id="{anchor}">')[1].split("</tr>")[0]
            self.assertIn("Use the specified dock", row)
            self.assertIn("Check voltage", row)


if __name__ == "__main__":
    unittest.main()
