# Logitle Gazebo 환경

Ubuntu 24.04 / ROS 2 Jazzy / Gazebo Sim Harmonic용 폼보드 물류 실습장입니다.
사진의 외형을 참고하고 제공된 `logitle_map.yaml`, `logitle_map.pgm`,
`logitle_route_grid.geojson`의 좌표를 기준으로 구성했습니다.

## 먼저 실행

이 저장소 또는 아래 `gazebo_ws` 폴더를 Ubuntu PC로 복사합니다.
아래 설치는 필요한 패키지가 없을 때 한 번 실행합니다. Gazebo Classic의 `gazebo_ros`는 사용하지 않습니다.

```bash
sudo apt update
sudo apt install ros-jazzy-ros-gz ros-jazzy-nav2-map-server ros-jazzy-nav2-lifecycle-manager ros-jazzy-rviz2 python3-colcon-common-extensions
source /opt/ros/jazzy/setup.bash

# 이 프로젝트의 gazebo_ws 디렉터리에서 실행
colcon build --symlink-install --packages-select logitle_sim_world
source install/setup.bash
ros2 launch logitle_sim_world arena.launch.py
```

Gazebo에 벽·타일 바닥·경로 테이프·단순 OMX/컨베이어가 표시됩니다.
RViz에는 같은 좌표의 지도 `/map`이 표시됩니다. map_server의 lifecycle 활성화는 launch에서 처리합니다.
로봇은 포함하지 않았으므로 기존 AMR의 Gazebo 모델을 별도로 spawn해야 합니다.
`ros2 launch`를 실행할 때마다 `source install/setup.bash`를 적용한 셸을 사용합니다.

장비 없이 벽과 바닥만 사용할 경우:

```bash
ros2 launch logitle_sim_world arena.launch.py detailed:=false
```

GUI 없이 서버만 실행할 경우:

```bash
ros2 launch logitle_sim_world arena.launch.py headless:=true rviz:=false
```

ROS 없이 Gazebo 월드만 여는 것도 가능합니다. SDF는 원격 Fuel 모델과 외부 mesh를 요구하지 않습니다.

```bash
gz sim -r src/logitle_sim_world/worlds/logitle_detailed.sdf
```

## 지도 크기와 좌표

- 원본 PGM: 95 × 48 pixels, 해상도 0.05m → 이미지 전체 4.75 × 2.40m.
- 바깥 미확인 여백을 제외한 벽 중심선 범위: x=-0.503~2.197m, y=-0.672~0.878m.
- 벽 중심선 경계 상자: 2.70 × 1.55m. 위쪽 단차와 도킹부 때문에 내부가 직사각형 전체를 차지하지는 않습니다.
- 원점: `[-1.928, -1.147, 0]`, 바닥 높이: z=0, 중력: -Z.
- `map` 좌표의 x/y와 Gazebo world x/y를 동일하게 사용합니다.
- PGM 세로 픽셀 축은 아래로 증가하므로 좌표 변환에서 y축을 뒤집습니다.
- 원본 GeoJSON의 Node 13개 / 방향성 Edge 30개와 모든 좌표를 그대로 복사했습니다.
- GeoJSON에 EPSG:3857 표시가 있지만 이 프로젝트의 값은 로컬 미터 좌표로 사용합니다. 위경도 변환하지 않습니다.
- 원본 지도는 `source_maps/`에 그대로 보관했습니다. 원본 PGM은 16-bit P5 파일입니다.

벽의 두께를 사진에 맞춰 1cm로 가정하고, 외곽은 5cm 래스터를 참고해 연속 패널로 근사했습니다.
상단 왼쪽 모서리는 원본 래스터의 계단식 윤곽을 생략하고, 실물 사진을 기준으로
외곽 상단 모서리에서 첫 V자의 윗부분까지 x=-0.328m의 일자 벽으로 연결했습니다.
사용자의 정정에 따라 도킹부 3곳은 짧은 평면이 없는 **내각 총합 45도인 V자**로 구성했습니다.
꼭짓점에서 +X 방향 중심선을 기준으로 위쪽 사면은 +22.5도, 아래쪽 사면은 -22.5도입니다.
각 V자 중심은 N0/N1/N2의 y좌표에 맞추고 깊이를 0.175m로 가정했습니다.
입구 폭은 `2 × 깊이 × tan(내각 / 2)`로 계산하며 현재 약 0.145m입니다.
`docs/docking_v_detail.png`에 세 V자의 형상을 표시했습니다. 그림의 각도 문구는 생략했습니다.
이 부분은 원본 래스터를 그대로 복사한 형상이 아니라 실물 설명에 맞춘 보정입니다.
전체를 3 × 1.5m로 강제로 늘리면 기존 경로 좌표가 달라지므로 비율을 늘리지 않았습니다.

새 지도는 **생성된 충돌 형상에서 다시 계산한 1cm 해상도 / 8-bit PGM**입니다.
외부는 unknown(205), 내부는 free(254), 벽·장비는 occupied(0)입니다.
SDF에 넣은 형상 전체의 평면 투영을 보수적으로 지도에 반영합니다.
실제 scan 높이에서 보이지 않는 낮은 부품이나 높은 팔도 정적 장애물로 포함될 수 있습니다.
컨베이어 개구부에도 아래턱과 위쪽 벽이 남아 있어 2D 지도에는 그 투영이 점유로 표시됩니다.
Gazebo의 3D 개구부는 실제로 열려 있으며 벨트와 측면 레일이 벽을 관통하지 않도록 검사합니다.

| 월드 | 함께 사용할 Nav2 지도 |
| --- | --- |
| `worlds/logitle.sdf` | `maps/logitle.yaml` |
| `worlds/logitle_detailed.sdf` | `maps/logitle_detailed.yaml` |

기존 원본 PGM은 얇은 새 벽이나 추가 장비와 완전히 일치하지 않으므로 이 월드에서는 위의 짝을 사용합니다.
기존 FMS 지도도 바꾸려면 새 지도 PGM/YAML을 FMS의 `maps/`에 복사하고 `FMS_MAP_YAML`로 선택해야 합니다.
이 패키지는 기존 서버의 지도 선택 설정을 변경하지 않습니다.

## 물리와 재질

`config/arena.json`의 값은 사진과 사용자 설명을 반영한 초기 추정치입니다.

| 항목 | 초기값 | 의미 |
| --- | --- | --- |
| 물리 엔진 | DART | Gazebo Harmonic Physics system에서 명시적으로 선택 |
| 물리 계산 간격 | 0.001s | 1ms 접촉 계산 |
| 중력 | 9.80665m/s² | 실제 중력 근사 |
| 바닥 마찰 mu / mu2 | 0.8 / 0.8 | 매끄러운 타일에서 고무 바퀴의 접지력을 가정 |
| 바닥 slip1 / slip2 | 0 / 0 | 의도적인 추가 미끄러짐 없음 |
| 반발계수 | 0 | 충돌 시 튀는 효과 억제 |
| 벽 높이 / 두께 | 0.40m / 0.01m | 폼보드 추정 치수 |
| 벽 마찰 | 0.4 | 초기 추정값 |
| 타일 크기 | 0.30m | 시각 표현용 추정값 |

바닥은 한 장의 평평한 충돌 형상입니다. 타일 줄눈과 흰 테이프는 visual만 있고 collision이 없어
로봇이 걸리거나 바퀴가 튀지 않습니다. 기본 벽은 흰색이며 고정된 강체로 설정했습니다.
폼보드가 휘거나 찢어지거나 밀려 넘어지는 변형은 포함하지 않습니다.

`mu=0.8`은 실측값이 아닙니다. 실제 미끄러짐은 바닥과 **로봇 바퀴의 접촉 설정**, 질량·관성,
바퀴 반경·간격, 속도·가속도 및 제어기에도 달려 있습니다. 바닥값 하나로 드리프트가 없다고 보장하지 않습니다.
사용할 로봇 SDF/URDF의 구동 바퀴에도 mu/mu2를 0.8~1.0 정도의 초기값으로 맞추고,
캐스터 접촉 마찰과 질량·관성을 확인한 뒤 실측 주행과 비교하세요. 값을 무조건 크게 올리지 마세요.
DART는 SDF의 `<surface><friction><ode>`에 들어 있는 mu/mu2/slip 값을 읽습니다.
ODE solver의 kp/kd/CFM을 설정한 것과 혼동하지 마세요.

## 사진에서 재현한 범위

- 폼보드 외벽과 충전부 3곳의 내각 45도 V자 윤곽(중심선 기준 ±22.5도).
- 회색 타일 바닥, 흰색 주행선, 합류 대각선.
- 검정색 장비 4개는 모두 OMX 팔로워암으로 표현했습니다. 낮은 베이스, 관절, 두 팔 링크, 집게가 있습니다.
- N5/N6 측에는 OMX1/OMX2를 배치했습니다.
- N3/N4 측에는 +X 방향의 가로 컨베이어 2개를 배치했습니다. 각각 벽 안에서 밖까지 이어집니다.
- 평면도에서 각 컨베이어의 **위쪽(+Y)**에 OMX3/OMX4를 하나씩 분리 배치했습니다.
  팔은 `yaw=π`로 돌려 아래쪽(-Y)의 담당 벨트를 향합니다. 벨트 위에 베이스를 올리지 않습니다.
- 장비의 위치·치수는 추정이며 팔과 컨베이어는 고정된 장애물입니다.

컨베이어는 길이 0.62m, 폭 0.13m, 중심 높이 0.175m로 가정했습니다.
벽 개구부는 폭 0.18m, 높이 범위 z=0.105~0.27m입니다.
벽은 개구부의 아래턱·위판·양옆 판으로 나누어 만들며, 구멍을 가리는 통짜 collision을 남기지 않습니다.
기본형(`detailed:=false`)도 같은 V자와 개구부를 사용하며 OMX와 컨베이어만 생략합니다.

실제 OMX 관절 제어, MQTT 작업 처리, PrecisionDock, ArUco 인식 서버는 이 환경에 포함하지 않습니다.
사진 속 ArUco 마커를 인식 가능한 텍스처로 복원한 것도 아닙니다.
기존 AMR·OMX 패키지의 시뮬레이션 컨트롤러가 필요하면 별도로 연결해야 합니다.

## 기존 로봇 / Nav2 연결

월드만 켜고 본인의 로봇 bringup에서 map_server와 RViz를 켜는 경우 중복 실행을 피합니다.

```bash
ros2 launch logitle_sim_world arena.launch.py map_server:=false rviz:=false
```

같은 셸에서가 아니라 별도 터미널의 로봇/Nav2 launch에 다음 값을 적용합니다.

- `use_sim_time:=true` (robot_state_publisher, Nav2, AMCL 등 포함).
- Gazebo physics의 z=0이 바닥입니다. 로봇 모델 원점의 바퀴 접지 높이를 확인하여 spawn합니다.
- 초기 위치 예시: robot1 `(-0.15514055, 0.36216152)`, robot2 `(-0.15514055, -0.01446213)`,
  robot3 `(-0.15514055, -0.42554349)`. 초기 yaw는 +X 방향(0rad)을 제안합니다.
- map 파일: `$(ros2 pkg prefix --share logitle_sim_world)/maps/logitle_detailed.yaml`.
- AMCL 초기 위치는 실제 spawn 좌표와 일치시킵니다. AMCL과 별도로 고정 `map→odom`을 발행하지 않습니다.
- `/clock`은 이 환경 launch에서 Gazebo→ROS 단방향으로 전달합니다. 이미 다른 clock bridge가 있으면 하나만 사용합니다.
- scan/odom/TF/cmd_vel bridge는 로봇 패키지가 담당해야 합니다. 이 환경의 bridge는 `/clock`만 연결합니다.

Nav2 기본 bringup을 직접 사용하는 예시입니다. **로봇의 scan/odom/TF와 전용 Nav2 params가 이미 준비되어 있어야 합니다.**

```bash
ros2 launch nav2_bringup bringup_launch.py use_sim_time:=true \
  map:="$(ros2 pkg prefix --share logitle_sim_world)/maps/logitle_detailed.yaml" \
  params_file:=/absolute/path/to/your/nav2_params.yaml
```

상세형에서 계산된 경로 중심선의 최소 장애물 거리는 약 0.174m입니다. 반경 0.10m 로봇이면 약 7.4cm 여유입니다.
실제 적재 트레이와 로봇 외곽이 더 넓으면 footprint와 inflation 설정을 함께 확인해야 합니다.
이 수치는 직선 경로의 원형 외곽 검사이며 회전 시 사각형 트레이의 swept footprint를 보증하지 않습니다.
FMS의 `simulation` 모드는 기존 메모리 기반 mock이므로 Gazebo 로봇을 자동 제어하지 않습니다.
Gazebo와 FMS를 통합하려면 기존 ROS 명령 경로를 사용하고 namespace/Nav2 액션/pose/Zenoh 발견도 연결해야 합니다.

## 치수 또는 마찰 바꾸기

`config/arena.json`을 수정한 뒤, 패키지 원본 디렉터리에서 실행합니다.
생성기는 Python 표준 라이브러리만 사용합니다.

```bash
python3 scripts/generate_world.py
python3 scripts/validate_assets.py
```

- `wall_vertices_source_pixels`: 원본 95 × 48 이미지의 왼쪽 위 기준 패널 중심선 꼭짓점.
- `docking_bays`: V자 깊이, 벽 기준 x좌표, 각 도킹부의 기준 Node.
  `included_angle_deg=45`는 두 사면 사이의 내각이며 각 사면의 중심선 각도는 그 절반인 22.5도입니다.
- `wall_height_m`, `wall_thickness_m`: 벽 치수.
- `equipment`: OMX 팔로워암 4개의 map 좌표·방향.
- `conveyors`: 가로 컨베이어 2개의 위치·크기 및 담당 OMX. `yaw=0`이 가로 +X 방향입니다.
- `wall_openings`: 컨베이어별 벽 개구부의 폭·바닥 높이·윗면 높이.
- `floor_friction`: 바닥 마찰, `floor_restitution`: 반발, `physics_step_s`: 물리 간격.
- `route_check_radius_m`: 생성 시 검증할 원형 로봇 반경. 벽/장비와 간섭하면 생성기가 실패합니다.

이후 workspace에서 다시 `colcon build --symlink-install --packages-select logitle_sim_world`하고
월드와 map_server를 재실행합니다. 월드 실행 중 JSON만 변경해도 현재 시뮬레이션에는 적용되지 않습니다.
`docs/geometry_report.json`에는 원본 SHA256, 좌표 경계, 충돌 형상, 최소 여유 거리와 추정 항목이 기록됩니다.

## Ubuntu에서 실행 검증

```bash
gz sdf -k src/logitle_sim_world/worlds/logitle.sdf
gz sdf -k src/logitle_sim_world/worlds/logitle_detailed.sdf
ros2 topic echo /clock --once
ros2 lifecycle get /map_server
ros2 topic echo /map --once --qos-durability transient_local
```

`map_server`는 `active`여야 합니다. `gz sim`은 `-r`로 시작하므로 시뮬레이션 시간이 진행합니다.
주행 검증은 로봇을 spawn한 뒤 실제로 1m 직진·정지·회전시키고,
wheel odometry와 Gazebo 실제 이동 거리·횡방향 편차를 비교하여 수행합니다.

생성 환경은 Windows이고 ROS/Gazebo 실행 파일이 없어 실제 물리 실행은 검증하지 못했습니다.
검증 스크립트는 XML 구조, source hash, 지도 전체 픽셀과 SDF 형상 일치,
경로의 지도 free 영역 여부와 장애물 간격, 실제 SDF 사면에서 측정한 V자의 내각과 중심선 각도, 벨트 단면의 개구부 통과,
컨베이어 위쪽의 OMX 배치와 벨트를 향하는 반대 방향도 검사합니다. `gz sdf -k`와 물리 엔진 검증을 대체하지 않습니다.

참고한 공식 문서와 소스:

- [Harmonic SDF world](https://gazebosim.org/docs/harmonic/sdf_worlds/)
- [Jazzy ros_gz_bridge](https://github.com/gazebosim/ros_gz/blob/jazzy/ros_gz_bridge/README.md)
- [DART의 SDF 마찰값 처리](https://github.com/gazebosim/gz-physics/blob/gz-physics7/dartsim/src/SDFFeatures.cc)
