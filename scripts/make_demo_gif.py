"""Record outputs/maps/demo.gif: an MCP client calls the tools on the synthetic sample.

Every line shown in the animation is taken from the structured result the server
returns; nothing is typed by hand. Run after scripts/make_sample_data.py.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

import anyio
from matplotlib import font_manager
from mcp import Client
from PIL import Image, ImageDraw, ImageFont

from carbon_geo_mcp.server import mcp

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / "data" / "sample"
OUT = ROOT / "outputs" / "maps" / "demo.gif"

W, H = 960, 540
BG, PANEL, TEXT, MUTED = "#0f1720", "#16212c", "#e6edf3", "#8b98a5"
CALL, OK, WARN = "#7cc4fa", "#5fd38d", "#f5b453"
MONO = font_manager.findfont("DejaVu Sans Mono")
SANS = font_manager.findfont("DejaVu Sans")


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


async def run_tools() -> dict:
    strata, plots = str(S / "project_strata.gpkg"), str(S / "plots.gpkg")
    calls = {
        "plan_crs": {"paths": [strata, plots]},
        "compare_declared_area": {
            "path": strata, "declared_ha": {"total": 8000, "dense_forest": 4800, "open_forest": 2800},
            "stratum_field": "stratum", "tolerance_pct": 1.0,
        },
        "plots_in_strata": {
            "plots_path": plots, "strata_path": strata, "stratum_field": "stratum",
            "plot_stratum_field": "stratum", "plot_id_field": "plot_id", "edge_distance_m": 50,
        },
        "check_overlap": {"path_a": strata, "path_b": str(S / "protected_area.gpkg")},
        "forest_loss_in_area": {
            "aoi_path": strata, "lossyear_raster": str(S / "lossyear_sample.tif"),
            "start_year": 2015, "end_year": 2024,
        },
        "create_map": {
            "layers": [
                {"path": strata, "category_field": "stratum", "label": "Strata"},
                {"path": str(S / "protected_area.gpkg"), "label": "Protected area"},
                {"path": plots, "label": "Plots"},
            ],
            "title": "Strata, plots and protected area",
        },
    }
    out = {}
    async with Client(mcp) as client:
        for name, args in calls.items():
            res = await client.call_tool(name, args)
            if name == "create_map":
                img = next(c for c in res.content if getattr(c, "mime_type", None) == "image/png")
                out[name] = Image.open(io.BytesIO(base64.b64decode(img.data))).convert("RGB")
            else:
                out[name] = res.structured_content
    return out


def card(step: int, total: int, call: str, lines: list[tuple[str, str]], show_result: bool) -> Image.Image:
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 44], fill=PANEL)
    d.text((20, 12), "MCP client  >  carbon-geo-mcp", font=font(SANS, 17), fill=TEXT)
    d.text((W - 20, 13), f"{step}/{total}", font=font(SANS, 15), fill=MUTED, anchor="ra")
    d.text((28, 70), "call", font=font(SANS, 14), fill=MUTED)
    d.text((28, 92), call, font=font(MONO, 17), fill=CALL)
    if show_result:
        d.text((28, 150), "result", font=font(SANS, 14), fill=MUTED)
        y = 176
        for text, colour in lines:
            d.text((28, y), text, font=font(MONO, 17), fill=colour)
            y += 30
    d.text((28, H - 32), "Synthetic sample data (fictional project, Paraguayan Chaco)",
           font=font(SANS, 13), fill=MUTED)
    return im


def build_frames(r: dict) -> list[tuple[Image.Image, int]]:
    p = r["plan_crs"]["proposal"]
    crs_lines = [(f"{l['file']}: {l['crs']} ({l['units']}), UTM zone {l['utm_zones'][0]}", TEXT)
                 for l in r["plan_crs"]["layers"]]
    crs_lines += [
        ("areas      -> local Lambert Azimuthal Equal Area", OK),
        (f"distances  -> {p['distances']['crs']}", OK),
        (f"UTM area distortion at the edge: {p['utm_area_distortion_at_edge_pct']} %", TEXT),
    ]
    cmp_lines = []
    for c in r["compare_declared_area"]["comparison"]:
        colour = OK if c["status"] == "within tolerance" else WARN
        cmp_lines.append((f"{c['item']:<13} declared {c['declared_ha']:>7,.0f}  calculated {c['calculated_ha']:>8,.1f}"
                          f"  {c['difference_pct']:+.2f} %  {c['status']}", colour))
    cmp_lines.append((f"overlap between strata: {r['compare_declared_area']['overlap_between_strata_ha']:.0f} ha", WARN))
    q = r["plots_in_strata"]
    plot_lines = [
        (f"plots: {q['plots_total']}  inside: {q['plots_inside']}  outside: {q['plots_outside']}", TEXT),
        *[(f"outside strata: {o['plot']} at {o['distance_to_strata_m']:.0f} m", WARN) for o in q["outside"]],
        *[(f"wrong stratum: {m['plot']} declared {m['declared_stratum']}, falls in {m['spatial_stratum'][0]}", WARN)
          for m in q["stratum_mismatches"]],
        *[(f"near boundary: {n['plot']} at {n['distance_to_boundary_m']:.0f} m", WARN) for n in q["plots_near_boundary"]],
        (f"duplicated coordinates: {', '.join(q['duplicate_coordinates'])}", WARN),
        (f"distances in {q['crs_used']}", MUTED),
    ]
    o = r["check_overlap"]
    ov_lines = [
        (f"overlap: {o['overlap_ha']:.0f} ha", WARN),
        (f"{o['overlap_pct_of_a']:.1f} % of the project, {o['overlap_pct_of_b']:.1f} % of the protected area", TEXT),
        ("measured in a local equal-area projection", MUTED),
    ]
    f = r["forest_loss_in_area"]
    peak = max(f["loss_by_year"], key=lambda x: x["loss_ha"])
    loss_lines = [
        (f"loss {f['period']}: {f['total_loss_ha']:.0f} ha ({f['loss_pct_of_aoi']:.1f} % of the project)", WARN),
        (f"highest year: {peak['year']} with {peak['loss_ha']:.0f} ha", TEXT),
        (f"raster coverage of the area: {f['raster_coverage_pct']:.0f} %", OK),
        (f"pixel areas: {f['pixel_area_method']}", MUTED),
    ]
    steps = [
        ("plan_crs([project_strata.gpkg, plots.gpkg])", crs_lines),
        ("compare_declared_area(project_strata.gpkg, total=8000, tolerance=1 %)", cmp_lines),
        ("plots_in_strata(plots.gpkg, project_strata.gpkg, edge=50 m)", plot_lines),
        ("check_overlap(project_strata.gpkg, protected_area.gpkg)", ov_lines),
        ("forest_loss_in_area(project_strata.gpkg, lossyear_sample.tif, 2015-2024)", loss_lines),
    ]
    total = len(steps) + 1
    frames = []
    for i, (call, lines) in enumerate(steps, start=1):
        frames.append((card(i, total, call, lines, False), 500))
        frames.append((card(i, total, call, lines, True), 1900))
    m = card(total, total, "create_map(strata, protected area, plots)", [], False)
    mp = r["create_map"]
    mp.thumbnail((W - 56, H - 190))
    m.paste(mp, ((W - mp.width) // 2, 140))
    frames.append((m, 3000))
    return frames


def main() -> None:
    results = anyio.run(run_tools)
    frames = build_frames(results)
    images = [f.convert("P", palette=Image.ADAPTIVE, colors=128) for f, _ in frames]
    images[0].save(OUT, save_all=True, append_images=images[1:], duration=[d for _, d in frames],
                   loop=0, optimize=True)
    print(f"{OUT} ({OUT.stat().st_size / 1e6:.2f} MB, {len(frames)} frames)")


if __name__ == "__main__":
    main()
