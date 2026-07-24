"""Aircraft Trajectory Predictor 命令行入口。"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Sequence

from Home import __version__
from Home.BadaAircraftPerformance.BadaAircraftDatabaseFile import BADA_DIRECTORY_ENV
from Home.exceptions import SimulationIncompleteError, TrajectoryError
from Home.OutputFiles import DEFAULT_OUTPUT_DIRECTORY, OUTPUT_DIRECTORY_ENV

DEFAULT_ROUTE = "ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="基于 BADA 数据计算喷气式飞机轨迹")
    parser.add_argument("route", nargs="?", default=DEFAULT_ROUTE, help="飞行计划字符串")
    parser.add_argument("--aircraft", default="A320", help="ICAO 机型代码（默认：A320）")
    parser.add_argument("--flight-level", type=float, default=310.0, help="请求飞行高度层")
    parser.add_argument("--cruise-mach", type=float, default=0.78, help="巡航马赫数")
    parser.add_argument("--mass-kg", type=float, default=62000.0, help="起飞质量（千克）")
    parser.add_argument("--time-step", type=float, default=1.0, help="仿真时间步长（秒）")
    parser.add_argument("--initial-altitude-m", type=float, default=None,
                        help="inbound/overflight 初始海拔高度（米，必填）")
    parser.add_argument("--initial-speed-mps", type=float, default=None,
                        help="inbound/overflight 初始真空速（米/秒，必填）")
    parser.add_argument(
        "--bada-dir",
        type=Path,
        default=None,
        help=f"外置 BADA 数据目录（也可设置 {BADA_DIRECTORY_ENV}）",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIRECTORY,
        help=f"输出目录（默认：{DEFAULT_OUTPUT_DIRECTORY}）",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def run(args: argparse.Namespace) -> Path:
    output_dir = args.output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    os.environ[OUTPUT_DIRECTORY_ENV] = os.fspath(output_dir)

    # 延迟导入可让 --help/--version 在没有加载大型业务模块时立即工作。
    from Home.Guidance.FlightPathFile import FlightPath

    flight_path = FlightPath(
        route=args.route,
        aircraftICAOcode=args.aircraft,
        RequestedFlightLevel=args.flight_level,
        cruiseMach=args.cruise_mach,
        takeOffMassKilograms=args.mass_kg,
        bada_dir=args.bada_dir,
        initialAltitudeMeters=args.initial_altitude_m,
        initialTrueAirSpeedMetersSecond=args.initial_speed_mps,
    )
    result = flight_path.computeFlight(deltaTimeSeconds=args.time_step)
    if not result.completed:
        raise SimulationIncompleteError(
            f"simulation did not complete: {result.terminationReason or 'unknown reason'}")
    flight_path.createFlightOutputFiles()
    return output_dir


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        output_dir = run(args)
    except TrajectoryError as exception:
        print(f"轨迹计算失败：{exception}")
        return 2
    print(f"输出文件已写入：{output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
