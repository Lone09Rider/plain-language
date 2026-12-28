"""use web

A page is drawn again after every click, so it always shows the latest values.
It runs on your own computer only.
"""
import html
import re
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

from .base import PlainError, need_list, show, to_value

NAME = r"[A-Za-z_]\w*"

STYLE = """
:root{--bg:#f4f1fb;--bg2:#fdeee4;--card:#fff;--soft:#f7f6fb;--fg:#1f2130;--line:#e6e3f0;--accent:#4f46e5;--accent2:#c026a8}
@media (prefers-color-scheme:dark){:root{--bg:#12121a;--bg2:#1d1420;--card:#1b1c27;--soft:#232534;--fg:#eeedf5;--line:#33364a;--accent:#6d66f0;--accent2:#c93bb0}}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;padding:32px 16px;background:linear-gradient(160deg,var(--bg),var(--bg2)) fixed;color:var(--fg);font:16px/1.6 system-ui,"Segoe UI",sans-serif}
main{max-width:640px;margin:auto;background:var(--card);border:1px solid var(--line);border-radius:22px;padding:28px;box-shadow:0 18px 50px rgba(40,30,90,.14);overflow:hidden}
h1{margin:26px 0 10px;font-size:1.2rem;line-height:1.3}
h1:first-of-type{margin:-28px -28px 20px;padding:34px 28px;font-size:2rem;color:#fff;background:linear-gradient(120deg,var(--accent),var(--accent2))}
p{margin:10px 0;overflow-wrap:anywhere}
ul{list-style:none;margin:10px 0;padding:0}
li{margin:6px 0;padding:10px 14px;background:var(--soft);border:1px solid var(--line);border-radius:10px;overflow-wrap:anywhere}
label{display:block;margin:16px 0 8px;font-weight:600}
input{display:block;width:100%;margin-top:6px;padding:12px 14px;font:inherit;font-weight:400;color:inherit;background:var(--soft);border:1px solid var(--line);border-radius:12px}
button{margin:5px 8px 5px 0;padding:11px 20px;font:inherit;font-weight:600;color:#fff;background:var(--accent);border:0;border-radius:999px;cursor:pointer;box-shadow:0 4px 12px rgba(79,70,229,.28)}
button:hover{filter:brightness(1.1)}
button:focus-visible,input:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.said,.problem{margin-top:18px;padding:12px 16px;border-radius:12px;background:var(--soft);border:1px solid var(--line);border-left:5px solid var(--accent)}
.problem{border-left-color:#d0443c}
"""


class Site:
    """One page: what it shows now, and what its buttons do."""

    def __init__(self, program, title, body, variables, line):
        self.program, self.title, self.body = program, title, body
        self.variables, self.line = variables, line
        self.token = secrets.token_urlsafe(16)  # stops other websites pressing our buttons
        self.parts, self.buttons, self.inputs = None, [], set()
        self.said, self.problem, self.drawing = [], None, 0

    def draw(self):
        """Run the page lines and return the finished page."""
        program = self.program
        self.parts, self.buttons, self.inputs = [], [], set()
        self.drawing += 1
        problem, title, said = self.problem, "Plain", []
        program.said = said
        try:
            title = show(self.title(self.variables))
            program.execute(self.body, self.variables)
        except PlainError as error:
            problem = describe(error)
        finally:
            program.said = None
            program.loops.clear()
        messages = "".join(f'<p class="said">{html.escape(m)}</p>' for m in said + self.said)
        if problem:
            messages += f'<p class="problem">{html.escape(problem)}</p>'
        content = "".join(self.parts) + messages
        self.parts = None
        return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width,initial-scale=1">'
                f"<title>{html.escape(title)}</title><style>{STYLE}</style></head><body><main>"
                f'<form method="post" action="/" autocomplete="off">'
                f'<input type="hidden" name="token" value="{self.token}">'
                f'<input type="hidden" name="drawing" value="{self.drawing}">'
                f"{content}</form></main></body></html>")

    def press(self, form):
        """Keep what was typed, then run the lines of the pressed button."""
        program = self.program
        self.said, self.problem = [], None
        for name in self.inputs:
            if "box_" + name in form:
                self.variables[name] = to_value(form["box_" + name].strip())
        if form.get("drawing") != str(self.drawing):
            return  # the button belongs to an older copy of the page
        number = form.get("button", "")
        if not number.isdigit() or int(number) >= len(self.buttons):
            return
        body, loop_values = self.buttons[int(number)]
        self.variables.update(loop_values)
        program.said = self.said
        try:
            program.execute(body, self.variables)
        except PlainError as error:
            self.problem = describe(error)
        finally:
            program.said = None


def describe(error):
    where = f" on line {error.line}" if error.line else ""
    return f"Problem{where}: {error.message}"


def drawing_site(program, word, line):
    if program.site is None or program.site.parts is None:
        raise PlainError(f"'{word}' only works inside a page.", line)
    return program.site


def page(program, number, indent, rest):
    title = program.parser(rest, number).whole()
    body = program.inner_block(number, indent)

    def run(running, variables):
        if running.site is not None:
            raise PlainError("A program can have only one page.", number)
        running.site = Site(running, title, body, variables, number)

    return ("do", run)


def showing(word, tag):
    def build(program, number, indent, rest):
        value = program.parser(rest, number).whole()

        def run(running, variables):
            site = drawing_site(running, word, number)
            site.parts.append(f"<{tag}>{html.escape(show(value(variables)))}</{tag}>")

        return ("do", run)

    return build


def bullets(program, number, indent, rest):
    value = program.parser(rest, number).whole()

    def run(running, variables):
        site = drawing_site(running, "bullets", number)
        items = need_list(value(variables), number)
        rows = "".join(f"<li>{html.escape(show(item))}</li>" for item in items)
        site.parts.append(f"<ul>{rows}</ul>")

    return ("do", run)


def input_box(program, number, indent, rest):
    match = re.fullmatch(rf"(.+?)\s+and call it\s+({NAME})", rest)
    if not match:
        raise PlainError('Write it like this: input "Your name" and call it name', number)
    label = program.parser(match[1], number).whole()
    name = program.check_name(match[2], number)

    def run(running, variables):
        site = drawing_site(running, "input", number)
        if name not in variables:
            variables[name] = ""
        site.inputs.add(name)
        site.parts.append(
            f"<label>{html.escape(show(label(variables)))}"
            f'<input name="box_{name}" value="{html.escape(show(variables[name]))}"></label>')

    return ("do", run)


def button(program, number, indent, rest):
    label = program.parser(rest, number).whole()
    lines, i = program.lines, program.index
    if i >= len(lines) or lines[i][1] <= indent or lines[i][2] != "when clicked":
        raise PlainError("Under a button, write 'when clicked', pushed in by 4 spaces.", number)
    clicked_line, clicked_indent, _ = lines[i]
    program.index += 1
    body = program.inner_block(clicked_line, clicked_indent)

    def run(running, variables):
        site = drawing_site(running, "button", number)
        site.parts.append(f'<button name="button" value="{len(site.buttons)}">'
                          f"{html.escape(show(label(variables)))}</button>")
        site.buttons.append((body, dict(running.loops)))

    return ("do", run)


def make_server(site, port=8000):
    class Handler(BaseHTTPRequestHandler):
        def allowed(self):
            host = self.headers.get("Host", "").rsplit(":", 1)[0]
            if host in ("127.0.0.1", "localhost"):
                return True
            self.send_error(403)
            return False

        def do_GET(self):
            if not self.allowed():
                return
            if self.path != "/":
                return self.send_error(404)
            body = site.draw().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if not self.allowed():
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length > 100_000:
                return self.send_error(413)
            data = self.rfile.read(length).decode("utf-8", "replace")
            form = {key: values[0] for key, values in
                    parse_qs(data, keep_blank_values=True).items()}
            if not secrets.compare_digest(form.get("token", "").encode(), site.token.encode()):
                return self.send_error(403)
            site.press(form)
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

        def log_message(self, *args):
            pass

    class Server(HTTPServer):
        allow_reuse_address = False  # on Windows, reuse would let two programs share a port

    try:
        return Server(("127.0.0.1", port), Handler)
    except OSError:
        return Server(("127.0.0.1", 0), Handler)  # port busy: take any free one


def serve(site, open_browser=True):
    server = make_server(site)
    address = f"http://127.0.0.1:{server.server_port}/"
    print(f"Your page is ready: {address}\nPress Ctrl+C to stop.", flush=True)
    if open_browser:
        webbrowser.open(address)
    try:
        server.serve_forever()
    finally:
        server.server_close()


SENTENCES = {
    "page": page,
    "heading": showing("heading", "h1"),
    "text": showing("text", "p"),
    "bullets": bullets,
    "input": input_box,
    "button": button,
}
