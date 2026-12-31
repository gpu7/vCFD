"""Static web/ case-study pages and the local preview script."""

from __future__ import annotations

import json
import re
import stat
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
SCRIPT = ROOT / "scripts" / "start-preview-web.sh"
GITHUB_REPO_PREFIXES = (
    "https://github.com/gpu7/vCFD/blob/master/",
    "https://github.com/gpu7/vCFD/tree/master/",
)
DELIVERABLE_TITLES = (
    "CFD Simulation Report (PDF)",
    "Quantitative Summary &amp; Profile Data (CSV)",
    "Publication-Ready ParaView Visuals (PNG)",
    "Mesh &amp; Convergence Proof",
    "Reproducible OpenFOAM Case &amp; Mesh Archive",
    "Handoff &amp; Walkthrough",
)
DISCLAIMER = (
    "vCFD provides CFD simulation and modeling services and does not "
    "provide licensed professional engineering (PE) design or stamping."
)
CASE_PAGES = (
    WEB / "cases" / "laminar-pipe-flow-case2" / "index.html",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "index.html",
    WEB / "cases" / "branching-airway-3d" / "index.html",
    WEB / "cases" / "inhaler-passage-3d" / "index.html",
    WEB / "cases" / "inhaler-passage-3d-pimple" / "index.html",
    WEB / "cases" / "laminar-elbow-90-3d" / "index.html",
)
TEMPLATE_PAGE = WEB / "cases" / "_template" / "index.html"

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
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "media" / "r2_residuals.svg",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "media" / "r3_residuals.svg",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "media" / "r3_profile.svg",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "media" / "r4_residuals.svg",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "media" / "r5_residuals.svg",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "media" / "r5_profile.svg",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "media" / "r6_residuals.svg",
    WEB / "cases" / "laminar-pipe-flow-case2-3d" / "media" / "r6_profile.svg",
    WEB / "cases" / "branching-airway-3d" / "index.html",
    WEB / "cases" / "branching-airway-3d" / "media" / "airway_geometry.png",
    WEB / "cases" / "branching-airway-3d" / "media" / "airway_velocity_slice.png",
    WEB / "cases" / "branching-airway-3d" / "media" / "airway_carina_vorticity.png",
    WEB / "cases" / "inhaler-passage-3d" / "index.html",
    WEB / "cases" / "inhaler-passage-3d" / "media" / "inhaler_geometry.png",
    WEB / "cases" / "inhaler-passage-3d" / "media" / "inhaler_velocity_slice.png",
    WEB / "cases" / "inhaler-passage-3d" / "media" / "inhaler_swirl.png",
    WEB / "cases" / "inhaler-passage-3d" / "media" / "c3_residual_and_pressure_history.png",
    WEB / "cases" / "inhaler-passage-3d-pimple" / "index.html",
    WEB / "cases" / "inhaler-passage-3d-pimple" / "media" / "pressure_history.png",
    WEB / "cases" / "laminar-elbow-90-3d" / "index.html",
    WEB / "cases" / "laminar-elbow-90-3d" / "media" / "mesh_overview.png",
    WEB / "cases" / "laminar-elbow-90-3d" / "media" / "velocity_slice.png",
    WEB / "cases" / "laminar-elbow-90-3d" / "media" / "pressure_slice.png",
    WEB / "cases" / "laminar-elbow-90-3d" / "media" / "residuals.svg",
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
        TEMPLATE_PAGE,
        WEB / "cases" / "laminar-pipe-flow-case2" / "index.html",
        WEB / "cases" / "laminar-pipe-flow-case2-3d" / "index.html",
        WEB / "cases" / "branching-airway-3d" / "index.html",
        WEB / "cases" / "inhaler-passage-3d" / "index.html",
        WEB / "cases" / "inhaler-passage-3d-pimple" / "index.html",
        WEB / "cases" / "laminar-elbow-90-3d" / "index.html",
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


def _github_repo_path(url: str) -> Path | None:
    for prefix in GITHUB_REPO_PREFIXES:
        if url.startswith(prefix):
            relative = unquote(urlparse(url).path[len(urlparse(prefix).path) :])
            return (ROOT / relative).resolve()
    return None


@pytest.mark.parametrize(
    "html_path",
    [
        WEB / "index.html",
        *CASE_PAGES,
    ],
)
def test_github_archive_links_exist_on_disk(html_path: Path) -> None:
    parser = _LinkParser()
    parser.feed(html_path.read_text(encoding="utf-8"))
    missing: list[str] = []
    for url in parser.urls:
        target = _github_repo_path(url)
        if target is None:
            continue
        if ROOT.resolve() not in target.parents and target != ROOT.resolve():
            missing.append(url)
            continue
        if not target.exists():
            missing.append(url)
    assert missing == []


@pytest.mark.parametrize("html_path", [*CASE_PAGES, TEMPLATE_PAGE])
def test_client_deliverables_section_and_disclaimer(html_path: Path) -> None:
    text = html_path.read_text(encoding="utf-8")
    collapsed = " ".join(text.split())
    assert 'id="deliverables"' in text
    assert "Client Deliverables Demonstrated" in text
    assert DISCLAIMER in collapsed
    for title in DELIVERABLE_TITLES:
        assert title in text
    remainder = collapsed.replace(DISCLAIMER, "")
    assert "PE-stamped" not in remainder
    assert "engineering design" not in remainder
    assert "professional engineering" not in remainder


def test_case2_deliverable_csv_links_match_archive() -> None:
    text = (WEB / "cases" / "laminar-pipe-flow-case2" / "index.html").read_text(
        encoding="utf-8"
    )
    archive = (
        ROOT
        / "cases"
        / "projects"
        / "laminar-pipe-flow-case2"
        / "results"
        / "2026-12-16_voice_run"
        / "analysis"
    )
    for name in (
        "outlet_profile.csv",
        "profile_x9.95_cells.csv",
        "residuals.csv",
    ):
        assert (archive / name).is_file()
        assert name in text
    assert "timing.csv" in text
    assert not (
        ROOT
        / "cases"
        / "projects"
        / "laminar-pipe-flow-case2"
        / "results"
        / "2026-12-16_voice_run"
        / "timing.csv"
    ).exists()


def test_case2_3d_deliverable_csv_links_match_archive() -> None:
    text = (WEB / "cases" / "laminar-pipe-flow-case2-3d" / "index.html").read_text(
        encoding="utf-8"
    )
    timing = (
        ROOT
        / "cases"
        / "projects"
        / "laminar-pipe-flow-case2-3d"
        / "results"
        / "2026-12-23_gpu_campaign"
        / "timing.csv"
    )
    assert timing.is_file()
    assert "timing.csv" in text
    project = ROOT / "cases" / "projects" / "laminar-pipe-flow-case2-3d"
    collapsed = " ".join(text.split())
    assert (
        "The earlier archives of this project (23 and 25 December 2026) do not include "
        "<code>outlet_profile.csv</code>, <code>profile_x9.95_cells.csv</code>, or "
        "<code>residuals.csv</code>. Newer runs can archive a per-run "
        "<code>analysis/residuals.csv</code> in their results folders."
    ) in collapsed
    for name in ("outlet_profile.csv", "profile_x9.95_cells.csv"):
        assert list(project.rglob(name)) == []
    for path in project.rglob("residuals.csv"):
        parts = path.relative_to(project).parts
        assert len(parts) == 4 and parts[0] == "results", path
        assert parts[2:] == ("analysis", "residuals.csv"), path
    results = project / "results"
    for run in ("2026-12-23_gpu_campaign", "2026-12-25_pipe3d_roundtrip3_gpu_v2"):
        assert (results / run).is_dir()
    for archive in results.iterdir():
        if archive.is_dir() and archive.name.startswith(("2026-12-23_", "2026-12-25_")):
            for name in (
                "outlet_profile.csv",
                "profile_x9.95_cells.csv",
                "residuals.csv",
            ):
                assert list(archive.rglob(name)) == [], archive


CASE2_3D_CAMPAIGN_RUNS = (
    "2026-12-30_r1_tight",
    "2026-12-30_r2_corrected",
    "2026-12-30_r3_coarse",
    "2026-12-30_r4_medium",
    "2026-12-30_r5_fine",
    "2026-12-30_r6_parabolic",
)
CASE2_3D_PAGE = WEB / "cases" / "laminar-pipe-flow-case2-3d" / "index.html"
CASE2_3D_RESULTS = (
    ROOT / "cases" / "projects" / "laminar-pipe-flow-case2-3d" / "results"
)


UNIFORM_INLET_RUNS = (
    "2026-12-30_r1_tight",
    "2026-12-30_r2_corrected",
    "2026-12-30_r3_coarse",
    "2026-12-30_r4_medium",
    "2026-12-30_r5_fine",
)
STALE_PAGE_PHRASES = (
    "circle rather than the chord",
    "mean of the absolute axis-Umax percent error",
    "The hydrodynamic entry length is about 0.05 Re D = 5 m.",
    "Campaign <code>mass_balance_rel</code> is null because inlet",
    "nNonOrthogonalCorrectors</code> is 1.",
)


def _campaign_rel_errors(run: str) -> tuple[float, float, float]:
    archive = CASE2_3D_RESULTS / run
    summary = archive / "validation_summary.json"
    if summary.is_file():
        data = json.loads(summary.read_text(encoding="utf-8"))
        umax = abs(float(data["u_max"]["rel_error"])) * 100.0
        dpdx = abs(float(data["dpdx"]["rel_error"])) * 100.0
        return umax, dpdx, max(umax, dpdx)
    text = (archive / "RESULTS.md").read_text(encoding="utf-8")
    umax_match = re.search(r"u_max_rel_error: `([^`]+)`", text)
    dpdx_match = re.search(r"delta_p_rel_error: `([^`]+)`", text)
    assert umax_match is not None and dpdx_match is not None, run
    umax = abs(float(umax_match.group(1))) * 100.0
    dpdx = abs(float(dpdx_match.group(1))) * 100.0
    return umax, dpdx, max(umax, dpdx)


class _RunCardParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.cards: list[dict[str, str]] = []
        self.variant_cards: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "article":
            return
        attr_map = {key: value for key, value in attrs if value}
        css_class = attr_map.get("class", "")
        if css_class == "run-card":
            self.cards.append(attr_map)
        elif "variant-card" in css_class.split():
            self.variant_cards.append(attr_map)


def test_case2_3d_campaign_cards_ranked_by_accuracy() -> None:
    text = CASE2_3D_PAGE.read_text(encoding="utf-8")
    collapsed = " ".join(text.split())
    assert 'id="campaign"' in text
    assert "Case Study #1 improvement campaign" in text
    assert "max(|Umax % error|, |dp/dx % error|)" in collapsed
    assert "Original December 2026 baseline results" in text
    assert "Older uneven 50k mesh" in text
    assert 'id="r6-variant"' in text
    assert "Parabolic-inlet variant on the R4 mesh" in text
    assert "about 0.5% more flow" in collapsed
    campaign_at = text.index('id="campaign"')
    meta_at = text.index('<div class="meta-strip">')
    ranked_at = text.index('id="ranked-runs"')
    variant_at = text.index('id="r6-variant"')
    setup_at = text.index('id="setup"')
    baseline_at = text.index('id="baseline"')
    assert meta_at < campaign_at < ranked_at < variant_at < baseline_at < setup_at
    for phrase in STALE_PAGE_PHRASES:
        assert phrase not in text

    parser = _RunCardParser()
    parser.feed(text)
    assert len(parser.cards) == 5
    assert len(parser.variant_cards) == 1
    assert parser.variant_cards[0]["data-run"] == "r6_parabolic"
    ranks = [int(card["data-rank"]) for card in parser.cards]
    assert ranks == [1, 2, 3, 4, 5]
    assert "#1 most accurate" in text
    assert "#5 least accurate" in text
    r1_at = text.index('id="run-r1"')
    r2_at = text.index('id="run-r2"')
    assert "Older uneven 50k mesh" in text[r1_at : r1_at + 400]
    assert "Older uneven 50k mesh" in text[r2_at : r2_at + 400]

    scored = []
    for run in CASE2_3D_CAMPAIGN_RUNS:
        umax, dpdx, worst = _campaign_rel_errors(run)
        scored.append((worst, run, umax, dpdx))
        folder = (
            "https://github.com/gpu7/vCFD/tree/master/cases/projects/"
            f"laminar-pipe-flow-case2-3d/results/{run}"
        )
        assert folder in text
        archive = CASE2_3D_RESULTS / run
        assert archive.is_dir()
        run_id = "r" + run.split("_r", 1)[1].split("_", 1)[0]
        for figure in ("residuals.svg", "profile.svg"):
            source = archive / "analysis" / figure
            if source.is_file():
                copied = (
                    WEB
                    / "cases"
                    / "laminar-pipe-flow-case2-3d"
                    / "media"
                    / f"{run_id}_{figure}"
                )
                assert copied.is_file()
                assert copied.read_bytes() == source.read_bytes()
                assert f"media/{run_id}_{figure}" in text

    expected = [
        run
        for _, run, _, _ in sorted(
            (item for item in scored if item[1] in UNIFORM_INLET_RUNS),
            key=lambda item: item[0],
        )
    ]
    page_runs = []
    for card in parser.cards:
        label = card["data-run"]
        match = [run for run in UNIFORM_INLET_RUNS if run.endswith(label)]
        assert len(match) == 1, label
        page_runs.append(match[0])
        worst = float(card["data-worst-error"])
        expected_worst = next(item[0] for item in scored if item[1] == match[0])
        assert worst == pytest.approx(expected_worst, rel=0, abs=1e-9)
    assert page_runs == expected
    worst_errors = [float(card["data-worst-error"]) for card in parser.cards]
    assert worst_errors == sorted(worst_errors)
    assert worst_errors[0] < worst_errors[-1]
    assert "30 December 2026 campaign runs report relative mass-balance error 0" in collapsed
    assert "Durst et al. 2005" in text
    assert "superseded by the" in collapsed
    assert "measured off-axis" in collapsed


def test_pimple_page_uses_archived_pressure_files() -> None:
    text = (WEB / "cases" / "inhaler-passage-3d-pimple" / "index.html").read_text(
        encoding="utf-8"
    )
    archive = (
        ROOT
        / "cases"
        / "projects"
        / "inhaler-passage-3d-pimple"
        / "results"
        / "2026-12-28_gpu_pimple_0p4s"
    )
    assert "Case Study #3b" in text
    assert "Idealized, illustrative geometry — not a specific commercial device." in text
    assert (archive / "log.checkMesh").is_file()
    assert "log.checkMesh" in text
    assert "117,756" in text
    for name in ("inletLeftP", "inletRightP", "outletP"):
        dat = archive / "postProcessing" / name / "0" / "surfaceFieldValue.dat"
        assert dat.is_file()
        assert name in text
    steady = (
        ROOT
        / "cases"
        / "projects"
        / "inhaler-passage-3d"
        / "results"
        / "2026-12-23_gpu_campaign"
        / "c3_pressure_history_to_iter2000.csv"
    )
    assert steady.is_file()
    assert "c3_pressure_history_to_iter2000.csv" in text
    gallery = (WEB / "index.html").read_text(encoding="utf-8")
    assert "cases/inhaler-passage-3d-pimple/" in gallery
    readme = (
        ROOT / "cases" / "projects" / "inhaler-passage-3d-pimple" / "README.md"
    ).read_text(encoding="utf-8")
    assert "Case Study #3b" in readme
    assert "No solved results are committed" not in readme


def test_elbow_page_uses_archived_gpu_files() -> None:
    text = (WEB / "cases" / "laminar-elbow-90-3d" / "index.html").read_text(
        encoding="utf-8"
    )
    archive = (
        ROOT
        / "cases"
        / "projects"
        / "laminar-elbow-90-3d"
        / "results"
        / "2026-12-31_gpu_run"
    )
    collapsed = " ".join(text.split())
    assert "Case Study #4" in text
    assert "Independent demo geometry" in text
    assert "Re_D = 100" in text or "Re<sub>D</sub> = 100" in text
    assert "59.13" in text
    assert "732,602" in text
    assert "9725.30617" in text
    assert "13.8039" in text
    assert "Dean, W. R., 1927" in text
    assert "McMaster" not in text
    assert (archive / "renders" / "velocity_slice.png").is_file()
    assert (archive / "analysis" / "residuals.csv").is_file()
    assert "residuals.csv" in text
    assert "continuity.csv" in text
    assert "validation_summary.json" in text
    gallery = (WEB / "index.html").read_text(encoding="utf-8")
    assert "cases/laminar-elbow-90-3d/" in gallery
    assert "independent demo" in collapsed.lower()


def test_airway_page_uses_archived_campaign_files() -> None:
    text = (WEB / "cases" / "branching-airway-3d" / "index.html").read_text(
        encoding="utf-8"
    )
    archive = (
        ROOT
        / "cases"
        / "projects"
        / "branching-airway-3d"
        / "results"
        / "2026-12-23_gpu_campaign"
    )
    assert "Case Study #2" in text
    assert "Idealized, illustrative geometry — not patient-specific clinical data." in text
    assert "mesh-dependent" in text
    assert "1.2 kg/m³" in text
    assert (archive / "RESULTS.md").is_file()
    assert (archive / "timing.csv").is_file()
    assert "timing.csv" in text
    for name in (
        "airway_geometry.png",
        "airway_velocity_slice.png",
        "airway_carina_vorticity.png",
    ):
        assert (archive / name).is_file()
        assert name in text
        assert (WEB / "cases" / "branching-airway-3d" / "media" / name).is_file()
    gallery = (WEB / "index.html").read_text(encoding="utf-8")
    assert "cases/branching-airway-3d/" in gallery
    assert "Case Study #2" in gallery
    readme = (ROOT / "cases" / "projects" / "branching-airway-3d" / "README.md").read_text(
        encoding="utf-8"
    )
    assert "Case Study #2" in readme


def test_inhaler_steady_page_uses_archived_campaign_files() -> None:
    text = (WEB / "cases" / "inhaler-passage-3d" / "index.html").read_text(
        encoding="utf-8"
    )
    archive = (
        ROOT
        / "cases"
        / "projects"
        / "inhaler-passage-3d"
        / "results"
        / "2026-12-23_gpu_campaign"
    )
    assert "Case Study #3" in text
    assert "Idealized, illustrative geometry — not a specific commercial device." in text
    assert "did not converge" in text
    assert "1.2 kg/m³" in text
    assert "../inhaler-passage-3d-pimple/" in text
    assert (archive / "RESULTS.md").is_file()
    assert (archive / "run.json").is_file()
    for name in (
        "c3_residuals_to_iter1314.csv",
        "c3_pressure_history_to_iter2000.csv",
        "inhaler_geometry.png",
        "inhaler_velocity_slice.png",
        "inhaler_swirl.png",
        "c3_residual_and_pressure_history.png",
    ):
        assert (archive / name).is_file()
        assert name in text
    for name in (
        "inhaler_geometry.png",
        "inhaler_velocity_slice.png",
        "inhaler_swirl.png",
        "c3_residual_and_pressure_history.png",
    ):
        assert (WEB / "cases" / "inhaler-passage-3d" / "media" / name).is_file()
    gallery = (WEB / "index.html").read_text(encoding="utf-8")
    assert "cases/inhaler-passage-3d/" in gallery
    assert "Case Study #3" in gallery
    pimple = (WEB / "cases" / "inhaler-passage-3d-pimple" / "index.html").read_text(
        encoding="utf-8"
    )
    assert "../inhaler-passage-3d/" in pimple
    readme = (ROOT / "cases" / "projects" / "inhaler-passage-3d" / "README.md").read_text(
        encoding="utf-8"
    )
    assert "Case Study #3" in readme
    assert "did not converge" in readme or "without converging" in readme


def test_preview_script_lists_case_study_urls() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    for path in (
        "/cases/laminar-pipe-flow-case2/",
        "/cases/laminar-pipe-flow-case2-3d/",
        "/cases/branching-airway-3d/",
        "/cases/inhaler-passage-3d/",
        "/cases/inhaler-passage-3d-pimple/",
    ):
        assert path in text


def test_meta_strip_stays_stacked() -> None:
    css = (WEB / "assets" / "style.css").read_text(encoding="utf-8")
    assert "flex-direction: column;" in css
    for html_path in CASE_PAGES:
        text = html_path.read_text(encoding="utf-8")
        assert '<div class="meta-strip">' in text
