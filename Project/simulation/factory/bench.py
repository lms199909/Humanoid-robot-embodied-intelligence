"""Local MuJoCo smoke validation for the factory scene.

Run from ``Project/``::

    python -m simulation.factory.bench --mode all --render

Modes
-----
static : teleport the Oli robot to every layout node and check heights, foot
         clearance, tilt and COM support (kinematic; no dynamics).
routes : validate the symbolic task graph and resolve every task route.
stand  : PD-hold the default pose for a few seconds (informational only — the
         PD hold is not a balance controller, so falling is expected).

Exit code is non-zero only if static / route checks fail (unless
``--strict-stand`` is given).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

_THIS = Path(__file__).resolve()
_PROJECT = _THIS.parents[2]
if str(_PROJECT) not in sys.path:
    sys.path.insert(0, str(_PROJECT))

from simulation.factory.layout import FactoryLayout  # noqa: E402
from simulation.factory.mujoco_backend import MuJoCoFactorySim  # noqa: E402
from simulation.factory.scenery import check_clearance, prims  # noqa: E402
from simulation.symbolic.tasks import DEFAULT_TASKS, plan_edges, resolve_route, validate_tasks  # noqa: E402


def _parse_nodes(layout: FactoryLayout, spec) -> list[str]:
    if not spec:
        return list(layout.nodes)
    if isinstance(spec, str):
        spec = [s.strip() for s in spec.split(",") if s.strip()]
    bad = [n for n in spec if n not in layout.nodes]
    if bad:
        raise SystemExit(f"unknown node(s): {bad}; valid: {list(layout.nodes)}")
    return list(spec)


def run_static(sim: MuJoCoFactorySim, nodes: list[str]) -> list[dict]:
    out = []
    for node in nodes:
        r = sim.static_check(node)
        r["ok"] = bool(
            abs(r["foot_clearance"]) <= 0.01
            and r["tilt_deg"] <= 2.0
            and abs(r["base_height_err"]) <= 1e-6
            and r["com_in_support"]
        )
        out.append(r)
    return out


def run_routes(layout: FactoryLayout) -> dict:
    clearance = check_clearance(layout, prims(layout))
    issues = validate_tasks(layout)
    tasks = []
    for task in DEFAULT_TASKS:
        edges = plan_edges(layout, task)
        route = resolve_route(layout, task)
        tasks.append({
            "name": task.name,
            "description": task.description,
            "edges": [list(e) for e in edges],
            "nodes": [n for _, n in route if n],
            "length_m": round(layout.route_length(route), 2),
            "objects": task.objects,
        })
    return {
        "clearance_violations": clearance,
        "issues": issues,
        "tasks": tasks,
        "ok": not clearance and not issues,
    }


def run_stand(sim: MuJoCoFactorySim, nodes: list[str], seconds: float) -> list[dict]:
    out = []
    for node in nodes:
        out.append(sim.stand_test(node, seconds=seconds))
    return out


def _render_views(sim: MuJoCoFactorySim, out_dir: Path) -> list[dict]:
    views = {
        "overview": (dict(lookat=(8.0, 8.0, 1.0), distance=24.0, azimuth=135.0, elevation=-35.0), "start"),
        "top_down": (dict(lookat=(8.0, 8.0, 0.5), distance=25.0, azimuth=90.0, elevation=-89.0), "start"),
        "stairs": (dict(lookat=(8.8, 4.0, 0.8), distance=9.0, azimuth=150.0, elevation=-25.0), "stairs_bottom"),
        "start": (dict(lookat=(3.0, 8.0, 0.9), distance=6.0, azimuth=150.0, elevation=-20.0), "start"),
        "platform": (dict(lookat=(12.5, 4.0, 1.4), distance=8.0, azimuth=150.0, elevation=-25.0), "platform"),
        "work_area": (dict(lookat=(7.0, 12.0, 0.9), distance=10.0, azimuth=200.0, elevation=-28.0), "workbench"),
    }
    results = []
    try:
        from PIL import Image  # noqa: F401
    except Exception as exc:  # pragma: no cover
        return [{"error": f"PIL not available: {exc}"}]
    for name, (cam, node) in views.items():
        try:
            sim.teleport_to(node)
            img = sim.render(**cam)
            path = out_dir / f"{name}.png"
            Image.fromarray(img).save(path)
            results.append({"view": name, "node": node, "path": str(path), "shape": list(img.shape)})
        except Exception as exc:
            results.append({"view": name, "node": node, "error": f"{type(exc).__name__}: {exc}"})
    return results


def _write_reports(out_dir: Path, report: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Factory MuJoCo validation", ""]
    lines.append(f"- layout: `{report['layout']}`")
    lines.append(f"- model: nu={report['model']['nu']}, nq={report['model']['nq']}, ngeom={report['model']['ngeom']}")
    lines.append("")
    if report.get("static") is not None:
        lines += ["## Static node check", "", "| node | base_z | foot clear | tilt° | contacts | COM in support | ok |",
                  "|---|---|---|---|---|---|---|"]
        for r in report["static"]:
            lines.append("| {node} | {base_z:.3f} | {foot_clearance:+.4f} | {tilt_deg:.2f} | {contacts} | {com_in_support} | {ok} |".format(
                base_z=r["base_xyz"][2], **r))
    if report.get("routes") is not None:
        lines += ["", "## Route check", "", f"- clearance violations: {report['routes']['clearance_violations']}",
                  f"- task issues: {report['routes']['issues']}", "",
                  "| task | nodes | length m |", "|---|---|---|"]
        for t in report["routes"]["tasks"]:
            lines.append(f"| {t['name']} | {' -> '.join(t['nodes'])} | {t['length_m']} |")
    if report.get("stand") is not None:
        lines += ["", "## PD hold (informational; not a balance controller)", "",
                  "| node | survived | fall t (s) | final z | final pitch° |",
                  "|---|---|---|---|---|"]
        for r in report["stand"]:
            lines.append(f"| {r['node']} | {r['survived']} | {r['fall_time_s']} | {r['final_base_z']:.3f} | {r['final_pitch_deg']:.1f} |")
    lines += ["", "## Notes", "", "- static/routes are the pass/fail gates; stand is informational.",
              "- Walking/climbing needs the trained DWAQ policy; this module does not port it yet."]
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--mode", choices=["static", "routes", "stand", "all"], default="static")
    p.add_argument("--nodes", nargs="*", default=None, help="layout nodes for static (default: all)")
    p.add_argument("--stand-nodes", nargs="*", default=["start"], help="nodes for the PD hold test")
    p.add_argument("--seconds", type=float, default=3.0)
    p.add_argument("--kp-scale", type=float, default=1.0, help="scale the Oli PD stiffness (validation only)")
    p.add_argument("--balance", nargs=2, type=float, default=(0.0, 0.0), metavar=("K", "D"),
                   help="ankle pitch balance feedback gains (0 0 = off)")
    p.add_argument("--no-props", action="store_true", help="skip visual-only workshop props")
    p.add_argument("--render", action="store_true", help="render a few screenshots (needs OpenGL)")
    p.add_argument("--out", default=str(_THIS.parent / "out"))
    p.add_argument("--dump-xml", action="store_true", help="write the generated MJCF next to the report")
    p.add_argument("--strict-stand", action="store_true", help="make stand failure a non-zero exit")
    args = p.parse_args(argv)

    layout = FactoryLayout()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    nodes = _parse_nodes(layout, args.nodes)

    sim = MuJoCoFactorySim(layout, include_props=not args.no_props)
    sim.kp_scale = args.kp_scale
    sim.ankle_balance = (float(args.balance[0]), float(args.balance[1]))
    if args.dump_xml:
        (out_dir / "factory_scene.xml").write_text(sim.xml, encoding="utf-8")

    report = {
        "layout": layout.describe(),
        "model": {"nu": int(sim.model.nu), "nq": int(sim.model.nq), "nv": int(sim.model.nv), "ngeom": int(sim.model.ngeom)},
        "static": None, "routes": None, "stand": None, "render": None,
    }
    ok = True
    if args.mode in ("static", "all"):
        report["static"] = run_static(sim, nodes)
        ok &= all(r["ok"] for r in report["static"])
        print("\n== static check ==")
        for r in report["static"]:
            print(f"  {r['node']:16s} z={r['base_xyz'][2]:.3f} foot={r['foot_clearance']:+.4f} "
                  f"tilt={r['tilt_deg']:.2f} ncon={r['contacts']} support={r['com_in_support']} ok={r['ok']}")
    if args.mode in ("routes", "all"):
        report["routes"] = run_routes(layout)
        ok &= report["routes"]["ok"]
        print("\n== routes ==")
        print(f"  clearance violations: {report['routes']['clearance_violations']}")
        print(f"  task issues: {report['routes']['issues']}")
        for t in report["routes"]["tasks"]:
            print(f"  {t['name']:18s} {' -> '.join(t['nodes'])}  ({t['length_m']} m)")
    if args.mode in ("stand", "all"):
        report["stand"] = run_stand(sim, _parse_nodes(layout, args.stand_nodes), args.seconds)
        print("\n== PD hold (informational) ==")
        for r in report["stand"]:
            print(f"  {r['node']:12s} survived={r['survived']} fall_t={r['fall_time_s']} "
                  f"final_z={r['final_base_z']:.3f} pitch={r['final_pitch_deg']:.1f}")
        if args.strict_stand and not all(r["survived"] for r in report["stand"]):
            ok = False
    if args.render:
        print("\n== render ==")
        report["render"] = _render_views(sim, out_dir)
        for r in report["render"]:
            print("  ", r)

    _write_reports(out_dir, report)
    print(f"\nreport: {out_dir / 'report.md'}  (json: {out_dir / 'report.json'})")
    sim.close()
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
