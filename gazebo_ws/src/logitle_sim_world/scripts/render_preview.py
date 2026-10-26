#!/usr/bin/env python3
"""Optional offline geometry illustration: requires matplotlib (not a Gazebo screenshot)."""

import json
import math
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import to_rgb
from matplotlib.patches import Polygon as Polygon2D
import numpy as np


root = Path(__file__).resolve().parents[1]
report = json.loads((root / 'docs/geometry_report.json').read_text(encoding='utf-8'))
graph = json.loads((root / 'routes/logitle_route_grid.geojson').read_text(encoding='utf-8'))
nodes = {str(f['properties']['id']): f['geometry']['coordinates'][:2]
         for f in graph['features'] if f['geometry']['type'] == 'Point'}
footprints = report['variants']['logitle_detailed']['footprints']


def corners(shape):
    c, s = math.cos(shape['yaw']), math.sin(shape['yaw'])
    result = []
    for x, y in [(-1, -1), (1, -1), (1, 1), (-1, 1)]:
        dx, dy = x * shape['sx']/2, y * shape['sy']/2
        result.append((shape['x'] + c*dx-s*dy, shape['y']+s*dx+c*dy))
    return result


def color(shape):
    return ('#f0f0ec' if shape['name'].startswith('panel') else '#146d43' if 'belt' in shape['name']
            else '#9ca3aa' if shape['name'].startswith('conveyor') else '#272c32')


def vertices_3d(shape):
    sx,sy,sz = shape['size']
    roll,yaw = shape['roll'],shape['yaw']
    cr,sr,cy,syaw = math.cos(roll),math.sin(roll),math.cos(yaw),math.sin(yaw)
    result = []
    for zsign in (-1,1):
        for xsign,ysign in [(-1,-1),(1,-1),(1,1),(-1,1)]:
            x,y,z = xsign*sx/2,ysign*sy/2,zsign*sz/2
            ry,rz = cr*y-sr*z,sr*y+cr*z
            result.append((shape['x']+cy*x-syaw*ry, shape['y']+syaw*x+cy*ry, shape['z']+rz))
    return result


def rasterize_geometry(faces, colors, width=1600, height=1100):
    """Orthographic triangle rasterization with per-pixel depth (no painter ordering)."""
    azimuth, elevation = math.radians(-60), math.radians(57)
    toward_camera = np.array([math.cos(elevation)*math.cos(azimuth),
                              math.cos(elevation)*math.sin(azimuth), math.sin(elevation)])
    camera_right = np.array([-math.sin(azimuth), math.cos(azimuth), 0])
    camera_up = np.cross(toward_camera, camera_right)
    basis = np.column_stack((camera_right, camera_up, toward_camera))
    projected = [np.asarray(face, dtype=float) @ basis for face in faces]
    points = np.concatenate(projected)
    minimum, maximum = points[:,:2].min(axis=0), points[:,:2].max(axis=0)
    center = (minimum+maximum)/2
    scale = min((width-80)/(maximum[0]-minimum[0]), (height-80)/(maximum[1]-minimum[1]))
    pixels = np.full((height,width,3), (245,247,250), dtype=np.uint8)
    depth = np.full((height,width), -np.inf)
    light = np.array([-.4,-.5,1.0])
    light /= np.linalg.norm(light)
    for face, screen, color_hex in zip(faces, projected, colors):
        screen = screen.copy()
        screen[:,0] = (screen[:,0]-center[0])*scale + width/2
        screen[:,1] = -(screen[:,1]-center[1])*scale + height/2
        face = np.asarray(face, dtype=float)
        normal = np.cross(face[1]-face[0],face[2]-face[0])
        magnitude = np.linalg.norm(normal)
        if magnitude < 1e-12:
            continue
        shade = .72 + .28*abs(np.dot(normal/magnitude,light))
        rgb = np.round(np.array(to_rgb(color_hex))*shade*255).astype(np.uint8)
        for indices in ((0,1,2),(0,2,3)):
            triangle = screen[list(indices)]
            x0,y0,z0 = triangle[0]
            x1,y1,z1 = triangle[1]
            x2,y2,z2 = triangle[2]
            denominator = (y1-y2)*(x0-x2)+(x2-x1)*(y0-y2)
            if abs(denominator) < 1e-10:
                continue
            xmin = max(0,math.floor(min(x0,x1,x2)))
            xmax = min(width-1,math.ceil(max(x0,x1,x2)))
            ymin = max(0,math.floor(min(y0,y1,y2)))
            ymax = min(height-1,math.ceil(max(y0,y1,y2)))
            if xmin > xmax or ymin > ymax:
                continue
            xx,yy = np.meshgrid(np.arange(xmin,xmax+1)+.5,np.arange(ymin,ymax+1)+.5)
            w0 = ((y1-y2)*(xx-x2)+(x2-x1)*(yy-y2))/denominator
            w1 = ((y2-y0)*(xx-x2)+(x0-x2)*(yy-y2))/denominator
            w2 = 1-w0-w1
            z = w0*z0+w1*z1+w2*z2
            region = depth[ymin:ymax+1,xmin:xmax+1]
            visible = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9) & (z > region+1e-10)
            region[visible] = z[visible]
            pixels[ymin:ymax+1,xmin:xmax+1][visible] = rgb
    return pixels


fig = plt.figure(figsize=(15, 7.3), facecolor='#f5f7fa')
ax = fig.add_subplot(121)
ax.set_facecolor('#f5f7fa')
all_faces, all_colors = [], []
for i in range(12):
    for j in range(6):
        x, y = -.65 + i*.3, -.8 + j*.3
        all_faces.append([(x,y,0), (x+.3,y,0), (x+.3,y+.3,0), (x,y+.3,0)])
        all_colors.append('#606267' if (i+j)%2 else '#64666b')
for shape in footprints:
    vertices = vertices_3d(shape)
    faces = [[vertices[i] for i in indices] for indices in
             [(0,1,2,3), (4,5,6,7), (0,1,5,4), (1,2,6,5), (2,3,7,6), (3,0,4,7)]]
    all_faces.extend(faces)
    all_colors.extend([color(shape)] * len(faces))
seen = set()
for feature in graph['features']:
    p = feature['properties']
    if 'startid' not in p:
        continue
    key = tuple(sorted((str(p['startid']), str(p['endid']))))
    if key in seen:
        continue
    seen.add(key)
    a, b = nodes[key[0]], nodes[key[1]]
    length = math.dist(a,b)
    dx,dy = -(b[1]-a[1])/length*.009, (b[0]-a[0])/length*.009
    all_faces.append([(a[0]+dx,a[1]+dy,.005), (a[0]-dx,a[1]-dy,.005),
                      (b[0]-dx,b[1]-dy,.005), (b[0]+dx,b[1]+dy,.005)])
    all_colors.append('#eeeadf')
ax.imshow(rasterize_geometry(all_faces,all_colors))
ax.set_axis_off()
ax.set_title('3D geometry preview', color='#1d2a3d', fontsize=15, fontweight='bold', pad=12)

ax2 = fig.add_subplot(122)
ax2.set_facecolor('#fafbfc')
ax2.add_patch(Polygon2D(report['wall_polygon_m'], facecolor='#d7d9dc', edgecolor='none'))
for shape in footprints:
    ax2.add_patch(Polygon2D(corners(shape), facecolor=color(shape), edgecolor='#7b838f', lw=0.7))
for a_id, b_id in seen:
    a, b = nodes[a_id], nodes[b_id]
    ax2.plot([a[0], b[0]], [a[1], b[1]], c='white', lw=2, zorder=3)
for node, (x,y) in nodes.items():
    ax2.plot(x, y, 'o', ms=5, c='#2878bd', zorder=4)
    offset = (4,9) if node not in ('3','4') else (6,-14)
    ax2.annotate('N'+node, (x,y), textcoords='offset points', xytext=offset, fontsize=9,
                 color='#173f61', fontweight='bold', zorder=5)
ax2.set_aspect('equal')
ax2.set(xlim=(-.7,2.85), ylim=(-.85,1.02), xlabel='map x (m)', ylabel='map y (m)')
for opening in report['wall_openings']:
    conveyor = next(c for c in report['conveyors'] if c['name']==opening['conveyor'])
    x,y = opening['wall_x_m'],conveyor['y']
    ax2.plot([x,x],[y-opening['width_m']/2,y+opening['width_m']/2], color='#e99524',lw=3,ls='--',zorder=6)
    ax2.annotate('', xy=(2.73,y), xytext=(2.56,y), arrowprops={'arrowstyle':'->','color':'#146d43'},zorder=6)
for equipment in report['equipment']:
    x,y = equipment['x'],equipment['y']
    label_offset = (-45,-3) if equipment['role']=='workstation' else (-27,-18)
    ax2.annotate(equipment['name'].upper(), (x,y), xytext=label_offset, textcoords='offset points',
                 fontsize=8,color='#272c32',fontweight='bold',zorder=7)
ax2.set_title('Original route coordinates / reconstructed walls', fontsize=13, color='#1d2a3d', pad=14)
ax2.grid(alpha=.15)
for spine in ax2.spines.values():
    spine.set_color('#c5ccd5')
fig.suptitle('LOGITLE  |  Foamboard logistics arena', x=.05, ha='left', y=.96,
             fontsize=20, fontweight='bold', color='#18243a')
fig.text(.05, .07, '2.70 x 1.55 m wall bounds  |  40 cm walls  |  13 nodes / 30 directed edges', color='#475a70', fontsize=11)
fig.text(.05, .035, 'Illustration generated from SDF geometry. Equipment and panel thickness are estimates. Gazebo runtime not verified.',
         color='#69788b', fontsize=9)
fig.subplots_adjust(left=.04,right=.97,bottom=.15,top=.85,wspace=.18)
fig.savefig(root / 'docs/arena_preview.png', dpi=145)
print(root / 'docs/arena_preview.png')

# Geometry-only close-up; angle annotations were removed at the user's request.
detail, views = plt.subplots(1,2,figsize=(11,4.5),facecolor='#f5f7fa')
left,right = views
left.set_facecolor('#f5f7fa')
left.add_patch(Polygon2D(report['wall_polygon_m'],facecolor='#e2e5e8',edgecolor='#505e6d',lw=2))
for node in report['docking_bays']['node_ids']:
    x,y = nodes[node]
    left.plot(x,y,'o',color='#2878bd')
    left.annotate('N'+node,(x,y),xytext=(5,3),textcoords='offset points',fontsize=10)
left.set(xlim=(-.57,-.04),ylim=(-.71,.95),xlabel='map x (m)',ylabel='map y (m)')
left.set_aspect('equal')
left.set_title('Straight upper corner and three V sections',fontsize=12)
left.grid(alpha=.15)
bay=report['docking_bays']
tip=(bay['shoulder_x_m']-bay['depth_m'],nodes['1'][1])
index=next(i for i,p in enumerate(report['wall_polygon_m']) if math.dist(p,tip)<1e-9)
lower,upper=report['wall_polygon_m'][index-1],report['wall_polygon_m'][index+1]
for shoulder in (lower,upper):
    right.plot([tip[0],shoulder[0]],[tip[1],shoulder[1]],lw=4,color='#505e6d')
right.plot([tip[0],bay['shoulder_x_m']+.015],[tip[1],tip[1]],'--',color='#2878bd',lw=1.5)
right.text(tip[0]+.11,tip[1]-.105,'Dashed line: V centerline (+X)',ha='center',fontsize=11,color='#2878bd')
right.set(xlim=(tip[0]-.025,bay['shoulder_x_m']+.07),ylim=(tip[1]-.13,tip[1]+.13))
right.set_aspect('equal')
right.set_axis_off()
detail.suptitle('Docking wall layout',fontsize=17,fontweight='bold',color='#18243a')
detail.tight_layout(rect=(0,0,1,.91))
detail.savefig(root/'docs/docking_v_detail.png',dpi=150)
print(root/'docs/docking_v_detail.png')
