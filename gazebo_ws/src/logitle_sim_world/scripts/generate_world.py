#!/usr/bin/env python3
"""Generate self-contained Harmonic worlds and matching Nav2 maps, using stdlib only."""

import argparse
import ast
import hashlib
import json
import math
from pathlib import Path
import struct
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]


def tag(parent, element_name, value=None, **attrs):
    element = ET.SubElement(parent, element_name, attrs)
    if value is not None:
        element.text = str(value)
    return element


def numbers(values):
    return ' '.join(f'{value:.9g}' for value in values)


def read_map_yaml(path):
    # ROS map metadata uses scalar values and a numeric origin list, not arbitrary YAML.
    result = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.split('#', 1)[0].strip()
        if not line:
            continue
        key, value = line.split(':', 1)
        value = value.strip()
        try:
            result[key] = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            result[key] = value
    if result.get('negate', 0) != 0 or result.get('mode', 'trinary') != 'trinary':
        raise ValueError('This generator expects negate=0 and mode=trinary.')
    if len(result['origin']) != 3 or abs(result['origin'][2]) > 1e-12:
        raise ValueError('Only unrotated source maps are supported.')
    if not math.isfinite(result['resolution']) or result['resolution'] <= 0:
        raise ValueError('Map resolution must be positive.')
    return result


def read_pgm(path):
    data = path.read_bytes()
    cursor = 0

    def token():
        nonlocal cursor
        while cursor < len(data):
            if data[cursor:cursor + 1] == b'#':
                cursor = data.index(b'\n', cursor) + 1
            elif data[cursor] in b' \t\r\n':
                cursor += 1
            else:
                break
        start = cursor
        while cursor < len(data) and data[cursor] not in b' \t\r\n':
            cursor += 1
        return data[start:cursor]

    if token() != b'P5':
        raise ValueError('A binary P5 PGM is required.')
    width, height, maximum = int(token()), int(token()), int(token())
    if width <= 0 or height <= 0 or not 0 < maximum <= 65535:
        raise ValueError('Invalid PGM dimensions or sample depth.')
    if data[cursor:cursor + 2] == b'\r\n':
        cursor += 2
    else:
        cursor += 1  # Do not strip binary pixels that happen to be whitespace.
    raw = data[cursor:]
    count = width * height
    if len(raw) != count * (2 if maximum > 255 else 1):
        raise ValueError('PGM pixel count does not match header.')
    values = struct.unpack(f'>{count}H', raw) if maximum > 255 else raw
    return width, height, [round(value * 255 / maximum) for value in values]


def pixel_to_world(point, metadata, height):
    x, y = point
    resolution = metadata['resolution']
    return (metadata['origin'][0] + x * resolution,
            metadata['origin'][1] + (height - y) * resolution)


def make_wall_polygon(config, metadata, height, nodes):
    polygon = [pixel_to_world(p, metadata, height) for p in config['wall_vertices_source_pixels']]
    bays = config['docking_bays']
    shoulder, depth = bays['shoulder_x_m'], bays['depth_m']
    angle = bays['included_angle_deg']
    if not math.isfinite(angle) or not 0 < angle < 180 or not math.isfinite(depth) or depth <= 0:
        raise ValueError('Dock V included angle must be between 0 and 180 degrees; depth must be positive.')
    # Angle at the V tip: 22.5 degrees above and below its +X bisector, total 45.
    half_span = depth * math.tan(math.radians(angle / 2))
    result = []
    inserted = False
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        result.append(a)
        if not (math.isclose(a[0], shoulder) and math.isclose(b[0], shoulder) and b[1] > a[1]):
            continue
        previous_end = a[1]
        for node in sorted(bays['node_ids'], key=lambda key: nodes[key][1]):
            center = nodes[node][1]
            if center - half_span < previous_end or center + half_span > b[1]:
                raise ValueError('Docking V bays overlap or leave the left wall.')
            result.extend([(shoulder, center - half_span), (shoulder - depth, center),
                           (shoulder, center + half_span)])
            previous_end = center + half_span
        inserted = True
    if not inserted:
        raise ValueError('No left wall segment found for V-shaped docking bays.')
    return result


def panel_pieces(config, a, b):
    """Split the right wall into real sill/lintel/side pieces; never cover a window."""
    wall_height = config['wall_height_m']
    if not math.isclose(a[0], b[0]):
        return [(a, b, 0, wall_height)]
    conveyors = {item['name']: item for item in config['conveyors']}
    openings = [item for item in config['wall_openings'] if math.isclose(item['wall_x_m'], a[0])]
    if not openings:
        return [(a, b, 0, wall_height)]
    low, high = sorted((a[1], b[1]))
    bands = []
    for opening in openings:
        y = conveyors[opening['conveyor']]['y']
        start, end = y - opening['width_m']/2, y + opening['width_m']/2
        if not (low < start < end < high and 0 < opening['bottom_z_m'] < opening['top_z_m'] < wall_height):
            raise ValueError('Conveyor wall window is outside the panel.')
        bands.append((start, end, opening))
    pieces, cursor = [], low
    for start, end, opening in sorted(bands):
        if start < cursor:
            raise ValueError('Conveyor wall windows overlap.')
        pieces.extend([
            ((a[0], cursor), (a[0], start), 0, wall_height),
            ((a[0], start), (a[0], end), 0, opening['bottom_z_m']),
            ((a[0], start), (a[0], end), opening['top_z_m'], wall_height),
        ])
        cursor = end
    pieces.append(((a[0], cursor), (a[0], high), 0, wall_height))
    return pieces


def inside_polygon(x, y, polygon):
    inside = False
    for (ax, ay), (bx, by) in zip(polygon, polygon[1:] + polygon[:1]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            inside = not inside
    return inside


def distance_to_box(x, y, box):
    dx, dy = x - box['x'], y - box['y']
    c, s = math.cos(box['yaw']), math.sin(box['yaw'])
    local_x, local_y = c * dx + s * dy, -s * dx + c * dy
    return math.hypot(max(abs(local_x) - box['sx'] / 2, 0),
                      max(abs(local_y) - box['sy'] / 2, 0))


def surface(collision, friction, restitution=0):
    element = tag(collision, 'surface')
    ode = tag(tag(element, 'friction'), 'ode')
    tag(ode, 'mu', friction)
    tag(ode, 'mu2', friction)
    tag(ode, 'slip1', 0)
    tag(ode, 'slip2', 0)
    tag(tag(element, 'bounce'), 'restitution_coefficient', restitution)


def geometry(parent, size):
    tag(tag(tag(parent, 'geometry'), 'box'), 'size', numbers(size))


def material(visual, color, specular=0.03):
    element = tag(visual, 'material')
    tag(element, 'ambient', numbers(color))
    tag(element, 'diffuse', numbers(color))
    tag(element, 'specular', f'{specular} {specular} {specular} 1')


def box(link, name, pose, size, color, *, friction=None, restitution=0, specular=0.03):
    # Use exactly the coordinates serialized to SDF for the matching raster as well.
    pose = tuple(float(value) for value in numbers(pose).split())
    size = tuple(float(value) for value in numbers(size).split())
    visual = tag(link, 'visual', name=name + '_visual')
    tag(visual, 'pose', numbers(pose))
    geometry(visual, size)
    material(visual, color, specular)
    if friction is not None:
        collision = tag(link, 'collision', name=name + '_collision')
        tag(collision, 'pose', numbers(pose))
        geometry(collision, size)
        surface(collision, friction, restitution)
    if pose[4] != 0:
        raise ValueError('Projection supports roll and yaw; pitch must be zero.')
    projected_y = abs(math.cos(pose[3])) * size[1] + abs(math.sin(pose[3])) * size[2]
    return dict(x=pose[0], y=pose[1], z=pose[2], yaw=pose[5], roll=pose[3],
                sx=size[0], sy=projected_y, sz=size[2], size=list(size), name=name)


def model_link(world, name):
    model = tag(world, 'model', name=name)
    tag(model, 'static', 'true')
    return tag(model, 'link', name='structure')


def write_xml(root, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(root, space='  ')
    ET.ElementTree(root).write(path, encoding='utf-8', xml_declaration=True)


def make_world(config, polygon, nodes, graph, detailed):
    root = ET.Element('sdf', version='1.9')
    world = tag(root, 'world', name=config['world_name'])
    tag(world, 'gravity', '0 0 -9.80665')
    physics = tag(world, 'physics', name='one_millisecond', type='ignored')
    tag(physics, 'max_step_size', config['physics_step_s'])
    tag(physics, 'real_time_factor', 1)
    plugin = tag(world, 'plugin', filename='gz-sim-physics-system', name='gz::sim::systems::Physics')
    tag(plugin, 'engine', filename='gz-physics-dartsim-plugin')
    for filename, name in [('user-commands', 'UserCommands'), ('scene-broadcaster', 'SceneBroadcaster')]:
        tag(world, 'plugin', filename=f'gz-sim-{filename}-system', name=f'gz::sim::systems::{name}')
    sensor = tag(world, 'plugin', filename='gz-sim-sensors-system', name='gz::sim::systems::Sensors')
    tag(sensor, 'render_engine', 'ogre2')
    scene = tag(world, 'scene')
    tag(scene, 'ambient', '0.65 0.65 0.65 1')
    tag(scene, 'background', '0.85 0.87 0.90 1')
    tag(scene, 'shadows', 'true')
    sun = tag(world, 'light', name='ceiling_light', type='directional')
    tag(sun, 'pose', '0 0 4 0 0 0')
    tag(sun, 'diffuse', '0.8 0.8 0.8 1')
    tag(sun, 'specular', '0.3 0.3 0.3 1')
    tag(sun, 'direction', '-0.3 0.2 -1')
    tag(sun, 'cast_shadows', 'true')
    attenuation = tag(sun, 'attenuation')
    tag(attenuation, 'range', 100)
    tag(attenuation, 'constant', 1)
    tag(attenuation, 'linear', 0)
    tag(attenuation, 'quadratic', 0)

    # One continuous contact surface. Visual tiles and tape do not create bumps.
    floor = model_link(world, 'smooth_tile_floor')
    box(floor, 'floor', (0.65, 0.05, -0.025, 0, 0, 0), (5.6, 3.0, 0.05),
        (0.22, 0.23, 0.24, 1), friction=config['floor_friction'],
        restitution=config['floor_restitution'], specular=0.18)
    tile = config['tile_size_m']
    for i in range(-4, 10):
        for j in range(-4, 6):
            shade = 0.27 + ((i * 17 + j * 11) % 7) * 0.004
            box(floor, f'tile_{i+4}_{j+4}', (i*tile, j*tile, 0.0002, 0, 0, 0),
                (tile - 0.001, tile - 0.001, 0.0002), (shade, shade, shade + 0.01, 1), specular=0.18)

    walls = model_link(world, 'fixed_foamboard_walls')
    footprints = []
    for index, (a, b) in enumerate(zip(polygon, polygon[1:] + polygon[:1])):
        for piece, (start, end, bottom, top) in enumerate(panel_pieces(config, a, b)):
            yaw = math.atan2(end[1] - start[1], end[0] - start[0])
            length = math.dist(start, end) + config['wall_thickness_m']
            footprint = box(walls, f'panel_{index:02}_{piece}',
                            ((start[0]+end[0])/2, (start[1]+end[1])/2, (bottom+top)/2, 0, 0, yaw),
                            (length, config['wall_thickness_m'], top-bottom),
                            (0.94, 0.94, 0.92, 1), friction=config['wall_friction'])
            footprints.append(footprint)

    tape = model_link(world, 'floor_route_tape_visual_only')
    seen = set()
    for feature in graph['features']:
        p = feature['properties']
        if 'startid' not in p:
            continue
        a_id, b_id = str(p['startid']), str(p['endid'])
        key = tuple(sorted((a_id, b_id)))
        if key in seen:
            continue
        seen.add(key)
        a, b = nodes[a_id], nodes[b_id]
        yaw = math.atan2(b[1] - a[1], b[0] - a[0])
        box(tape, f'tape_{a_id}_{b_id}', ((a[0]+b[0])/2, (a[1]+b[1])/2, 0.0007, 0, 0, yaw),
            (math.dist(a, b), config['tape_width_m'], 0.0002), (0.87, 0.86, 0.80, 1))

    # Black equipment is exclusively OMX follower arms; belts are separate models.
    if detailed:
        for equipment in config['equipment']:
            link = model_link(world, equipment['name'] + '_follower_arm')
            x, y, yaw = equipment['x'], equipment['y'], equipment['yaw']
            shapes = [
                ('base', (0, 0, 0.015), (0.14, 0.12, 0.03), 0),
                ('pedestal', (0, -0.015, 0.055), (0.055, 0.05, 0.05), 0),
                ('shoulder', (0, -0.015, 0.085), (0.065, 0.04, 0.04), 0),
                ('upper_arm', (0, -0.035, 0.155), (0.035, math.hypot(.04, .13), 0.027), math.atan2(.13, -.04)),
                ('elbow', (0, -0.055, 0.22), (0.06, 0.04, 0.04), 0),
                ('forearm', (0, 0.01, 0.24), (0.033, math.hypot(.13, .04), 0.025), math.atan2(.04, .13)),
                ('wrist', (0, 0.075, 0.26), (0.05, 0.03, 0.03), 0),
                ('gripper_left', (-0.019, 0.095, 0.235), (0.012, 0.035, 0.035), 0),
                ('gripper_right', (0.019, 0.095, 0.235), (0.012, 0.035, 0.035), 0),
            ]
            for name, (lx, ly, z), size, roll in shapes:
                px = x + lx * math.cos(yaw) - ly * math.sin(yaw)
                py = y + lx * math.sin(yaw) + ly * math.cos(yaw)
                footprints.append(box(link, equipment['name'] + '_' + name,
                                      (px, py, z, roll, 0, yaw), size, (0.07, 0.08, 0.09, 1), friction=0.5))
        for conveyor in config['conveyors']:
            link = model_link(world, conveyor['name'] + '_wall_pass_through')
            x, y, z = conveyor['x'], conveyor['y'], conveyor['belt_center_z_m']
            length, width = conveyor['length_m'], conveyor['width_m']
            yaw = conveyor['yaw']
            if abs(yaw) > 1e-12:
                raise ValueError('Wall-through conveyors must run along map +X (yaw=0).')
            footprints.append(box(link, conveyor['name'] + '_belt', (x,y,z,0,0,yaw),
                                  (length,width,.025), (.06,.35,.19,1), friction=.8))
            for side in (-1,1):
                footprints.append(box(link, f'{conveyor["name"]}_rail_{side+1}',
                                      (x,y+side*(width/2+.008),z-.02,0,0,yaw),
                                      (length,.012,.04), (.55,.57,.59,1), friction=.5))
                for end in (-1,1):
                    footprints.append(box(link, f'{conveyor["name"]}_leg_{side+1}_{end+1}',
                                          (x+end*(length/2-.04), y+side*(width/2-.015), (z-.045)/2,0,0,0),
                                          (.018,.018,z-.045), (.55,.57,.59,1), friction=.5))
    return root, footprints


def make_map(path, metadata, width, height, polygon, footprints, resolution):
    # Pixel squares that intersect a footprint are occupied: conservative rasterization.
    new_width = round(width * metadata['resolution'] / resolution)
    new_height = round(height * metadata['resolution'] / resolution)
    ox, oy, _ = metadata['origin']
    padding = resolution / math.sqrt(2)
    pixels = bytearray()
    for row in range(new_height):
        y = oy + (new_height - row - 0.5) * resolution
        for col in range(new_width):
            x = ox + (col + 0.5) * resolution
            occupied = any(distance_to_box(x, y, shape) <= padding for shape in footprints)
            pixels.append(0 if occupied else 254 if inside_polygon(x, y, polygon) else 205)
    path.write_bytes(f'P5\n{new_width} {new_height}\n255\n'.encode() + pixels)
    yaml_path = path.with_suffix('.yaml')
    yaml_path.write_text(
        f'image: {path.name}\nmode: trinary\nresolution: {resolution}\n'
        f'origin: {json.dumps(metadata["origin"])}\nnegate: 0\n'
        'occupied_thresh: 0.65\nfree_thresh: 0.196\n', encoding='utf-8')
    return new_width, new_height


def route_clearance(nodes, graph, footprints, polygon):
    minimum = math.inf
    limiting = None
    for feature in graph['features']:
        p = feature['properties']
        if 'startid' not in p:
            continue
        a, b = nodes[str(p['startid'])], nodes[str(p['endid'])]
        count = max(1, math.ceil(math.dist(a, b) / 0.005))
        for i in range(count + 1):
            t = i / count
            x, y = a[0]*(1-t) + b[0]*t, a[1]*(1-t) + b[1]*t
            if not inside_polygon(x, y, polygon):
                raise ValueError(f'Route edge {p["id"]} leaves the arena.')
            nearest = min(footprints, key=lambda shape: distance_to_box(x, y, shape))
            distance = distance_to_box(x, y, nearest)
            if distance < minimum:
                minimum, limiting = distance, {'edge': p['id'], 'obstacle': nearest['name'], 'xy': [x, y]}
    return minimum, limiting


def generate(root):
    config = json.loads((root / 'config/arena.json').read_text(encoding='utf-8'))
    metadata = read_map_yaml(root / 'source_maps/logitle_map.yaml')
    width, height, _ = read_pgm(root / 'source_maps/logitle_map.pgm')
    graph = json.loads((root / 'routes/logitle_route_grid.geojson').read_text(encoding='utf-8'))
    nodes = {str(f['properties']['id']): f['geometry']['coordinates'][:2]
             for f in graph['features'] if f['geometry']['type'] == 'Point'}
    polygon = make_wall_polygon(config, metadata, height, nodes)
    if not all(math.isfinite(v) and v > 0 for v in (
            config['map_resolution_m'], config['wall_height_m'], config['wall_thickness_m'],
            config['physics_step_s'], config['tile_size_m'])):
        raise ValueError('Geometry dimensions and physics step must be positive.')
    report = {'source_map_size_pixels': [width, height], 'source_map_origin': metadata['origin'],
              'source_map_resolution_m': metadata['resolution'], 'node_count': len(nodes),
              'wall_bounds_m': [min(p[0] for p in polygon), min(p[1] for p in polygon),
                                max(p[0] for p in polygon), max(p[1] for p in polygon)],
              'wall_polygon_m': polygon, 'docking_bays': config['docking_bays'],
              'conveyors': config['conveyors'], 'wall_openings': config['wall_openings'],
              'equipment': config['equipment'], 'assumptions': config['assumptions'], 'variants': {}}
    for folder in ('maps', 'worlds', 'docs'):
        (root / folder).mkdir(exist_ok=True)
    for detailed in (False, True):
        name = 'logitle_detailed' if detailed else 'logitle'
        world, footprints = make_world(config, polygon, nodes, graph, detailed)
        clearance, limiting = route_clearance(nodes, graph, footprints, polygon)
        if clearance < config['route_check_radius_m'] + config['map_resolution_m'] / math.sqrt(2):
            raise ValueError(f'{name}: insufficient route clearance: {clearance:.3f} m, {limiting}')
        write_xml(world, root / 'worlds' / (name + '.sdf'))
        dimensions = make_map(root / 'maps' / (name + '.pgm'), metadata, width, height,
                              polygon, footprints, config['map_resolution_m'])
        report['variants'][name] = {'map_size_pixels': dimensions, 'collision_boxes': len(footprints),
                                    'minimum_route_center_clearance_m': clearance,
                                    'limiting_point': limiting, 'footprints': footprints}
    report['source_sha256'] = {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [root / 'source_maps/logitle_map.yaml', root / 'source_maps/logitle_map.pgm',
                  root / 'routes/logitle_route_grid.geojson']}
    (root / 'docs/geometry_report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({name: {k: v for k, v in data.items() if k != 'footprints'}
                      for name, data in report['variants'].items()}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT,
                        help='Package source root (required when running an installed script).')
    generate(parser.parse_args().root.resolve())
