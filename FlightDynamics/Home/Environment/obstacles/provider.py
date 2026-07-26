from .index import ObstacleIndex


class InMemoryObstacleProvider:
    def __init__(self, obstacles):
        self.index = ObstacleIndex(obstacles)

    def query_bbox(self, west, south, east, north):
        return self.index.query_bbox(west, south, east, north)
