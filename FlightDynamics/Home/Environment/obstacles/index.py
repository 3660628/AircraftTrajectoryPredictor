class ObstacleIndex:
    def __init__(self, obstacles):
        self.obstacles = tuple(obstacles)

    def query_bbox(self, west, south, east, north):
        def hit(o):
            pts = getattr(o, "footprint_lon_lat", ()) or getattr(o, "points_lon_lat", ())
            if not pts and hasattr(o, "longitude_deg"):
                pts = ((o.longitude_deg, o.latitude_deg),)
            return any(west <= x <= east and south <= y <= north for x, y in pts)

        return tuple(o for o in self.obstacles if hit(o))
