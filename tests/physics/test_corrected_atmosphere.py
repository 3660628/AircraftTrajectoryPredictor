import math

import pytest
from Home.Environment.AtmosphereModel import (
    MAX_GEOMETRIC_ALTITUDE_M,
    MAX_GEOPOTENTIAL_ALTITUDE_M,
    MIN_GEOPOTENTIAL_ALTITUDE_M,
    AtmosphereDomainError,
    AtmosphereModel,
    AtmosphereProfileMode,
    cas_to_mach,
    cas_to_tas,
    geometric_to_geopotential,
    geopotential_to_geometric,
    mach_to_cas,
    mach_to_tas,
    pressure_altitude_from_pressure,
    pressure_from_pressure_altitude,
    tas_to_cas,
    tas_to_mach,
)


def test_standard_sea_level_values():
    state = AtmosphereModel().state_at(0.0)
    assert state.geopotential_altitude_m == 0.0
    assert state.pressure_altitude_geopotential_m == pytest.approx(0.0, abs=1e-10)
    assert state.temperature_k == pytest.approx(288.15, abs=1e-10)
    assert state.pressure_pa == pytest.approx(101_325.0, abs=1e-8)
    assert state.density_kg_m3 == pytest.approx(1.225000018, rel=2e-8)
    assert state.speed_of_sound_mps == pytest.approx(340.293988, rel=2e-8)
    assert (state.theta, state.delta, state.sigma) == pytest.approx((1.0, 1.0, 1.0))
    assert state.layer == "troposphere"


def test_isa_values_at_11_km_geopotential():
    geometric = geopotential_to_geometric(11_000.0)
    state = AtmosphereModel().state_at(geometric)
    assert state.geopotential_altitude_m == pytest.approx(11_000.0, abs=1e-9)
    assert state.temperature_k == pytest.approx(216.65, abs=1e-8)
    assert state.pressure_pa == pytest.approx(22_632.04, abs=0.05)
    assert state.density_kg_m3 == pytest.approx(0.363918, rel=2e-5)
    assert state.layer == "tropopause"


@pytest.mark.parametrize("boundary", [11_000.0, 20_000.0, 32_000.0, 47_000.0, 51_000.0, 71_000.0])
def test_layer_boundaries_are_continuous(boundary):
    model = AtmosphereModel()
    below = model.state_at(geopotential_to_geometric(boundary - 1e-3))
    above = model.state_at(geopotential_to_geometric(boundary + 1e-3))
    assert below.isa_temperature_k == pytest.approx(above.isa_temperature_k, abs=2e-5)
    assert below.pressure_pa == pytest.approx(above.pressure_pa, rel=4e-7)


@pytest.mark.parametrize(
    "geometric", [-2_000.0, 0.0, 11_019.0678, 50_000.0, MAX_GEOMETRIC_ALTITUDE_M]
)
def test_geometric_geopotential_roundtrip(geometric):
    geopotential = geometric_to_geopotential(geometric)
    assert geopotential_to_geometric(geopotential) == pytest.approx(geometric, abs=2e-9)


@pytest.mark.parametrize("altitude", [-2_000.0, 0.0, 11_000.0, 20_000.0, 50_000.0, 84_000.0])
def test_pressure_altitude_roundtrip(altitude):
    pressure = pressure_from_pressure_altitude(altitude)
    assert pressure_altitude_from_pressure(pressure) == pytest.approx(altitude, abs=2e-8)


def test_bada_operational_delta_isa_changes_temperature_density_and_sound_not_pressure():
    cold = AtmosphereModel(delta_isa_k=-15.0).state_at(8_000.0)
    standard = AtmosphereModel().state_at(8_000.0)
    hot = AtmosphereModel(delta_isa_k=15.0).state_at(8_000.0)
    assert cold.pressure_pa == standard.pressure_pa == hot.pressure_pa
    assert cold.temperature_k < standard.temperature_k < hot.temperature_k
    assert cold.density_kg_m3 > standard.density_kg_m3 > hot.density_kg_m3
    assert cold.speed_of_sound_mps < standard.speed_of_sound_mps < hot.speed_of_sound_mps
    assert cold.pressure_altitude_geopotential_m == pytest.approx(
        hot.pressure_altitude_geopotential_m
    )
    assert cold.pressure_profile_mode is AtmosphereProfileMode.BADA_ISA_DEVIATION
    assert not cold.hydrostatic_consistent
    assert standard.hydrostatic_consistent


def test_higher_qnh_raises_pressure_and_lowers_pressure_altitude():
    low = AtmosphereModel(reference_sea_level_pressure_pa=98_000.0).state_at(2_000.0)
    standard = AtmosphereModel().state_at(2_000.0)
    high = AtmosphereModel(reference_sea_level_pressure_pa=104_000.0).state_at(2_000.0)
    assert low.pressure_pa < standard.pressure_pa < high.pressure_pa
    assert low.pressure_altitude_m > standard.pressure_altitude_m > high.pressure_altitude_m
    assert not low.pressure_altitude_extrapolated
    assert not standard.pressure_altitude_extrapolated
    assert not high.pressure_altitude_extrapolated


@pytest.mark.parametrize("geometric,mach", [(0.0, 0.0), (3_000.0, 0.3), (11_000.0, 0.78), (20_000.0, 0.85)])
def test_cas_tas_mach_roundtrips(geometric, mach):
    state = AtmosphereModel(delta_isa_k=10.0).state_at(geometric)
    tas = mach_to_tas(mach, state)
    cas = mach_to_cas(mach, state.pressure_pa)
    assert tas_to_mach(tas, state) == pytest.approx(mach, abs=2e-14)
    assert cas_to_mach(cas, state.pressure_pa) == pytest.approx(mach, abs=2e-14)
    assert tas_to_cas(tas, state) == pytest.approx(cas, rel=2e-14, abs=2e-12)
    assert cas_to_tas(cas, state) == pytest.approx(tas, rel=2e-14, abs=2e-12)


@pytest.mark.parametrize("altitude", [-2_000.001, MAX_GEOMETRIC_ALTITUDE_M + 0.001, math.inf, -math.inf, math.nan])
def test_altitude_domain_rejects_out_of_range_and_non_finite(altitude):
    with pytest.raises(AtmosphereDomainError):
        AtmosphereModel().state_at(altitude)


@pytest.mark.parametrize("bad", [math.inf, -math.inf, math.nan, "bad", None])
def test_non_finite_or_non_numeric_inputs_are_rejected(bad):
    state = AtmosphereModel().state_at(0.0)
    for function, args in (
        (pressure_altitude_from_pressure, (bad,)),
        (tas_to_mach, (bad, state)),
        (mach_to_cas, (bad, state.pressure_pa)),
    ):
        with pytest.raises(AtmosphereDomainError):
            function(*args)


@pytest.mark.parametrize(
    "function,args",
    [
        (pressure_altitude_from_pressure, (0.0,)),
        (pressure_altitude_from_pressure, (-1.0,)),
        (mach_to_cas, (-0.01, 101_325.0)),
        (mach_to_cas, (1.0, 101_325.0)),
        (cas_to_mach, (-1.0, 101_325.0)),
        (cas_to_mach, (10.0, 0.0)),
    ],
)
def test_pressure_and_speed_domains_are_strict(function, args):
    with pytest.raises(AtmosphereDomainError):
        function(*args)


def test_model_configuration_validation():
    with pytest.raises(AtmosphereDomainError):
        AtmosphereModel(reference_sea_level_pressure_pa=0.0)
    with pytest.raises(AtmosphereDomainError):
        AtmosphereModel(delta_isa_k=math.nan)
    with pytest.raises(AtmosphereDomainError):
        AtmosphereModel(min_geometric_altitude_m=1.0, max_geometric_altitude_m=0.0)


@pytest.mark.parametrize(
    "geopotential,temperature,pressure",
    [
        (0.0, 288.15, 101325.0),
        (11_000.0, 216.65, 22632.06),
        (20_000.0, 216.65, 5474.889),
        (32_000.0, 228.65, 868.019),
        (47_000.0, 270.65, 110.906),
        (51_000.0, 270.65, 66.9389),
        (71_000.0, 214.65, 3.95642),
        (84_852.0, 186.946, 0.373384),
    ],
)
def test_independent_ussa_1976_layer_table(geopotential, temperature, pressure):
    state = AtmosphereModel(
        pressure_profile_mode=AtmosphereProfileMode.STANDARD_ISA
    ).state_at(geopotential_to_geometric(geopotential))
    assert state.temperature_k == pytest.approx(temperature, abs=0.002)
    assert state.pressure_pa == pytest.approx(pressure, rel=4e-5)
    assert state.hydrostatic_consistent


@pytest.mark.parametrize(
    "reference_pressure,geometric_altitude,extrapolated",
    [
        (98_000.0, -2_000.0, False),
        (98_000.0, MAX_GEOMETRIC_ALTITUDE_M, True),
        (104_000.0, -2_000.0, True),
        (104_000.0, MAX_GEOMETRIC_ALTITUDE_M, False),
    ],
)
def test_reference_pressure_boundary_states_are_not_clamped(
    reference_pressure, geometric_altitude, extrapolated
):
    state = AtmosphereModel(
        reference_sea_level_pressure_pa=reference_pressure
    ).state_at(geometric_altitude)
    assert math.isfinite(state.pressure_altitude_geopotential_m)
    assert state.pressure_altitude_extrapolated is extrapolated
    if extrapolated:
        assert not (
            MIN_GEOPOTENTIAL_ALTITUDE_M
            <= state.pressure_altitude_geopotential_m
            <= MAX_GEOPOTENTIAL_ALTITUDE_M
        )


@pytest.mark.parametrize(
    "reference_pressure,geometric_altitude",
    [(120_000.0, -2_000.0), (10_000.0, MAX_GEOMETRIC_ALTITUDE_M)],
)
def test_state_pressure_altitude_uses_analytic_boundary_layer_extrapolation(
    reference_pressure, geometric_altitude
):
    state = AtmosphereModel(
        reference_sea_level_pressure_pa=reference_pressure
    ).state_at(geometric_altitude)
    assert math.isfinite(state.pressure_altitude_geopotential_m)
    assert state.pressure_altitude_extrapolated
    with pytest.raises(AtmosphereDomainError, match="outside"):
        pressure_altitude_from_pressure(state.pressure_pa)
    assert pressure_altitude_from_pressure(
        state.pressure_pa, extrapolate=True
    ) == pytest.approx(state.pressure_altitude_geopotential_m)


def test_top_domain_is_exact_geopotential_limit():
    top = AtmosphereModel().state_at(MAX_GEOMETRIC_ALTITUDE_M)
    assert top.geopotential_altitude_m == pytest.approx(84_852.0, abs=1e-9)
    with pytest.raises(AtmosphereDomainError):
        pressure_from_pressure_altitude(84_852.001)
    with pytest.raises(AtmosphereDomainError):
        pressure_altitude_from_pressure(top.pressure_pa * 0.99)


def test_profile_modes_are_explicit_and_standard_rejects_delta():
    with pytest.raises(AtmosphereDomainError, match="requires"):
        AtmosphereModel(
            delta_isa_k=1.0, pressure_profile_mode=AtmosphereProfileMode.STANDARD_ISA
        )
    with pytest.raises(AtmosphereDomainError, match="101325"):
        AtmosphereModel(
            reference_sea_level_pressure_pa=100_000.0,
            pressure_profile_mode=AtmosphereProfileMode.STANDARD_ISA,
        )
    bada = AtmosphereModel(delta_isa_k=15.0).state_at(10_000.0)
    hydrostatic = AtmosphereModel(
        delta_isa_k=15.0,
        pressure_profile_mode=AtmosphereProfileMode.HYDROSTATIC_DELTA_ISA,
    ).state_at(10_000.0)
    assert hydrostatic.pressure_pa > bada.pressure_pa
    assert hydrostatic.hydrostatic_consistent
    assert not bada.hydrostatic_consistent


def test_hydrostatic_delta_isa_finite_difference_residual():
    model = AtmosphereModel(
        delta_isa_k=18.0,
        pressure_profile_mode=AtmosphereProfileMode.HYDROSTATIC_DELTA_ISA,
    )
    geometric = geopotential_to_geometric(35_000.0)
    step = 0.25
    lower = model.state_at(geopotential_to_geometric(35_000.0 - step))
    upper = model.state_at(geopotential_to_geometric(35_000.0 + step))
    center = model.state_at(geometric)
    dp_dh = (upper.pressure_pa - lower.pressure_pa) / (2.0 * step)
    assert dp_dh == pytest.approx(-center.density_kg_m3 * 9.80665, rel=2e-8)


def test_reference_slp_is_pressure_boundary_not_station_qnh_conversion():
    model = AtmosphereModel(reference_sea_level_pressure_pa=100_000.0)
    assert model.state_at(0.0).pressure_pa == pytest.approx(100_000.0)
    assert model.state_at(0.0).pressure_altitude_m > 0.0


def test_cas_independent_reference_point():
    # Compressible subsonic pitot relation at p=22632.04 Pa, M=0.78.
    assert mach_to_cas(0.78, 22_632.04) == pytest.approx(132.66063, abs=1e-5)


def test_dynamics_atmosphere_uses_pressure_altitude_for_pressure_and_geom_for_physics():
    model = AtmosphereModel(delta_isa_k=12.0)
    state = model.state_for_dynamics(geometric_altitude_m=1500.0, pressure_altitude_geopotential_m=2800.0)
    expected_pressure = pressure_from_pressure_altitude(2800.0)
    assert state.geometric_altitude_m == 1500.0
    assert state.geopotential_altitude_m == pytest.approx(geometric_to_geopotential(1500.0))
    assert state.pressure_altitude_geopotential_m == 2800.0
    assert state.pressure_pa == pytest.approx(expected_pressure)
    assert state.isa_temperature_k == pytest.approx(288.15 - 0.0065 * 2800.0)
    assert state.temperature_k == pytest.approx(state.isa_temperature_k + 12.0)
    assert state.density_kg_m3 == pytest.approx(state.pressure_pa / (287.05287 * state.temperature_k))


def test_dynamics_atmosphere_accepts_negative_independent_altitudes():
    state = AtmosphereModel().state_for_dynamics(-100.0, -250.0)
    assert state.geometric_altitude_m == -100.0
    assert state.pressure_altitude_geopotential_m == -250.0
    assert state.pressure_pa > 101325.0


def test_standard_isa_dual_altitudes_are_equal_at_same_geopotential_height():
    hp = 5000.0
    geom = geopotential_to_geometric(hp)
    dual = AtmosphereModel().state_for_dynamics(geom, hp)
    legacy = AtmosphereModel().state_at(geom)
    assert dual.geometric_altitude_m == legacy.geometric_altitude_m
    assert dual.geopotential_altitude_m == legacy.geopotential_altitude_m
    assert dual.pressure_altitude_geopotential_m == pytest.approx(
        legacy.pressure_altitude_geopotential_m
    )
    assert dual.pressure_pa == pytest.approx(legacy.pressure_pa)
    assert dual.temperature_k == pytest.approx(legacy.temperature_k)


def test_dynamics_atmosphere_preserves_configured_profile_mode_and_reference_slp():
    model = AtmosphereModel(
        reference_sea_level_pressure_pa=99_500.0,
        delta_isa_k=12.0,
        pressure_profile_mode=AtmosphereProfileMode.HYDROSTATIC_DELTA_ISA,
    )

    state = model.state_for_dynamics(1500.0, 2800.0)

    assert state.pressure_profile_mode is AtmosphereProfileMode.HYDROSTATIC_DELTA_ISA
    assert state.pressure_pa != pytest.approx(pressure_from_pressure_altitude(2800.0))
