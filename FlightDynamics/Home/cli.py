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
from Home.Persistence import DEFAULT_DATABASE_PATH
from Home.security import ensure_private_directory

DEFAULT_ROUTE = "ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="基于 BADA 数据计算喷气式飞机轨迹")
    parser.add_argument("route", nargs="?", default=DEFAULT_ROUTE, help="飞行计划字符串")
    parser.add_argument("--aircraft", default="A320", help="ICAO 机型代码（默认：A320）")
    parser.add_argument("--flight-level", type=float, default=310.0, help="请求飞行高度层")
    parser.add_argument("--cruise-mach", type=float, default=0.78, help="巡航马赫数")
    parser.add_argument("--mass-kg", type=float, default=62000.0, help="起飞质量（千克）")
    parser.add_argument("--time-step", type=float, default=1.0, help="仿真时间步长（秒）")
    parser.add_argument(
        "--physics-mode",
        choices=("corrected", "legacy", "hybrid"),
        default="legacy",
        help="物理模型模式（默认：legacy）",
    )
    parser.add_argument(
        "--experimental-hybrid",
        action="store_true",
        help="显式启用实验 hybrid corrected 预检（不会回退到 legacy）",
    )
    parser.add_argument("--delta-isa-k", type=float, default=0.0, help="ISA 温差（K）")
    parser.add_argument(
        "--sea-level-pressure-pa", type=float, default=101325.0, help="参考海平面压力边界（Pa）"
    )
    parser.add_argument(
        "--atmosphere-profile-mode",
        choices=("standard_isa", "bada_isa_deviation", "hydrostatic_delta_isa"),
        default="bada_isa_deviation",
        help="大气压力剖面语义（默认：bada_isa_deviation）",
    )
    parser.add_argument(
        "--initial-altitude-m",
        type=float,
        default=None,
        help="inbound/overflight 初始海拔高度（米，必填）",
    )
    parser.add_argument(
        "--initial-speed-mps",
        type=float,
        default=None,
        help="inbound/overflight 初始真空速（米/秒，必填）",
    )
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
    parser.add_argument("--scenario", type=Path, default=None, help="Scenario v1/v2 JSON 文件")
    parser.add_argument(
        "--export",
        dest="exporters",
        action="append",
        default=None,
        help="导出格式，可重复指定（json/csv/geojson/kml/xlsx/parquet）",
    )
    parser.add_argument("--run-id", default=None, help="可恢复批任务使用的稳定运行 ID")
    parser.add_argument(
        "--database",
        type=Path,
        default=DEFAULT_DATABASE_PATH,
        help=f"SQLite 运行记录数据库（默认：{DEFAULT_DATABASE_PATH}）",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def run(args: argparse.Namespace) -> Path:
    output_dir = ensure_private_directory(
        args.output_dir, explicit=args.output_dir != DEFAULT_OUTPUT_DIRECTORY
    )
    os.environ[OUTPUT_DIRECTORY_ENV] = os.fspath(output_dir)

    # 保留旧 Namespace 契约；新增选项通过 getattr 读取以兼容现有调用方。
    from Home.Persistence import SQLiteRunRepository
    from Home.Scenarios import ScenarioRepository
    from Home.Simulation import (
        AtmosphereConfig,
        PhysicsConfig,
        SimulationRequest,
        SimulationRunner,
    )

    scenario_path = getattr(args, "scenario", None)
    if scenario_path:
        scenario = ScenarioRepository(scenario_path.parent).load(scenario_path)
        route, aircraft = scenario.route, scenario.aircraft
        flight_level, cruise_mach = scenario.flight_level, scenario.cruise_mach
        mass_kg, time_step = scenario.mass_kg, scenario.time_step_seconds
        initial_altitude, initial_speed = scenario.initial_altitude_m, scenario.initial_speed_mps
        exporters = tuple(getattr(args, "exporters", None) or scenario.exports)
        metadata = scenario.metadata
        vehicle_family, uas, seed = scenario.vehicle_family, scenario.uas, scenario.seed
        physics = scenario.physics
        data_selection = scenario.data
    else:
        route, aircraft = args.route, args.aircraft
        flight_level, cruise_mach = args.flight_level, args.cruise_mach
        mass_kg, time_step = args.mass_kg, args.time_step
        initial_altitude, initial_speed = args.initial_altitude_m, args.initial_speed_mps
        exporters = tuple(getattr(args, "exporters", None) or ("kml", "xlsx"))
        metadata = {}
        vehicle_family, uas, seed = "commercial", None, 0
        data_selection = None
        physics = PhysicsConfig(
            mode=getattr(args, "physics_mode", "legacy"),
            experimental_hybrid_enabled=getattr(args, "experimental_hybrid", False),
            atmosphere=AtmosphereConfig(
                delta_isa_kelvin=getattr(args, "delta_isa_k", 0.0),
                reference_sea_level_pressure_pascal=getattr(
                    args, "sea_level_pressure_pa", 101325.0
                ),
                pressure_profile_mode=getattr(
                    args, "atmosphere_profile_mode", "bada_isa_deviation"
                ),
            ),
        )
    database = getattr(args, "database", None)
    repository = SQLiteRunRepository(database) if database else None
    data_bundle = None
    if scenario_path and scenario.version == 2:
        from Home.Data import resolve_application_runtime_bundle

        data_bundle = resolve_application_runtime_bundle(data_selection)

    request = SimulationRequest(
        route=route,
        aircraft=aircraft,
        flight_level=flight_level,
        cruise_mach=cruise_mach,
        mass_kg=mass_kg,
        time_step_seconds=time_step,
        initial_altitude_m=initial_altitude,
        initial_speed_mps=initial_speed,
        bada_dir=args.bada_dir,
        output_root=output_dir,
        exporters=exporters,
        run_id=getattr(args, "run_id", None),
        vehicle_family=vehicle_family,
        uas=uas,
        seed=seed,
        physics=physics if vehicle_family == "commercial" else None,
        metadata={
            **dict(metadata),
            **({"dataSelectionDigest": data_bundle.digest} if data_bundle else {}),
        },
        data_bundle=data_bundle,
    )
    simulation_run = SimulationRunner(repository=repository).run(request)
    if not simulation_run.completed:
        reason = (
            simulation_run.result.terminationReason
            if simulation_run.result
            else simulation_run.error or "unknown reason"
        )
        raise SimulationIncompleteError(f"simulation did not complete: {reason}")
    return simulation_run.directory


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
