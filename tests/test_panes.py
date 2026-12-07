"""The page's panes (docs/rules.md, "Panes")."""
import glob, os, re, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(pattern):
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, pattern), recursive=True)):
        with open(f, encoding="utf-8") as fh:
            out.append(fh.read())
    return "\n".join(out)


class Panes(unittest.TestCase):
    def test_hiding_a_pane_only_hides_it(self):
        """PANE-4: the panes are the browser's own choice: no call to the server carries them, and the server knows
        nothing of them, so recaps are still written and the Radar still checks its sources."""
        js = read("static/js/*.js")
        calls = re.findall(r"api\([^\n]*", js)
        self.assertTrue(calls)
        self.assertEqual([c for c in calls if re.search(r"[pP]anes", c)], [])
        self.assertNotIn("mc.panes", read("mycenter/**/*.py") + read("server.py"))
        self.assertIn("localStorage.setItem(\"mc.panes\"", js)

    def test_the_four_panes_are_on_the_page(self):
        """PANE-1, PANE-2: the right column holds Your turn, Radar and Recaps, each a pane of its own; the header's Panes
        button replaces the old right-column button."""
        html = read("static/index.html")
        self.assertEqual(re.findall(r'class="pane (p-[a-z]+)"', html), ["p-turn", "p-radar", "p-recaps"])
        self.assertIn('id="bPanes"', html)
        self.assertNotIn('id="bSide"', html)


if __name__ == "__main__":
    unittest.main()
