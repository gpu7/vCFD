"""Static web/ case-study pages and the local preview script."""

from __future__ import annotations

import stat
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
SCRIPT = ROOT / "scripts" / "preview_web.sh"

REQUIRED = [
    WEB / "assets" / "style.css",
    WEB / "index.html",
    WEB / "README.md",
    WEB / "cases" / "_template" / "index.html",
    WEB / "cases" / "_template" / "media" / ".gitkeep",
    WEB / "cases" / "laminar-pipe-flow-case2" / "index.html",
    WEB / "cases" / "laminar-pipe-flow-case2" / "media" / "outlet_profile.svg",
    WEB / "cases" / "laminar-pipe-flow-case2" / "media" / "residuals.svg",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "index.html",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "media" / "axial_ux.png",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "media" / "outlet_ux.png",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "media" / "timing.svg",
    SCRIPT,
]


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.urls: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {key: value for key, value in attrs if value}
        for key in ("href", "src"):
            value = attr_map.get(key)
            if value:
                self.urls.append(value)


def _is_local_relative(url: str) -> bool:
    if not url or url.startswith("#"):
        return False
    parsed = urlparse(url)
    if parsed.scheme or parsed.netloc or url.startswith("//"):
        return False
    return True


def _resolve_under_web(html_file: Path, url: str) -> Path:
    parsed = urlparse(url)
    relative = unquote(parsed.path)
    target = (html_file.parent / relative).resolve()
    web_root = WEB.resolve()
    if target != web_root and web_root not in target.parents:
        raise AssertionError(f"{html_file.name}: {url} resolves outside web/: {target}")
    if target.is_dir():
        index = target / "index.html"
        if index.is_file():
            return index
    return target


def test_required_web_files_exist() -> None:
    missing = [str(path.relative_to(ROOT)) for path in REQUIRED if not path.exists()]
    assert missing == []


def test_preview_script_is_executable_and_parses() -> None:
    mode = SCRIPT.stat().st_mode
    assert mode & stat.S_IXUSR
    result = subprocess.run(
        ["bash", "-n", str(SCRIPT)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "html_path",
    [
        WEB / "index.html",
        WEB / "cases" / "laminar-pipe-flow-case2" / "index.html",
        WEB / "cases" / "laminar-pipe-flow-case2-3d" / "index.html",
    ],
)
def test_local_relative_links_resolve(html_path: Path) -> None:
    parser = _LinkParser()
    parser.feed(html_path.read_text(encoding="utf-8"))
    unresolved: list[str] = []
    for url in parser.urls:
        if not _is_local_relative(url):
            continue
        target = _resolve_under_web(html_path, url)
        if not target.exists():
            unresolved.append(url)
    assert unresolved == []
