#!/usr/bin/env python3
"""Check packaged SDF/map/route agreement without ROS or Gazebo dependencies."""

import argparse
import ast
import hashlib
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET


def read_map(path):
    metadata = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        key, value = line.split(':', 1)
        try:
            metadata[key] = ast.literal_eval(value.strip())
        except (ValueError, SyntaxError):
            metadata[key] = value.strip()
    magic, dimensions, maximum, pixels = (path.parent / metadata['image']).read_bytes().split(b'\n', 3)
    assert magic == b'P5' and maximum == b'255', 'Generated map must be portable 8-bit PGM'
    width, height = map(int, dimensions.split())
    assert len(pixels) == width * height
    return metadata, width, height, pixels


def distance_to_footprint(x, y, shape):
    px, py, _, _, _, yaw, sx, sy = shape
    dx, dy = x - px, y - py
    ux = dx * math.cos(yaw) + dy * math.sin(yaw)
    uy = -dx * math.sin(yaw) + dy * math.cos(yaw)
    return math.hypot(max(0, abs(ux) - sx / 2), max(0, abs(uy) - sy / 2))


def validate(root):
    config = json.loads((root / 'config/arena.json').read_text(encoding='utf-8'))
    report = json.loads((root / 'docs/geometry_report.json').read_text(encoding='utf-8'))
    graph = json.loads((root / 'routes/logitle_route_grid.geojson').read_text(encoding='utf-8'))
    nodes = {str(f['properties']['id']): f['geometry']['coordinates'][:2]
             for f in graph['features'] if f['geometry']['type'] == 'Point'}
    for relative, expected in report['source_sha256'].items():
        assert hashlib.sha256((root / relative).read_bytes()).hexdigest() == expected, relative
    assert nodes and len(nodes) == report['node_count']
    polygon = report['wall_polygon_m']
    bay = config['docking_bays']
    for node in bay['node_ids']:
        tip = (bay['shoulder_x_m']-bay['depth_m'], nodes[node][1])
        index = next(i for i,p in enumerate(polygon) if math.dist(p, tip) < 1e-9)
        for neighbor in (polygon[index-1], polygon[(index+1)%len(polygon)]):
            tilt = math.degrees(math.atan2(abs(neighbor[1]-tip[1]), neighbor[0]-tip[0]))
            assert abs(tilt - bay['included_angle_deg']/2) < 1e-7, 'Wrong angle to V centerline'
    ET.parse(root / 'package.xml')
    for launch in (root / 'launch').glob('*.py'):
        ast.parse(launch.read_text(encoding='utf-8'), filename=str(launch))

    for variant, data in report['variants'].items():
        sdf = ET.parse(root / 'worlds' / (variant + '.sdf'))
        world = sdf.getroot().find('world')
        assert world.get('name') == 'logitle'
        names = [model.get('name') for model in world.findall('model')]
        assert len(names) == len(set(names)), 'Duplicate model name'
        footprints = []
        wall_collisions = []
        for model in world.findall('model'):
            assert model.findtext('static') == 'true'
            assert model.find('pose') is None, 'Validator expects world-space static links'
            for link in model.findall('link'):
                assert link.find('pose') is None
                collision_names = [c.get('name') for c in link.findall('collision')]
                assert len(collision_names) == len(set(collision_names))
                for collision in link.findall('collision'):
                    size = list(map(float, collision.findtext('geometry/box/size').split()))
                    pose = list(map(float, collision.findtext('pose').split()))
                    assert len(size) == 3 and all(v > 0 and math.isfinite(v) for v in size)
                    assert len(pose) == 6 and all(math.isfinite(v) for v in pose)
                    assert abs(pose[4]) < 1e-12
                    for coefficient in ('mu', 'mu2', 'slip1', 'slip2'):
                        value = float(collision.findtext('surface/friction/ode/' + coefficient))
                        assert value >= 0 and math.isfinite(value)
                    expected_restitution = config['floor_restitution'] if model.get('name') == 'smooth_tile_floor' else 0
                    assert float(collision.findtext('surface/bounce/restitution_coefficient')) == expected_restitution
                    visual = link.find("visual[@name='" + collision.get('name').replace('_collision', '_visual') + "']")
                    assert visual is not None, 'Laser/render geometry must exist for every collision'
                    assert visual.findtext('geometry/box/size') == collision.findtext('geometry/box/size')
                    assert visual.findtext('pose') == collision.findtext('pose')
                    if model.get('name') == 'smooth_tile_floor':
                        assert abs(pose[2] + size[2] / 2) < 1e-12, 'Floor top must be z=0'
                    else:
                        projected_y = abs(math.cos(pose[3]))*size[1] + abs(math.sin(pose[3]))*size[2]
                        footprints.append((*pose, size[0], projected_y))
                    if model.get('name') == 'fixed_foamboard_walls':
                        wall_collisions.append((pose, size))
        # Measure the actual serialized SDF panels, not just the input config / outline.
        for node in bay['node_ids']:
            center_y = nodes[node][1]
            mid_x = bay['shoulder_x_m'] - bay['depth_m']/2
            mid_dy = bay['depth_m'] * math.tan(math.radians(bay['included_angle_deg']/2)) / 2
            directions = []
            for sign in (-1, 1):
                pose, _ = min(wall_collisions, key=lambda item: math.hypot(item[0][0]-mid_x, item[0][1]-center_y-sign*mid_dy))
                assert math.hypot(pose[0]-mid_x, pose[1]-center_y-sign*mid_dy) < 1e-7, 'V panel missing from SDF'
                ux, uy = math.cos(pose[5]), math.sin(pose[5])
                if ux < 0:
                    ux, uy = -ux, -uy
                tilt = math.degrees(math.atan2(uy, ux))
                assert abs(tilt-sign*bay['included_angle_deg']/2) < 1e-6, 'SDF panel must be +/- half the included V angle'
                directions.append((ux,uy))
            dot = sum(a*b for a,b in zip(*directions))
            included = math.degrees(math.acos(max(-1,min(1,dot))))
            assert abs(included-bay['included_angle_deg']) < 1e-6, 'SDF included angle is wrong'
            print(f'PASS {variant} N{node}: actual SDF V included angle={included:.6f} deg (centerline +/- {included/2:.6f} deg)')
        for opening in config['wall_openings']:
            conveyor = next(c for c in config['conveyors'] if c['name'] == opening['conveyor'])
            assert abs(conveyor['yaw']) < 1e-12, 'Belts must run horizontally along X'
            assert conveyor['x']-conveyor['length_m']/2 < opening['wall_x_m'] < conveyor['x']+conveyor['length_m']/2
            # Sample the belt/rail cross-section through the opening, not merely its center.
            for dy in (-conveyor['width_m']/2-.014, 0, conveyor['width_m']/2+.014):
                for z in (conveyor['belt_center_z_m']-.04, conveyor['belt_center_z_m']+.0125):
                    for pose, size in wall_collisions:
                        shape = (*pose, size[0], size[1])
                        if abs(z-pose[2]) <= size[2]/2:
                            assert distance_to_footprint(opening['wall_x_m'], conveyor['y']+dy, shape) > 1e-7, 'Wall blocks conveyor window'
            if variant == 'logitle_detailed':
                assert conveyor['name']+'_wall_pass_through' in names
                assert conveyor['omx']+'_follower_arm' in names
                arm = next(e for e in config['equipment'] if e['name'] == conveyor['omx'])
                assert arm['y']-conveyor['y'] > conveyor['width_m']/2+.06, 'OMX base must be above the belt (+Y)'
                assert math.isclose(math.cos(arm['yaw']), -1, abs_tol=1e-9) and abs(math.sin(arm['yaw'])) < 1e-9, 'OMX must face down toward the belt (yaw=pi)'
        assert len(footprints) == data['collision_boxes']
        metadata, width, height, pixels = read_map(root / 'maps' / (variant + '.yaml'))
        assert metadata['origin'] == report['source_map_origin']
        assert [width, height] == data['map_size_pixels']
        resolution = metadata['resolution']
        ox, oy, _ = metadata['origin']
        # Independently read SDF footprints, then verify every pixel against that geometry.
        for row in range(height):
            y = oy + (height - row - 0.5) * resolution
            for col in range(width):
                x = ox + (col + 0.5) * resolution
                intersects = any(distance_to_footprint(x, y, shape) <= resolution / math.sqrt(2)
                                 for shape in footprints)
                assert (pixels[row * width + col] == 0) == intersects, (variant, row, col)
        minimum = math.inf
        samples = 0
        for feature in graph['features']:
            props = feature['properties']
            if 'startid' not in props:
                continue
            a, b = nodes[str(props['startid'])], nodes[str(props['endid'])]
            count = max(1, math.ceil(math.dist(a, b) / 0.005))
            for i in range(count + 1):
                t = i / count
                x, y = a[0] + (b[0]-a[0])*t, a[1] + (b[1]-a[1])*t
                col, row = math.floor((x-ox)/resolution), height-1-math.floor((y-oy)/resolution)
                assert 0 <= col < width and 0 <= row < height
                assert pixels[row*width+col] == 254, f'Route {props["id"]} is not in free map space'
                minimum = min(minimum, *(distance_to_footprint(x, y, shape) for shape in footprints))
                samples += 1
        assert minimum >= config['route_check_radius_m'] + resolution / math.sqrt(2), minimum
        assert abs(minimum - data['minimum_route_center_clearance_m']) < 1e-7
        print(f'PASS {variant}: SDF parsed; {len(footprints)} collision boxes; '
              f'{width*height} map pixels checked; {samples} route samples; clearance={minimum:.4f} m')
    print('PASS V included angles measured from SDF, horizontal wall-through conveyors, clear windows, OMX above each belt facing down')
    print('PASS source hashes, route coordinates, launch syntax, floor contact plane and visual/collision agreement')
    print('NOT CHECKED HERE: gz sdf schema, Gazebo dynamics, ROS launch, lidar and Nav2 runtime')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    validate(parser.parse_args().root.resolve())
