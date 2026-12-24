// Overlay geometry uses the actual window origin (not necessarily the primary
// display's origin). Screen-to-DIP conversion and bar avoidance stay global.
type Point = { x: number; y: number };
type Bounds = Point & { width: number; height: number };

export function pointerToOverlay(point: Point, bounds: Bounds): Point {
  return {
    x: Math.min(Math.max(point.x - bounds.x, 0), bounds.width - 1),
    y: Math.min(Math.max(point.y - bounds.y, 0), bounds.height - 1),
  };
}

export function geometryToOverlay(
  args: Record<string, unknown>,
  origin: Point,
): Record<string, unknown> {
  const out = { ...args };
  if (typeof out.x === 'number') out.x -= origin.x;
  if (typeof out.y === 'number') out.y -= origin.y;
  if (typeof out.x2 === 'number') out.x2 -= origin.x;
  if (typeof out.y2 === 'number') out.y2 -= origin.y;
  if (out.geom && typeof out.geom === 'object') {
    out.geom = geometryToOverlay(out.geom as Record<string, unknown>, origin);
  }
  return out;
}
