"""
chaos_lib.py — Shared utilities for CND 2026 Chaos Mesh experiments.

Responsibilities:
  • Fetch /stats from each pod via kubectl exec
  • Collect time-series snapshots across baseline / chaos / recovery phases
  • Compute per-interval deltas (rps, error-rate, latency)
  • Render a dark-themed 2×2 matplotlib chart (saved as PNG)
  • Print a rich terminal comparison table
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.gridspec as gridspec
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

# ── Constants ─────────────────────────────────────────────────────────────────
NAMESPACE = "cnd-demo"
SERVICES  = ["service-a", "service-b", "service-c"]

_PHASE_BG   = {"baseline": "#1b3a1f", "chaos": "#3a1b1b", "recovery": "#1b2a3a"}
_PHASE_LINE = {"baseline": "#4CAF50", "chaos": "#F44336", "recovery": "#42A5F5"}

console = Console()


# ── Data model ────────────────────────────────────────────────────────────────

@dataclass
class Snapshot:
    """Raw cumulative counters captured from /stats at one instant."""
    ts:       float
    service:  str
    sent:     int
    received: int
    errors:   int
    per_target: dict   # url -> {sent, errors, total_latency_ms}
    phase:    str      # baseline | chaos | recovery


@dataclass
class DataPoint:
    """Per-interval derived metrics (rates, not cumulative counts)."""
    ts:           float
    service:      str
    rps_sent:     float
    rps_received: float
    error_rate:   float          # 0.0 – 1.0
    latency_ms:   dict           # url -> float
    phase:        str


# ── kubectl helpers ───────────────────────────────────────────────────────────

def _run(cmd: list[str], timeout: int = 15) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _parse_yaml_resource(path: str) -> tuple[str, str] | None:
    """Extract (kind, metadata.name) from the first document in a YAML file."""
    kind = name = None
    with open(path) as f:
        for line in f:
            if kind is None:
                m = re.match(r'^kind:\s*(\S+)', line)
                if m:
                    kind = m.group(1)
            if name is None:
                m = re.match(r'^\s{2}name:\s*(\S+)', line)
                if m:
                    name = m.group(1)
            if kind and name:
                break
    return (kind, name) if kind and name else None


def _patch_remove_finalizers(kind: str, name: str):
    """Patch a Chaos Mesh resource to remove its finalizers so delete can complete."""
    subprocess.run(
        ["kubectl", "patch", "-n", NAMESPACE,
         f"{kind.lower()}/{name}",
         "--type=json", "-p", '[{"op":"remove","path":"/metadata/finalizers"}]'],
        capture_output=True, text=True, timeout=10,
    )


def fetch_stats(service: str) -> Optional[dict]:
    r = _run([
        "kubectl", "exec", "-n", NAMESPACE, f"deployment/{service}", "--",
        "python", "-c",
        "import urllib.request,json;"
        "print(json.dumps(json.load(urllib.request.urlopen('http://localhost:8080/stats'))))"
    ])
    if r.returncode == 0:
        try:
            return json.loads(r.stdout.strip())
        except json.JSONDecodeError:
            pass
    return None


def kubectl_apply(path: str):
    r = _run(["kubectl", "apply", "-f", path])
    if r.returncode != 0:
        console.print(f"[red]✗ kubectl apply failed:\n{r.stderr}[/red]")
        sys.exit(1)
    console.print(f"[green]✓ Applied[/green] {path}")


def kubectl_cleanup_stale(path: str):
    """Force-delete any leftover chaos resource before starting a fresh experiment."""
    ref = _parse_yaml_resource(path)
    if not ref:
        return
    kind, name = ref
    r = subprocess.run(
        ["kubectl", "get", "-n", NAMESPACE, f"{kind.lower()}/{name}"],
        capture_output=True, text=True, timeout=10,
    )
    if r.returncode != 0:
        return  # already gone
    console.print(f"[yellow]⚠  Stale resource {kind}/{name} found — force-removing...[/yellow]")
    _patch_remove_finalizers(kind, name)
    subprocess.run(
        ["kubectl", "delete", "-n", NAMESPACE, f"{kind.lower()}/{name}",
         "--ignore-not-found=true", "--wait=false"],
        capture_output=True, text=True, timeout=10,
    )
    time.sleep(3)
    console.print("[yellow]✓ Stale resource cleared[/yellow]")


def kubectl_delete(path: str):
    """Delete a chaos resource. Falls back to force-removing finalizers on timeout."""
    console.print("[yellow]⏳ Reverting chaos (waiting for finalizer, up to 45s)...[/yellow]")
    try:
        subprocess.run(
            ["kubectl", "delete", "-f", path, "--ignore-not-found=true"],
            capture_output=True, text=True, timeout=45,
        )
        console.print("[yellow]✓ Chaos resource removed[/yellow]")
    except subprocess.TimeoutExpired:
        console.print("[yellow]⚠  Finalizer hung — force-patching and removing...[/yellow]")
        ref = _parse_yaml_resource(path)
        if ref:
            _patch_remove_finalizers(*ref)
            subprocess.run(
                ["kubectl", "delete", "-f", path,
                 "--ignore-not-found=true", "--wait=false"],
                capture_output=True, text=True, timeout=10,
            )
        console.print("[yellow]✓ Force-removed[/yellow]")


# ── Snapshot / collection ─────────────────────────────────────────────────────

def _snapshot(phase: str, exclude: list[str] | None = None) -> list[Snapshot]:
    snaps = []
    for svc in SERVICES:
        if exclude and svc in exclude:
            continue
        d = fetch_stats(svc)
        if d:
            snaps.append(Snapshot(
                ts=time.time(), service=svc,
                sent=d["requests_sent"], received=d["requests_received"],
                errors=d["errors"], per_target=d.get("per_target", {}),
                phase=phase,
            ))
    return snaps


def collect_phase(phase: str, duration_s: int, interval_s: int = 5, exclude: list[str] | None = None) -> list[list[Snapshot]]:
    """Sample all services every interval_s for duration_s seconds."""
    ticks  = max(2, duration_s // interval_s)
    groups: list[list[Snapshot]] = []

    label_color = {"baseline": "green", "chaos": "red", "recovery": "blue"}[phase]
    console.print(f"\n[bold {label_color}]━━ Phase: {phase.upper()} ━━[/bold {label_color}] "
                  f"({duration_s}s, sample every {interval_s}s)")
    if exclude:
        console.print(f"  [dim]Skipping stats for: {', '.join(exclude)}[/dim]")

    for i in range(ticks):
        g = _snapshot(phase, exclude=exclude)
        groups.append(g)
        parts = "  ".join(
            f"[dim]{s.service}[/dim] sent=[cyan]{s.sent}[/cyan] err=[red]{s.errors}[/red]"
            for s in g
        )
        console.print(f"  t+{i*interval_s:3d}s  {parts}")
        if i < ticks - 1:
            time.sleep(interval_s)

    return groups


# ── Delta computation ─────────────────────────────────────────────────────────

def compute_datapoints(groups: list[list[Snapshot]]) -> list[DataPoint]:
    """Derive rate DataPoints from consecutive Snapshot groups."""
    points: list[DataPoint] = []

    def by_svc(g: list[Snapshot]) -> dict[str, Snapshot]:
        return {s.service: s for s in g}

    for i in range(1, len(groups)):
        prev_map = by_svc(groups[i - 1])
        curr_map = by_svc(groups[i])

        for svc in SERVICES:
            if svc not in prev_map or svc not in curr_map:
                continue
            p, c = prev_map[svc], curr_map[svc]
            dt = max(c.ts - p.ts, 0.1)

            d_sent = max(c.sent     - p.sent,     0)
            d_recv = max(c.received - p.received, 0)
            d_err  = max(c.errors   - p.errors,   0)

            # Per-target marginal latency
            lat: dict[str, float] = {}
            for url, cv in c.per_target.items():
                pv   = p.per_target.get(url, {})
                ds   = cv.get("sent", 0)            - pv.get("sent", 0)
                dl   = cv.get("total_latency_ms", 0) - pv.get("total_latency_ms", 0)
                lat[url] = (dl / ds) if ds > 0 else cv.get("avg_latency_ms", 0.0)

            points.append(DataPoint(
                ts=c.ts, service=svc,
                rps_sent=d_sent / dt,
                rps_received=d_recv / dt,
                error_rate=d_err / d_sent if d_sent > 0 else 0.0,
                latency_ms=lat,
                phase=c.phase,
            ))

    return points


# ── Chart generation ──────────────────────────────────────────────────────────

def _style_ax(ax, ylabel: str, title: str):
    ax.set_facecolor("#0d1117")
    ax.set_title(title, color="white", fontsize=11, pad=8)
    ax.set_ylabel(ylabel, color="#8b949e", fontsize=9)
    ax.set_xlabel("time (s)", color="#8b949e", fontsize=9)
    ax.tick_params(colors="#8b949e", labelsize=8)
    for spine in ax.spines.values():
        spine.set_edgecolor("#30363d")


def _shade_phases(ax, points: list[DataPoint], service: str, t0: float):
    """Add translucent phase-background bands."""
    svc_pts = [p for p in points if p.service == service]
    if not svc_pts:
        return
    cur, start = svc_pts[0].phase, svc_pts[0].ts
    for pt in svc_pts[1:]:
        if pt.phase != cur:
            ax.axvspan(start - t0, pt.ts - t0, alpha=0.18,
                       color=_PHASE_LINE[cur], zorder=0)
            cur, start = pt.phase, pt.ts
    ax.axvspan(start - t0, svc_pts[-1].ts - t0, alpha=0.18,
               color=_PHASE_LINE[cur], zorder=0)


def generate_chart(
    title:          str,
    points:         list[DataPoint],
    focus_service:  str,
    focus_target:   Optional[str],
    out_path:       Path,
):
    t0      = min(p.ts for p in points)
    svc_pts = [p for p in points if p.service == focus_service]
    xs      = [p.ts - t0 for p in svc_pts]

    fig = plt.figure(figsize=(15, 9), facecolor="#161b22")
    fig.suptitle(title, color="white", fontsize=15, fontweight="bold", y=0.99)
    gs  = gridspec.GridSpec(2, 2, figure=fig, hspace=0.48, wspace=0.38)

    ax_rps = fig.add_subplot(gs[0, 0])
    ax_err = fig.add_subplot(gs[0, 1])
    ax_lat = fig.add_subplot(gs[1, 0])
    ax_bar = fig.add_subplot(gs[1, 1])

    # ── RPS ──────────────────────────────────────────────────────────────────
    _style_ax(ax_rps, "req / s", f"{focus_service}  —  Throughput (sent)")
    _shade_phases(ax_rps, points, focus_service, t0)
    rps_y = [p.rps_sent for p in svc_pts]
    ax_rps.plot(xs, rps_y, color="#58a6ff", lw=2, zorder=3)
    ax_rps.fill_between(xs, rps_y, alpha=0.15, color="#58a6ff")
    ax_rps.set_ylim(bottom=0)

    # ── Error rate ────────────────────────────────────────────────────────────
    _style_ax(ax_err, "error rate (%)", f"{focus_service}  —  Error Rate")
    _shade_phases(ax_err, points, focus_service, t0)
    err_y = [p.error_rate * 100 for p in svc_pts]
    ax_err.plot(xs, err_y, color="#f85149", lw=2, zorder=3)
    ax_err.fill_between(xs, err_y, alpha=0.15, color="#f85149")
    ax_err.set_ylim(bottom=0)

    # ── Latency ───────────────────────────────────────────────────────────────
    _style_ax(ax_lat, "latency (ms)", f"{focus_service}  —  Avg Latency")
    _shade_phases(ax_lat, points, focus_service, t0)
    lat_colors = ["#ffa657", "#3fb950", "#bc8cff", "#39d353"]
    targets = [focus_target] if focus_target else sorted(
        {url for p in svc_pts for url in p.latency_ms}
    )
    for idx, url in enumerate(targets):
        lat_y = [p.latency_ms.get(url, 0.0) for p in svc_pts]
        short  = url.split("//")[1].split(".")[0] if "//" in url else url
        c      = lat_colors[idx % len(lat_colors)]
        ax_lat.plot(xs, lat_y, color=c, lw=2, label=short, zorder=3)
        ax_lat.fill_between(xs, lat_y, alpha=0.12, color=c)
    ax_lat.set_ylim(bottom=0)
    ax_lat.legend(facecolor="#161b22", labelcolor="white", fontsize=8,
                  framealpha=0.7, edgecolor="#30363d")

    # ── Phase comparison bar chart ────────────────────────────────────────────
    _style_ax(ax_bar, "avg value", "Phase Comparison")
    phases = ["baseline", "chaos", "recovery"]

    def phase_avg(ph: str, metric: str) -> float:
        pts = [p for p in svc_pts if p.phase == ph]
        if not pts:
            return 0.0
        if metric == "rps":
            return float(np.mean([p.rps_sent for p in pts]))
        if metric == "err":
            return float(np.mean([p.error_rate * 100 for p in pts]))
        if metric == "lat":
            lats = []
            for p in pts:
                if focus_target and focus_target in p.latency_ms:
                    lats.append(p.latency_ms[focus_target])
                elif p.latency_ms:
                    lats.append(float(np.mean(list(p.latency_ms.values()))))
            return float(np.mean(lats)) if lats else 0.0
        return 0.0

    x_   = np.arange(len(phases))
    w    = 0.24
    ax_bar.bar(x_ - w, [phase_avg(ph, "rps") for ph in phases], w,
               label="req/s",       color="#58a6ff", alpha=0.85)
    ax_bar.bar(x_,     [phase_avg(ph, "err") for ph in phases], w,
               label="error %",     color="#f85149", alpha=0.85)
    ax_bar.bar(x_ + w, [phase_avg(ph, "lat") for ph in phases], w,
               label="latency ms",  color="#ffa657", alpha=0.85)
    ax_bar.set_xticks(x_)
    ax_bar.set_xticklabels(phases, color="#8b949e", fontsize=9)
    ax_bar.legend(facecolor="#161b22", labelcolor="white", fontsize=8,
                  framealpha=0.7, edgecolor="#30363d")

    # Phase legend at bottom
    patches = [
        mpatches.Patch(color=_PHASE_LINE[ph], alpha=0.6, label=ph)
        for ph in ["baseline", "chaos", "recovery"]
    ]
    fig.legend(handles=patches, loc="lower center", ncol=3,
               facecolor="#161b22", labelcolor="white", fontsize=9,
               bbox_to_anchor=(0.5, 0.005), framealpha=0.8, edgecolor="#30363d")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close()
    console.print(f"\n[green]📊 Chart saved →[/green] [bold white]{out_path}[/bold white]")


# ── Terminal summary table ────────────────────────────────────────────────────

def print_summary_table(
    title:         str,
    points:        list[DataPoint],
    focus_service: str,
    focus_target:  Optional[str],
):
    phases = ["baseline", "chaos", "recovery"]
    ph_color = {"baseline": "green", "chaos": "red", "recovery": "blue"}

    table = Table(
        title=f"[bold magenta]{title}[/bold magenta]",
        box=box.ROUNDED, show_lines=True,
        header_style="bold white", border_style="dim cyan",
    )
    table.add_column("Metric", style="bold white", no_wrap=True, min_width=28)
    for ph in phases:
        table.add_column(ph.upper(), style=ph_color[ph], justify="right", min_width=12)

    def ph_pts(ph: str) -> list[DataPoint]:
        return [p for p in points if p.service == focus_service and p.phase == ph]

    def avg(vals: list[float]) -> str:
        return f"{np.mean(vals):.2f}" if vals else "—"

    # Throughput
    table.add_row(
        "Throughput  req/s (sent)",
        *[avg([p.rps_sent for p in ph_pts(ph)]) for ph in phases],
    )
    # Error rate
    table.add_row(
        "Error rate  (%)",
        *[avg([p.error_rate * 100 for p in ph_pts(ph)]) for ph in phases],
    )

    # Latency per target
    all_targets = {url for p in points if p.service == focus_service
                        for url in p.latency_ms}
    shown = [focus_target] if focus_target else sorted(all_targets)
    for url in shown:
        short = url.split("//")[1].split(".")[0] if "//" in url else url
        table.add_row(
            f"Latency → {short}  (ms)",
            *[avg([p.latency_ms[url] for p in ph_pts(ph) if url in p.latency_ms])
              for ph in phases],
        )

    console.print(table)


# ── Experiment runner helper ──────────────────────────────────────────────────

def run_experiment(
    name:                 str,
    title:                str,
    chaos_yaml:           str,
    focus_service:        str,
    focus_target:         Optional[str],
    baseline_s:           int = 30,
    chaos_s:              int = 60,
    recovery_s:           int = 30,
    interval_s:           int = 5,
    exclude_during_chaos: list[str] | None = None,  # services to skip polling during chaos
):
    results_dir = Path(__file__).parent / "results" / name
    results_dir.mkdir(parents=True, exist_ok=True)

    console.print(Panel(
        f"[bold white]{title}[/bold white]\n\n"
        f"  Chaos YAML : [dim]{chaos_yaml}[/dim]\n"
        f"  Focus      : [cyan]{focus_service}[/cyan]"
        + (f" → [yellow]{focus_target}[/yellow]" if focus_target else ""),
        title="[bold magenta]🔥 Chaos Experiment[/bold magenta]",
        border_style="magenta",
    ))

    # Ensure no leftover resource from a previous run
    kubectl_cleanup_stale(chaos_yaml)

    all_groups: list[list[Snapshot]] = []

    # ── Baseline ──────────────────────────────────────────────────────────────
    all_groups += collect_phase("baseline", baseline_s, interval_s)

    # ── Inject chaos ──────────────────────────────────────────────────────────
    console.print("\n[bold red]💥 Injecting chaos...[/bold red]")
    kubectl_apply(chaos_yaml)
    time.sleep(3)   # let the resource propagate
    all_groups += collect_phase("chaos", chaos_s, interval_s, exclude=exclude_during_chaos)

    # ── Remove chaos ──────────────────────────────────────────────────────────
    console.print("\n[bold yellow]🩹 Removing chaos — watching recovery...[/bold yellow]")
    kubectl_delete(chaos_yaml)
    time.sleep(3)
    all_groups += collect_phase("recovery", recovery_s, interval_s)

    # ── Analysis ──────────────────────────────────────────────────────────────
    points = compute_datapoints(all_groups)

    console.print("\n")
    print_summary_table(title, points, focus_service, focus_target)

    chart_path = results_dir / "chart.png"
    generate_chart(title, points, focus_service, focus_target, chart_path)

    console.print(Panel(
        f"[green]✓ Experiment complete[/green]\n\n"
        f"  Chart  : [bold]{chart_path}[/bold]\n"
        f"  Run [cyan]open {chart_path}[/cyan] to view",
        border_style="green",
    ))
    return points

