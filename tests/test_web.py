import re
import threading
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from test_plain import ROOT, output, plain
from plain_packages import web


class Web(unittest.TestCase):
    def setUp(self):
        source = (ROOT / "examples" / "shop.plain").read_text(encoding="utf-8")
        self.site = plain.run(source).site
        self.server = web.make_server(self.site, 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.address = f"http://127.0.0.1:{self.server.server_port}/"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def page(self):
        return urlopen(self.address).read().decode()

    def press(self, label, **boxes):
        page = self.page()
        form = dict(re.findall(r'name="(token|drawing)" value="([^"]*)"', page))
        form["button"] = re.search(rf'value="(\d+)">{label}<', page)[1]
        form.update({"box_" + name: value for name, value in boxes.items()})
        return urlopen(self.address, urlencode(form).encode()).read().decode()

    def test_buttons_remember_their_item_and_text_is_safe(self):
        self.assertIn("Your basket is empty", self.press("Order now"))
        self.press("Add Ladoo")
        self.assertIn("In your basket: Ladoo, Jalebi", self.press("Add Jalebi"))
        page = self.press("Order now", name="<b>Asha</b>")
        self.assertIn("Thank you &lt;b&gt;Asha&lt;/b&gt;!", page)
        self.assertNotIn("<b>Asha", page)

    def test_other_websites_cannot_press_buttons(self):
        with self.assertRaises(HTTPError) as caught:
            urlopen(self.address, b"token=guess&button=0")
        self.assertEqual(caught.exception.code, 403)


class WebProblems(unittest.TestCase):
    def test_mistakes(self):
        for source in ('use web\nheading "x"', 'use web\npage "a"\n    button "b"\n        say 1',
                       'use web\npage "a"\n    text 1\npage "b"\n    text 2', 'page "a"\n    say 1'):
            with self.subTest(source=source):
                with self.assertRaises(plain.PlainError):
                    output(source)

    def test_problem_is_shown_on_the_page(self):
        site = plain.run('use web\npage "a"\n    text nothing_here').site
        self.assertIn("Problem on line 3", site.draw())


if __name__ == "__main__":
    unittest.main()
