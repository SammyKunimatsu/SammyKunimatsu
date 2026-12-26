"""Local preview server that mimics how GitHub serves a profile README.

    python tools/serve.py [port]

- Serves the repository root.
- Sends the same Content-Security-Policy header that raw.githubusercontent.com
  sends for repository files, so an SVG that renders here renders on GitHub.
- /preview        -> README.md rendered inside a GitHub-like page (dark theme), with the
                    profile sidebar and the same column widths as the real page
- /preview?light  -> same, light theme

The README is rendered by GitHub's own Markdown API through the `gh` CLI
(cached in tools/.cache/readme.html and refreshed when README.md changes).
"""
from __future__ import annotations

import http.server
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "tools" / ".cache"
RAW_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"

PAGE = """<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Preview do perfil</title>
<style>
  :root {{ color-scheme: {scheme}; }}
  body {{ margin:0; background:{bg}; color:{fg};
         font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",Helvetica,Arial,sans-serif; }}
  /* mesmas larguras medidas no perfil real: a barra lateral espreme a coluna do README */
  .wrap {{ display:flex; gap:16px; justify-content:center; padding:24px 0; }}
  .side {{ display:none; flex:none; width:256px; }}
  .side i {{ display:block; border-radius:50%; aspect-ratio:1; background:{border}; margin-bottom:16px; }}
  .side b {{ display:block; height:14px; border-radius:7px; background:{border}; margin:10px 0; width:70%; }}
  .box {{ box-sizing:border-box; flex:none; width:calc(100vw - 32px); border:1px solid {border}; border-radius:6px; padding:24px; }}
  @media (min-width:768px)  {{ .side {{ display:block; }} .box {{ width:calc(100vw - 335px); }} }}
  @media (min-width:1012px) {{ .side {{ width:296px; }} .box {{ width:min(calc(100vw - 399px), 896px); }} }}
  .box > :first-child {{ margin-top:0; }}
  .path {{ font:12px ui-monospace,SFMono-Regular,Consolas,monospace; color:{muted}; margin-bottom:16px; }}
  img {{ max-width:100%; box-sizing:content-box; border-style:none; }}
  img[align=right] {{ padding-left:20px; }}
  img[align=left] {{ padding-right:20px; }}
  a {{ color:{link}; text-decoration:none; }}
  p, ul, details, table, blockquote {{ margin-top:0; margin-bottom:16px; }}
  ul {{ padding-left:2em; }}
  li + li {{ margin-top:.25em; }}
  h1,h2,h3,h4 {{ margin:24px 0 16px; font-weight:600; line-height:1.25; }}
  h1,h2 {{ padding-bottom:.3em; border-bottom:1px solid {border}; }}
  hr {{ height:.25em; padding:0; margin:24px 0; background:{border}; border:0; }}
  code {{ padding:.2em .4em; font-size:85%; background:{code}; border-radius:6px;
          font-family:ui-monospace,SFMono-Regular,Consolas,monospace; }}
  summary {{ cursor:pointer; }}
  table {{ border-spacing:0; border-collapse:collapse; display:block; width:max-content; max-width:100%; overflow:auto; }}
  td, th {{ padding:6px 13px; border:1px solid {border}; }}
  sub {{ font-size:75%; }}
</style></head>
<body><div class="wrap"><div class="side"><i></i><b></b><b></b><b></b></div><div class="box">
<div class="path">SammyKunimatsu / README.md</div>
{html}
</div></div></body></html>
"""

THEMES = {
    "dark": dict(scheme="dark", bg="#0d1117", fg="#e6edf3", border="#30363d",
                 muted="#7d8590", link="#4493f8", code="#6e768166"),
    "light": dict(scheme="light", bg="#ffffff", fg="#1f2328", border="#d0d7de",
                  muted="#656d76", link="#0969da", code="#afb8c133"),
}


def render_readme() -> str:
    readme = ROOT / "README.md"
    out = CACHE / "readme.html"
    if out.exists() and out.stat().st_mtime >= readme.stat().st_mtime:
        return out.read_text(encoding="utf-8")
    payload = json.dumps({"text": readme.read_text(encoding="utf-8"), "mode": "gfm"})
    res = subprocess.run(["gh", "api", "markdown", "--input", "-"],
                         input=payload.encode("utf-8"), capture_output=True, check=True)
    html = res.stdout.decode("utf-8")
    CACHE.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return html


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def end_headers(self):
        path = urlparse(self.path).path.lower()
        if path.endswith((".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif")):
            self.send_header("Content-Security-Policy", RAW_CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/preview":
            theme = THEMES["light" if "light" in url.query else "dark"]
            body = PAGE.format(html=render_readme(), **theme).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, fmt, *args):
        sys.stderr.write("%s\n" % (fmt % args))


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler) as srv:
        print(f"preview: http://127.0.0.1:{port}/preview", flush=True)
        srv.serve_forever()
