import math

METER_TO_FEET = 3.2808
STANDARD_GRAVITY_METERS_PER_SQUARE_SECOND = 9.80665


def compute_energy_share_factor(speed_configuration_index, mach):
    if speed_configuration_index == 0:
        esf1 = 1.0 + (1.4 * 287.05287 * -0.0065 * mach * mach) / (2.0 * 9.80665)
        esf2 = (1.0 + ((1.4 - 1.0) / 2.0) * mach * mach) ** (-1.0 / (1.4 - 1.0))
        esf3 = (1.0 + ((1.4 - 1.0) / 2.0) * mach * mach) ** (1.4 / (1.4 - 1.0)) - 1.0
        return (esf1 + esf2 * esf3) ** -1.0
    if speed_configuration_index == 1:
        esf1 = 1.0 + (((1.4 - 1.0) / 2.0) * mach * mach) ** (-1.0 / (1.4 - 1.0))
        esf2 = (1.0 + ((1.4 - 1.0) / 2.0) * mach * mach) ** (1.4 / (1.4 - 1.0))
        return (1.0 + esf1 * (esf2 - 1.0)) ** -1.0
    if speed_configuration_index == 2:
        return (1.0 + (1.4 * 287.05287 * -0.0065 * mach * mach) / (2.0 * 9.80665)) ** -1.0
    if speed_configuration_index == 3:
        return 1.0
    raise ValueError("unknown speed configuration index")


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


def mass_adjusted_stall_speed(vstall_kcas, current_mass_kilograms, reference_mass_kilograms):
    return vstall_kcas * math.sqrt(current_mass_kilograms / reference_mass_kilograms)
