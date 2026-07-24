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


def compute_load_factor(lift_newtons, aircraft_mass_kilograms):
    return lift_newtons / (aircraft_mass_kilograms * STANDARD_GRAVITY_METERS_PER_SQUARE_SECOND)


def flight_level_to_msl_meters(requested_flight_level, departure_airport_altitude_msl_meters):
    qnh_hectopascals = 1013.25 - departure_airport_altitude_msl_meters / 8.5344
    return requested_flight_level * 100.0 * 0.3048 + (1013.25 - qnh_hectopascals) * 8.5344


def mass_adjusted_stall_speed(vstall_kcas, current_mass_kilograms, reference_mass_kilograms):
    return vstall_kcas * math.sqrt(current_mass_kilograms / reference_mass_kilograms)
