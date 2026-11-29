"""Command line. Ligne de commande.

    ahu-sim run       live simulation behind BACnet/IP and Modbus TCP
    ahu-sim dataset   labelled CSV dataset, as fast as the machine allows
    ahu-sim points    point list (CSV or BACnet EDE)
    ahu-sim faults    fault catalogue
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path

from . import __version__
from .faults import CATALOGUE
from .points import build_points
from .scenario import Scenario, load


def _scenario(args: argparse.Namespace) -> Scenario:
    sc = load(args.scenario) if args.scenario else Scenario()
    if getattr(args, "start", None):
        sc.start = datetime.fromisoformat(args.start)
    if getattr(args, "days", None):
        sc.days = args.days
    if getattr(args, "step", None):
        sc.step_s = args.step
    if getattr(args, "seed", None) is not None:
        sc.seed = args.seed
    return sc


async def _run(args: argparse.Namespace) -> None:
    from .servers import BacnetServer, serve_modbus

    sc = _scenario(args)
    sim = sc.simulator()
    points = build_points(len(sc.zones))
    tasks = []
    bacnet = None
    if args.modbus != "off":
        host, _, port = args.modbus.rpartition(":")
        tasks.append(asyncio.create_task(serve_modbus(sim, points, host or "0.0.0.0", int(port))))
        print(f"Modbus TCP  {host or '0.0.0.0'}:{port}  (float32, mot de poids fort en premier)")
    if args.bacnet != "off":
        bacnet = BacnetServer(sim, points, address=args.bacnet, instance=args.device_instance, lang=args.lang)
        print(f"BACnet/IP   {args.bacnet}  device {args.device_instance}")
    print(f"Simulation  départ {sim.time:%Y-%m-%d %H:%M}, accélération x{args.speed:g}")
    tick, n = 1.0, 0
    try:
        while True:
            await asyncio.sleep(tick)
            sim.step(tick * args.speed)
            if bacnet:
                bacnet.sync()
            n += 1
            if not args.quiet and n % 10 == 0:
                m = sim.measured
                zones = " ".join(f"{m[f'ZN{i + 1}_T']:.1f}" for i in range(len(sc.zones)))
                print(f"{sim.time:%a %Y-%m-%d %H:%M}  OAT {m['OAT']:5.1f}  SAT {m['SAT']:5.1f}  zones {zones}  "
                      f"ventilateur {'marche' if sim.state.fan_status else 'arrêt'}  défaut {sim.fault_label()}", flush=True)
    finally:
        for t in tasks:
            t.cancel()
        if bacnet:
            bacnet.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ahu-sim", description="Simulateur de CTA et de zones (BACnet/IP, Modbus TCP) avec défauts. "
                                 "AHU and zone simulator (BACnet/IP, Modbus TCP) with fault injection.")
    ap.add_argument("--version", action="version", version=f"ahu-sim {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="simulation en temps réel accéléré derrière BACnet/IP et Modbus TCP")
    r.add_argument("--scenario", help="fichier de scénario TOML")
    r.add_argument("--start", help="date de départ ISO, par exemple 2026-01-05T06:00")
    r.add_argument("--speed", type=float, default=60.0, help="secondes simulées par seconde réelle (60 par défaut)")
    r.add_argument("--modbus", default="0.0.0.0:5020", help="hôte:port Modbus TCP, ou off (0.0.0.0:5020 par défaut)")
    r.add_argument("--bacnet", default="host", help="adresse BACnet/IP au format bacpypes3 (host, 192.168.1.20/24, 127.0.0.1/8:47809) ou off")
    r.add_argument("--device-instance", type=int, default=599)
    r.add_argument("--lang", choices=["fr", "en"], default="fr", help="langue des descriptions BACnet")
    r.add_argument("--seed", type=int)
    r.add_argument("--quiet", action="store_true")

    d = sub.add_parser("dataset", help="jeu de données CSV étiqueté")
    d.add_argument("--scenario", help="fichier de scénario TOML")
    d.add_argument("--start")
    d.add_argument("--days", type=float)
    d.add_argument("--step", type=int, help="période d'échantillonnage en secondes")
    d.add_argument("--seed", type=int)
    d.add_argument("--truth", action="store_true", help="ajoute les valeurs vraies des capteurs que les défauts faussent")
    d.add_argument("--out", help="fichier de sortie (sortie standard par défaut)")

    p = sub.add_parser("points", help="liste des points")
    p.add_argument("--format", choices=["csv", "ede"], default="csv")
    p.add_argument("--lang", choices=["fr", "en"], default="fr")
    p.add_argument("--zones", type=int, default=3)
    p.add_argument("--device-instance", type=int, default=599)

    sub.add_parser("faults", help="catalogue des défauts")

    args = ap.parse_args(argv)
    if args.cmd == "run":
        try:
            asyncio.run(_run(args))
        except KeyboardInterrupt:
            pass
        return 0
    if args.cmd == "dataset":
        from .export import dataset

        sc = _scenario(args)
        if args.out:
            with Path(args.out).open("w", encoding="utf-8", newline="") as fh:
                n = dataset(sc, fh, truth=args.truth)
            print(f"{n} lignes écrites dans {args.out}", file=sys.stderr)
        else:
            dataset(sc, sys.stdout, truth=args.truth)
        return 0
    if args.cmd == "points":
        from .export import points_csv, points_ede

        out = points_ede(args.zones, args.device_instance, args.lang) if args.format == "ede" else points_csv(args.zones, args.lang)
        sys.stdout.write(out)
        return 0
    if args.cmd == "faults":
        for fid, (fr, en, params) in CATALOGUE.items():
            ps = ", ".join(f"{k}={v:g}" for k, v in params.items()) or "-"
            print(f"{fid:22} {fr} / {en}  [{ps}]")
        return 0
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
