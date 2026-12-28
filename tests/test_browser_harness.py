"""#594: the browser tests never hang with no output: every step to Chrome has its own time, the setup's requests
too, and a dialog in the page is dismissed and reported."""
import glob, os, re, unittest

HERE = os.path.dirname(os.path.abspath(__file__))


class NoSilentHang(unittest.TestCase):
    def test_every_browser_test_bounds_its_steps(self):
        files = sorted(glob.glob(os.path.join(HERE, "browser_*.mjs")))
        self.assertGreaterEqual(len(files), 3)
        for f in files:
            src = open(f, encoding="utf-8").read()
            name = os.path.basename(f)
            self.assertIn("SMOKE_STEP_MS", src, f"{name}: a step to Chrome has no time of its own")
            self.assertIn("Page.javascriptDialogOpening", src, f"{name}: a dialog in the page would stop it")
            self.assertIn("sock.onclose", src, f"{name}: a closed page would leave its steps waiting")
            for m in re.finditer(r"await fetch\(`http://127\.0\.0\.1[^)]*\)", src):
                self.assertIn("AbortSignal.timeout", m.group(0), f"{name}: {m.group(0)} has no time limit")


if __name__ == "__main__":
    unittest.main()
