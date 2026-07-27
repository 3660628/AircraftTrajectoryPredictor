import math

METER_TO_FEET = 3.2808
STANDARD_GRAVITY_METERS_PER_SQUARE_SECOND = 9.80665


def compute_energy_share_factor(speed_configuration_index, mach):
    if isinstance(mach, bool) or not isinstance(mach, (int, float)) or not math.isfinite(mach):
        raise ValueError("mach must be a finite non-negative number")
    if mach < 0.0:
        raise ValueError("mach must be a finite non-negative number")

    try:
        base = 1.0 + ((1.4 - 1.0) / 2.0) * mach * mach
        compressibility = base ** (-1.0 / (1.4 - 1.0)) * (
            base ** (1.4 / (1.4 - 1.0)) - 1.0
        )
        lapse_term = (
            1.4 * 287.05287 * -0.0065 * mach * mach / (2.0 * 9.80665)
        )
    except OverflowError as exc:
        raise ValueError(
            "energy share factor denominator must be finite and positive"
        ) from exc
    if speed_configuration_index == 0:
        denominator = 1.0 + lapse_term + compressibility
    elif speed_configuration_index == 1:
        denominator = 1.0 + compressibility
    elif speed_configuration_index == 2:
        denominator = 1.0 + lapse_term
    elif speed_configuration_index == 3:
        denominator = 1.0
    else:
        raise ValueError("unknown speed configuration index")
    if not math.isfinite(denominator) or denominator <= 0.0:
        raise ValueError("energy share factor denominator must be finite and positive")
    return 1.0 / denominator


def meters_per_second_to_feet_per_minute(vertical_speed_meters_second):
    return vertical_speed_meters_second * METER_TO_FEET * 60.0


def compute_load_factor(lift_newtons, aircraft_mass_kilograms, gravity_meters_per_square_second=STANDARD_GRAVITY_METERS_PER_SQUARE_SECOND):
    if aircraft_mass_kilograms <= 0.0:
        raise ValueError("aircraft mass must be positive")
    return lift_newtons / (aircraft_mass_kilograms * gravity_meters_per_square_second)


def compute_airborne_lift_newtons(aircraft_mass_kilograms,
                                   gravity_meters_per_square_second,
                                   flight_path_angle_degrees=0.0,
                                   bank_angle_degrees=0.0):
    """Return lift required normal to the flight path for a coordinated bank."""
    cosine_bank = math.cos(math.radians(bank_angle_degrees))
    if cosine_bank <= 0.0:
        raise ValueError("bank angle must remain between -90 and 90 degrees")
    return (aircraft_mass_kilograms * gravity_meters_per_square_second
            * math.cos(math.radians(flight_path_angle_degrees)) / cosine_bank)


def flight_level_to_msl_meters(requested_flight_level, departure_airport_altitude_msl_meters=None):
    """Convert a pressure flight level to standard-datum metres.

    The optional departure elevation is retained for call compatibility, but a
    flight level is not AGL and therefore must not be offset by airport height.
    """
    return requested_flight_level * 100.0 * 0.3048


def msl_to_agl_meters(altitude_msl_meters, terrain_elevation_msl_meters):
    return altitude_msl_meters - terrain_elevation_msl_meters


def mass_adjusted_stall_speed(
        vstall_kcas, current_mass_kilograms, reference_mass_kilograms, load_factor=1.0):
    values = {
        "stall speed": vstall_kcas,
        "current mass": current_mass_kilograms,
        "reference mass": reference_mass_kilograms,
        "load factor": load_factor,
    }
    for name, value in values.items():
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value <= 0.0):
            raise ValueError(f"{name} must be a finite positive number")
    return vstall_kcas * math.sqrt(
        current_mass_kilograms / reference_mass_kilograms * load_factor
    )
