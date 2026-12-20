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

    def test_panel_registry(self):
        """PANE-1, PANE-2, PANE-14: registered panels use a shared toolbar."""
        html = read("static/index.html")
        ids = re.findall(r'data-panel="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue({"turn", "radar", "recaps", "archive"}.issubset(ids))
        self.assertIn('id="panelTools"', html)
        self.assertNotIn('id="historyBtn"', html)
        self.assertIn("sessions", ids)
        self.assertNotIn('id="bPanes"', html)
        self.assertNotIn('id="paneDrawer"', html)
        self.assertNotIn('id="bSide"', html)


if __name__ == "__main__":
    unittest.main()
