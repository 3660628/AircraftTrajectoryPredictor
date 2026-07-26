"""Frame conventions: ENU=(east,north,up), body FRD=(forward,right,down).
Quaternions are Hamilton wxyz and actively rotate body vectors into ENU.
Euler angles are roll about F, pitch about R, yaw about D; conversion uses the
FRD-to-ENU reference alignment F=east, R=north, D=down at zero attitude.
"""

import math

import numpy as np


def normalize_quaternion(q):
    q = np.asarray(q, float)
    if q.shape != (4,) or not np.all(np.isfinite(q)) or np.linalg.norm(q) < 1e-12:
        raise ValueError("invalid quaternion")
    q = q / np.linalg.norm(q)
    return -q if q[0] < 0 else q


def quaternion_multiply(a, b):
    w, x, y, z = np.asarray(a, float)
    v, p, q, r = np.asarray(b, float)
    return np.array(
        [
            w * v - x * p - y * q - z * r,
            w * p + x * v + y * r - z * q,
            w * q - x * r + y * v + z * p,
            w * r + x * q - y * p + z * v,
        ]
    )


def quaternion_to_dcm(q):
    w, x, y, z = normalize_quaternion(q)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def rotate_body_to_enu(q, v):
    return quaternion_to_dcm(q) @ np.asarray(v, float)


def rotate_enu_to_body(q, v):
    return quaternion_to_dcm(q).T @ np.asarray(v, float)


def euler_to_quaternion(roll, pitch, yaw):
    if not all(math.isfinite(x) for x in (roll, pitch, yaw)):
        raise ValueError("Euler angles must be finite")
    cr, sr = math.cos(roll / 2), math.sin(roll / 2)
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
    return normalize_quaternion(
        [
            cr * cp * cy + sr * sp * sy,
            sr * cp * cy - cr * sp * sy,
            cr * sp * cy + sr * cp * sy,
            cr * cp * sy - sr * sp * cy,
        ]
    )


def quaternion_to_euler(q):
    w, x, y, z = normalize_quaternion(q)
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    s = max(-1.0, min(1.0, 2 * (w * y - z * x)))
    pitch = math.asin(s)
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return roll, pitch, yaw


def air_relative_body_velocity(q, ground_velocity_enu, wind_enu):
    return rotate_enu_to_body(q, np.asarray(ground_velocity_enu) - np.asarray(wind_enu))


def angle_of_attack(v):
    u, _, w = np.asarray(v, float)
    return math.atan2(w, u)


def sideslip_angle(v):
    a = np.asarray(v, float)
    speed = np.linalg.norm(a)
    if speed < 1e-12:
        raise ValueError("airspeed must be positive")
    return math.asin(max(-1, min(1, a[1] / speed)))


def quaternion_slerp(a, b, fraction):
    """Shortest-path normalized spherical interpolation."""
    a, b = normalize_quaternion(a), normalize_quaternion(b)
    dot = float(a @ b)
    if dot < 0:
        b, dot = -b, -dot
    dot = max(-1.0, min(1.0, dot))
    if dot > 0.9995:
        return normalize_quaternion(a + fraction * (b - a))
    angle = math.acos(dot)
    return normalize_quaternion(
        math.sin((1 - fraction) * angle) / math.sin(angle) * a
        + math.sin(fraction * angle) / math.sin(angle) * b
    )
