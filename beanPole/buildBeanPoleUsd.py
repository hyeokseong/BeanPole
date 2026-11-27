# -*- coding: utf-8 -*-
"""
[요약]
BeanPole USD 모듈 — USD 모델링(high/low) 불러오기, 부품 바운딩박스, 그룹 constraint, 메쉬/USD 모드 전환.

[설명]
buildBeanPole.py 의 동반 파일(선택)이다. 이 파일이 없으면 USD 관련 기능만 비활성화되고
기존 메쉬 방식 기능은 그대로 동작한다.

  - 파일: 상위 USD(예: .../model/model.usd)를 입력하면 같은 폴더의 버전 폴더(v001, v002 …) 중
    선택한 버전(기본: 최신)에서 high 모델(*.high_geom.usd)과 low 모델(*.low_geom.usd)을 찾아 불러온다.
    (버전 폴더 안의 파일이나 버전 폴더 자체를 입력해도 됨)
  - 구조: geom 파일의 최상위 prim(예: carC_model_GRP)이 그대로 모델 그룹이 되고, 그 아래 구조도 원본과 같다.
    low 쪽 노드 이름에 low 토큰이 없으면 사내 규칙대로 마지막 토큰 앞에 low 를 넣는다.
  - USD 모드: Mesh prim 하나하나를 pxrUsdReferenceAssembly(Collapsed) 부품으로 만들고,
    자식 pxrUsdProxyShape 의 Draw Purpose 를 high=Render / low=Proxy 로 켠다.
  - 메쉬 모드: 같은 geom 파일을 사내 import 툴과 같은 방식으로 불러온다 — pxrUsd 의 usdImport
    (shadingMode none/default)로 통째로 불러온 뒤, 사내 툴의 후처리처럼 shape 마다 MaterialSet
    (userProperties:MaterialSet)과 USD_ATTR_subdivisionScheme(Mesh subdivisionScheme)을 붙인다.
  - 바운딩박스: Assembly 노드는 cmds.xform(bb) 값이 0 이므로 pxr.UsdGeom.BBoxCache 로 계산한다.
  - Constraint: 조인트 1개 + 그룹(또는 부품)들을 선택해 maintainOffset parentConstraint +
    scaleConstraint(place_CON.initScale 스케일 반영)를 건다. low 그룹의 대응 노드에도 자동으로 건다.
    연결 기록은 driver 노드의 beanPoleUsdTargets 어트리뷰트(JSON)에 남긴다.
  - 모드 전환: 컨트롤러/조인트는 그대로 두고 모델링과 그 연결(skinCluster / constraint)만 삭제한 뒤
    반대 모드로 다시 불러온다. 삭제 전 constraint(driver 1개짜리)와 강체 skinCluster 를 "대상 이름 +
    driver 기준 오프셋 행렬"로 기록해 두었다가 양방향 모두 같은 오프셋으로 재연결하고(리그가 포즈를 잡고
    있어도 어긋나지 않음), 원래 부모(geometry_GRP)와 variant 연결(lodVisibility)도 복원한다.

툴이 만든 모델 그룹에는 beanPoleModelMode('usd'/'mesh'), beanPoleModelRole('high'/'low'),
beanPoleUsdFile(입력한 상위 USD 경로), beanPoleUsdVersion(불러온 버전) 어트리뷰트가 붙고,
씬 어디에 있든 이 어트리뷰트로 찾는다. 모드 전환은 기록된 버전 그대로 반대 모드로 불러온다.

[사용법]
직접 실행하지 않는다. buildBeanPole.py 가 같은 폴더에서 이 모듈을 임포트하여
BeanPole 창의 USD 그룹박스 버튼에서 호출한다.

    import buildBeanPole
    buildBeanPole.openUI()

UI 없이 직접 호출할 수도 있다.

    import buildBeanPoleUsd as bpUsd
    bpUsd.loadModel('/show/.../carC/model/model.usd', bpUsd.MODE_USD)          # 최신 버전
    bpUsd.loadModel('/show/.../carC/model/model.usd', bpUsd.MODE_MESH, 'v001')  # 버전 지정
    bpUsd.switchMode(bpUsd.MODE_MESH)
"""

# Import Python Modules
import json
import os
import re

# Import Maya Modules
import maya.cmds as cmds

import maya.api.OpenMaya as om  # 오프셋 행렬 계산용 (포즈와 무관한 재연결)

# Import USD Modules (Maya USD 플러그인과 함께 제공 — 없으면 USD 기능 비활성)
try:
    from pxr import Usd, UsdGeom
except ImportError:
    Usd = None
    UsdGeom = None

# Python 2/3 호환: Python 2 의 unicode 타입
try:
    _TEXT_TYPE = unicode  # noqa: F821 (Python 2)
except NameError:
    _TEXT_TYPE = str


VERSION = '3.07'  # buildBeanPole.VERSION 과 같아야 함 (다르면 UI 하단에 불일치 표시)

ASSEMBLY_TYPE = 'pxrUsdReferenceAssembly'
PROXY_SHAPE_TYPE = 'pxrUsdProxyShape'
ASSEMBLY_REPRESENTATION = 'Collapsed'

MODE_USD = 'usd'
MODE_MESH = 'mesh'
MODE_LABEL = {MODE_USD: 'USD', MODE_MESH: '메쉬'}

ROLE_HIGH = 'high'
ROLE_LOW = 'low'
ROLES = (ROLE_HIGH, ROLE_LOW)
ROLE_FILE_SUFFIX = {ROLE_HIGH: '.high_geom.usd', ROLE_LOW: '.low_geom.usd'}  # 버전 폴더 안 geom 파일 이름 끝
VERSION_PATTERN = re.compile(r'^v(\d+)$')                                   # 버전 폴더 이름 (v001 …)
# 부품 Draw Purpose (자식 pxrUsdProxyShape 어트리뷰트): high 는 Render, low 는 Proxy 만 그린다
ROLE_PURPOSE = {ROLE_HIGH: {'drawRenderPurpose': True, 'drawProxyPurpose': False},
                ROLE_LOW: {'drawRenderPurpose': False, 'drawProxyPurpose': True}}

MODE_ATTR = 'beanPoleModelMode'          # 모델 그룹: 'usd' / 'mesh'
ROLE_ATTR = 'beanPoleModelRole'          # 모델 그룹: 'high' / 'low'
FILE_ATTR = 'beanPoleUsdFile'            # 모델 그룹: 입력한 상위 USD 경로
VERSION_ATTR = 'beanPoleUsdVersion'      # 모델 그룹: 불러온 버전 폴더 이름 (v001 …)
TARGETS_ATTR = 'beanPoleUsdTargets'      # driver(조인트/컨트롤러): constraint 대상 이름 목록(JSON)

_STAGE_CACHE = {}


class UsdToolError(Exception):
    '''USD 기능에서 사용자에게 안내해야 하는 오류 (UI 가 메시지 창으로 표시)'''
    pass


# ----------------------------------------------------------------------
#  공용 헬퍼
# ----------------------------------------------------------------------
def _native(text):
    '''Python 2 의 unicode 문자열을 utf-8 str 로 바꾼다. (pxr C++ 바인딩은 str 만 받음)'''
    if text is None:
        return None
    if _TEXT_TYPE is not str and isinstance(text, _TEXT_TYPE):
        return text.encode('utf-8')
    return text


def _shortName(node):
    '''DAG 경로에서 짧은 이름만 돌려준다.'''
    return node.split('|')[-1]


def lowName(name):
    '''high 노드 이름을 low 이름으로 바꾼다 — 마지막 토큰 앞에 low 삽입 (사내 툴 규칙).
    이미 low 토큰이 있으면 그대로 돌려준다.
    예: carC_body_GRP -> carC_body_low_GRP, carC_tire_PLY -> carC_tire_low_PLY'''
    tokens = name.split('_')
    if 'low' in tokens:
        return name
    if len(tokens) < 2:
        return name + '_low'
    return '_'.join(tokens[:-1] + ['low', tokens[-1]])


def isAvailable():
    '''pxr(USD) 파이썬 모듈을 사용할 수 있는지 돌려준다.'''
    return Usd is not None


def _ensurePlugins():
    '''USD 관련 Maya 플러그인(mayaUsdPlugin / pxrUsd)이 로드되어 있지 않으면 로드를 시도한다.'''
    for plugin in ('mayaUsdPlugin', 'pxrUsd'):
        try:
            if not cmds.pluginInfo(plugin, q=True, loaded=True):
                cmds.loadPlugin(plugin, quiet=True)
        except Exception:
            pass  # 설치되지 않은 플러그인은 무시 (둘 중 하나만 있어도 됨)


def _requireUsd():
    '''pxr 모듈이 없으면 UsdToolError 를 발생시킨다.'''
    if not isAvailable():
        raise UsdToolError("USD(pxr) 모듈을 찾을 수 없습니다. Maya USD 플러그인을 확인해 주세요.")


def openStage(file_path, force=False):
    '''USD 스테이지를 열어 돌려준다. 같은 경로는 캐시를 재사용한다(force=True 면 다시 연다).'''
    _requireUsd()
    file_path = _native(file_path)
    if not file_path:
        raise UsdToolError("USD 파일 경로가 비어 있습니다.")
    stage = None if force else _STAGE_CACHE.get(file_path)
    if stage is None:
        try:
            stage = Usd.Stage.Open(file_path)
        except Exception as e:
            raise UsdToolError("USD 파일을 열 수 없습니다: {0}\n{1}".format(file_path, e))
        if not stage:
            raise UsdToolError("USD 파일을 열 수 없습니다: {0}".format(file_path))
        _STAGE_CACHE[file_path] = stage
    return stage


def _rootPrim(stage):
    '''geom 파일의 최상위 모델 prim(예: carC_model_GRP)을 돌려준다.
    defaultPrim 이 있으면 그것, 없으면 최상위 prim 이 하나일 때 그것. 판단할 수 없으면 UsdToolError.'''
    prim = stage.GetDefaultPrim()
    if prim:
        return prim
    children = list(stage.GetPseudoRoot().GetChildren())
    if len(children) == 1:
        return children[0]
    raise UsdToolError("USD 파일에 defaultPrim 이 없고 최상위 prim 이 {0}개라 모델 그룹을 정할 수 없습니다.".format(
        len(children)))


# ----------------------------------------------------------------------
#  버전 폴더 / geom 파일 찾기
# ----------------------------------------------------------------------
def _slash(path):
    '''경로 구분자를 / 로 통일한다. (Maya 어트리뷰트/USD 경로 표기 통일)'''
    return path.replace('\\', '/')


def _folderOf(path):
    '''경로가 폴더면 그대로, 파일이면 그 파일이 든 폴더를 돌려준다.'''
    path = os.path.normpath(path)
    return path if os.path.isdir(path) else os.path.dirname(path)


def pathVersion(path):
    '''경로가 버전 폴더(또는 그 안의 파일)를 가리키면 버전 이름(v001 …), 아니면 빈 문자열.'''
    if not path:
        return ''
    name = os.path.basename(_folderOf(path))
    return name if VERSION_PATTERN.match(name) else ''


def modelFolder(path):
    '''입력 경로에서 버전 폴더들이 들어 있는 모델 폴더를 돌려준다.
    상위 USD 파일(model.usd 등)이면 그 파일의 폴더, 버전 폴더 안의 파일이나 버전 폴더 자체면 한 단계 위 폴더.'''
    folder = _folderOf(path)
    if VERSION_PATTERN.match(os.path.basename(folder)):
        folder = os.path.dirname(folder)
    return folder


def listVersions(path):
    '''모델 폴더 아래 버전 폴더 이름 목록을 최신순(번호가 큰 순)으로 돌려준다. 없거나 읽을 수 없으면 빈 목록.'''
    if not path:
        return []
    folder = modelFolder(path)
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    found = []
    for name in names:
        match = VERSION_PATTERN.match(name)
        if match and os.path.isdir(os.path.join(folder, name)):
            found.append((int(match.group(1)), name))
    return [name for _, name in sorted(found, reverse=True)]


def geomFiles(path, version=None):
    '''입력 경로와 버전으로 불러올 geom 파일을 찾아 ({역할: 파일 경로}, 버전 이름) 을 돌려준다.
    버전을 지정하지 않으면 경로가 가리키는 버전, 그것도 없으면 최신 버전을 쓴다.
    high(*.high_geom.usd)는 필수이고 low(*.low_geom.usd)는 없으면 빠진다. 문제가 있으면 UsdToolError.'''
    if not path:
        raise UsdToolError("USD 파일 경로가 비어 있습니다.")
    if not os.path.exists(path):
        raise UsdToolError("경로를 찾을 수 없습니다: {0}".format(path))
    folder = modelFolder(path)
    versions = listVersions(path)
    if not versions:
        raise UsdToolError("{0} 아래에 버전 폴더(v001 등)가 없습니다.".format(_slash(folder)))
    version = version or pathVersion(path) or versions[0]
    if version not in versions:
        raise UsdToolError("버전 폴더를 찾을 수 없습니다: {0}".format(_slash(os.path.join(folder, version))))
    version_dir = os.path.join(folder, version)
    names = sorted(os.listdir(version_dir))
    files = {}
    for role in ROLES:
        matches = [n for n in names if n.endswith(ROLE_FILE_SUFFIX[role])]
        if len(matches) > 1:
            raise UsdToolError("{0} 에 *{1} 파일이 여러 개입니다: {2}".format(
                _slash(version_dir), ROLE_FILE_SUFFIX[role], ', '.join(matches)))
        if matches:
            files[role] = _slash(os.path.join(version_dir, matches[0]))
    if ROLE_HIGH not in files:
        raise UsdToolError("{0} 에서 high 모델 파일(*{1})을 찾을 수 없습니다.".format(
            _slash(version_dir), ROLE_FILE_SUFFIX[ROLE_HIGH]))
    return files, version


def isUsdNode(node):
    '''노드가 USD 부품(pxrUsdReferenceAssembly)인지 돌려준다.'''
    return bool(node) and cmds.objExists(node) and cmds.nodeType(node) == ASSEMBLY_TYPE


# ----------------------------------------------------------------------
#  바운딩박스
# ----------------------------------------------------------------------
def _transformPoint(point, m):
    '''Maya 월드 행렬(16개 값, row-major)로 점을 변환한다.'''
    x, y, z = point
    return (x * m[0] + y * m[4] + z * m[8] + m[12],
            x * m[1] + y * m[5] + z * m[9] + m[13],
            x * m[2] + y * m[6] + z * m[10] + m[14])


def computeWorldBBox(node):
    '''USD 부품 노드의 월드 바운딩박스 [minX, minY, minZ, maxX, maxY, maxZ] 를 돌려준다.
    pxr.UsdGeom.BBoxCache 로 prim 범위를 구한 뒤, 노드(와 부모 그룹)의 Maya 월드 행렬을 적용한다.
    계산할 수 없으면 None.'''
    if not isAvailable() or not isUsdNode(node):
        return None
    file_path = cmds.getAttr('{0}.filePath'.format(node))
    prim_path = cmds.getAttr('{0}.primPath'.format(node))
    if not file_path or not prim_path:
        return None
    try:
        stage = openStage(file_path)
    except UsdToolError:
        return None
    prim = stage.GetPrimAtPath(_native(prim_path))
    if not prim:
        return None
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render', 'proxy'])
    box = cache.ComputeWorldBound(prim).ComputeAlignedRange()
    if box.IsEmpty():
        return None
    mn, mx = box.GetMin(), box.GetMax()

    matrix = cmds.xform(node, q=True, ws=True, matrix=True)
    corners = [_transformPoint((x, y, z), matrix)
               for x in (mn[0], mx[0]) for y in (mn[1], mx[1]) for z in (mn[2], mx[2])]
    return [min(c[0] for c in corners), min(c[1] for c in corners), min(c[2] for c in corners),
            max(c[0] for c in corners), max(c[1] for c in corners), max(c[2] for c in corners)]


# ----------------------------------------------------------------------
#  모델 그룹 (모드/역할 판별 — 씬 어디에 있든 어트리뷰트로 찾음)
# ----------------------------------------------------------------------
def _getStringAttr(node, attr):
    '''노드의 문자열 어트리뷰트 값을 돌려준다. 없으면 빈 문자열.'''
    if not cmds.attributeQuery(attr, node=node, exists=True):
        return ''
    return cmds.getAttr('{0}.{1}'.format(node, attr)) or ''


def _setStringAttr(node, attr, value):
    '''노드에 문자열 어트리뷰트를 (없으면 만들어) 기록한다.'''
    if not cmds.attributeQuery(attr, node=node, exists=True):
        cmds.addAttr(node, ln=attr, dt='string')
    cmds.setAttr('{0}.{1}'.format(node, attr), value, type='string')


def findModelGroups():
    '''툴이 만든 모델 그룹(모드 어트리뷰트가 있는 노드)의 롱네임 목록을 돌려준다. (위치 무관)'''
    nodes = cmds.ls('*.{0}'.format(MODE_ATTR), objectsOnly=True, long=True, recursive=True) or []
    return sorted(set(nodes))


def modelRole(group):
    '''모델 그룹의 역할('high' / 'low')을 돌려준다. 역할 기록이 없는 구버전 그룹은 high 로 본다.'''
    return _getStringAttr(group, ROLE_ATTR) or ROLE_HIGH


def currentMode(groups=None):
    '''현재 씬의 모델링 모드('usd' / 'mesh')를 돌려준다. 툴로 불러온 모델링이 없으면 None.'''
    groups = findModelGroups() if groups is None else groups
    for node in groups:
        mode = _getStringAttr(node, MODE_ATTR)
        if mode in (MODE_USD, MODE_MESH):
            return mode
    return None


def currentFile(groups=None):
    '''현재 모델링의 원본(입력한 상위) USD 경로를 돌려준다. 없으면 빈 문자열.'''
    groups = findModelGroups() if groups is None else groups
    for node in groups:
        path = _getStringAttr(node, FILE_ATTR)
        if path:
            return path
    return ''


def currentVersion(groups=None):
    '''현재 모델링을 불러온 버전 폴더 이름을 돌려준다. 기록이 없으면(구버전 그룹) 빈 문자열.'''
    groups = findModelGroups() if groups is None else groups
    for node in groups:
        version = _getStringAttr(node, VERSION_ATTR)
        if version:
            return version
    return ''


def _tagGroup(group, mode, role, file_path, version):
    '''모델 그룹에 모드 / 역할 / 원본 USD 경로 / 버전을 기록한다.'''
    _setStringAttr(group, MODE_ATTR, mode)
    _setStringAttr(group, ROLE_ATTR, role)
    _setStringAttr(group, FILE_ATTR, file_path)
    _setStringAttr(group, VERSION_ATTR, version)


def _descendantMap(groups):
    '''groups 와 그 아래 transform(그룹/부품)의 {짧은 이름: 롱네임} 사전을 돌려준다.'''
    by_short = {}
    for group in groups:
        by_short.setdefault(_shortName(group), group)
        for node in cmds.listRelatives(group, ad=True, fullPath=True, type='transform') or []:
            by_short.setdefault(_shortName(node), node)
    return by_short


# ----------------------------------------------------------------------
#  불러오기
# ----------------------------------------------------------------------
def _createGroup(name, parent):
    '''빈 그룹(transform)을 만들고 parent 아래에 둔다. 롱네임을 돌려준다.'''
    node = cmds.createNode('transform', name=name, parent=parent) if parent \
        else cmds.createNode('transform', name=name)
    return cmds.ls(node, long=True)[0]


def _setDrawPurpose(node, role):
    '''USD 부품 아래 pxrUsdProxyShape 의 Draw Purpose 를 역할에 맞게 설정한다.
    (어트리뷰트는 Assembly 가 아니라 자식 CollapsedProxy 셰이프에 있음)'''
    shapes = cmds.listRelatives(node, ad=True, fullPath=True, type=PROXY_SHAPE_TYPE) or []
    for shape in shapes:
        for attr, value in ROLE_PURPOSE[role].items():
            if cmds.attributeQuery(attr, node=shape, exists=True):
                cmds.setAttr('{0}.{1}'.format(shape, attr), value)


def _createAssembly(name, file_path, prim_path, parent, role):
    '''USD 부품(pxrUsdReferenceAssembly) 노드를 만들고 parent 아래에 둔다. 롱네임을 돌려준다.'''
    node = cmds.assembly(name=name, type=ASSEMBLY_TYPE)
    cmds.setAttr('{0}.filePath'.format(node), file_path, type='string')
    cmds.setAttr('{0}.primPath'.format(node), prim_path, type='string')
    if parent:
        node = cmds.parent(node, parent)[0]
    node = cmds.ls(node, long=True)[0]
    try:
        cmds.assembly(node, edit=True, active=ASSEMBLY_REPRESENTATION)
    except Exception as e:
        print("[BeanPole] {0} 표시 방식({1}) 전환 실패: {2}".format(node, ASSEMBLY_REPRESENTATION, e))
    _setDrawPurpose(node, role)
    return node


def _buildHierarchy(prim, parent, file_path, role, parts):
    '''prim 의 자식들을 따라가며 그룹(Xform 등)은 transform 으로, Mesh 는 USD 부품 노드로 만든다.
    low 는 노드 이름에 low 를 넣는다.'''
    for child in prim.GetChildren():
        name = str(child.GetName())
        if role == ROLE_LOW:
            name = lowName(name)
        if child.IsA(UsdGeom.Mesh):
            parts.append(_createAssembly(name, file_path, str(child.GetPath()), parent, role))
        elif child.IsA(UsdGeom.Imageable) and child.GetChildren():
            group = _createGroup(name, parent)
            _buildHierarchy(child, group, file_path, role, parts)


def _groupName(stage, role):
    '''geom 파일의 최상위 prim 이름으로 모델 그룹 이름을 정한다. (low 는 low 토큰이 없으면 넣음)'''
    name = str(_rootPrim(stage).GetName())
    return lowName(name) if role == ROLE_LOW else name


def _loadUsdRole(file_path, role):
    '''USD 모드로 geom 파일 하나(high/low)를 불러온다: 최상위 prim 이름의 모델 그룹 아래에
    원본 구조대로 그룹/부품(Assembly)을 만든다. 부품이 하나도 없으면 None.'''
    stage = openStage(file_path, force=True)  # 파일이 갱신됐을 수 있으므로 새로 연다
    group = _createGroup(_groupName(stage, role), None)
    parts = []
    _buildHierarchy(_rootPrim(stage), group, file_path, role, parts)
    if not parts:
        cmds.delete(group)
        return None
    print("[BeanPole] USD {0} 부품 {1}개를 불러왔습니다. ({2})".format(role, len(parts), file_path))
    return group


def _renameLow(group):
    '''모델 그룹 아래 transform 이름에 low 를 넣는다. (깊은 노드부터 바꿔 경로가 깨지지 않게 함)'''
    nodes = cmds.listRelatives(group, ad=True, fullPath=True, type='transform') or []
    nodes.sort(key=lambda n: n.count('|'), reverse=True)
    for node in nodes:
        short = _shortName(node)
        new = lowName(short)
        if new != short:
            cmds.rename(node, new)


def _importGeom(file_path):
    '''geom 파일을 사내 import 툴과 같은 명령/옵션으로 불러온다.
    pxrUsd 의 usdImport(shadingMode none/default, assemblyRep 없음)를 쓰고, 없으면 mayaUSDImport 로 대신한다.'''
    if hasattr(cmds, 'usdImport'):
        cmds.usdImport(file=file_path, shadingMode=['none', 'default'], assemblyRep='')
    elif hasattr(cmds, 'mayaUSDImport'):
        print("[BeanPole] usdImport(pxrUsd) 가 없어 mayaUSDImport 로 불러옵니다.")
        cmds.mayaUSDImport(file=file_path)
    else:
        raise UsdToolError("usdImport / mayaUSDImport 명령을 찾을 수 없습니다. pxrUsd 또는 mayaUsdPlugin 을 확인해 주세요.")


def _addStringAttr(node, attr, nice_name, value):
    '''노드에 문자열 어트리뷰트를 만들고 값을 넣는다. 이미 있으면 건드리지 않는다. 새로 만들었으면 True.'''
    if cmds.attributeQuery(attr, node=node, exists=True):
        return False
    cmds.addAttr(node, ln=attr, dt='string', nn=nice_name)
    if value is not None:
        cmds.setAttr('{0}.{1}'.format(node, attr), value, type='string')
    return True


def _applyMeshAttrs(stage, roots):
    '''사내 import 툴의 후처리와 같게, 불러온 메쉬 shape 마다 USD 값을 어트리뷰트로 붙인다.
      - MaterialSet                : prim 의 userProperties:MaterialSet
      - USD_ATTR_subdivisionScheme : Mesh 의 subdivisionScheme (Nice Name: subdivisionScheme)
    prim 과 Maya 노드는 이름(짧은 이름)으로 짝짓는다. 붙인 shape 수를 돌려준다.'''
    nodes = _descendantMap(roots)
    count = 0
    for prim in stage.Traverse():
        if not prim.IsA(UsdGeom.Mesh):
            continue
        node = nodes.get(str(prim.GetName()))
        if not node:
            continue
        shapes = cmds.listRelatives(node, shapes=True, type='mesh', fullPath=True, noIntermediate=True) or []
        if not shapes:
            continue
        material = prim.GetAttribute('userProperties:MaterialSet')
        subdiv = UsdGeom.Mesh(prim).GetSubdivisionSchemeAttr().Get()
        added = _addStringAttr(shapes[0], 'MaterialSet', 'MaterialSet', material.Get() if material else None)
        added = _addStringAttr(shapes[0], 'USD_ATTR_subdivisionScheme', 'subdivisionScheme', subdiv) or added
        if added:
            count += 1
    return count


def _loadMeshRole(file_path, role):
    '''메쉬 모드로 geom 파일 하나(high/low)를 사내 import 툴과 같은 방식으로 불러온다.
    (usdImport 로 통째로 불러온 뒤 MaterialSet / USD_ATTR_subdivisionScheme 어트리뷰트를 붙임)
    불러온 최상위 노드가 모델 그룹이 된다. 아무것도 불러오지 못하면 None.'''
    stage = openStage(file_path, force=True)
    name = _groupName(stage, role)

    before = set(cmds.ls(assemblies=True, long=True) or [])
    _importGeom(file_path)
    new_roots = sorted(set(cmds.ls(assemblies=True, long=True) or []) - before)
    if not new_roots:
        return None
    print("[BeanPole] MaterialSet / subdivisionScheme 어트리뷰트를 {0}개 shape 에 붙였습니다.".format(
        _applyMeshAttrs(stage, new_roots)))

    if len(new_roots) == 1:
        group = new_roots[0]
    else:  # 최상위가 여러 개면 모델 그룹 하나로 묶는다
        group = _createGroup(name, None)
        cmds.parent(new_roots, group)
    if _shortName(group) != name:
        group = cmds.rename(group, name)
    group = cmds.ls(group, long=True)[0]
    if role == ROLE_LOW:
        _renameLow(group)  # low 토큰이 없는 노드에만 low 를 넣음 (이미 있으면 그대로)
    print("[BeanPole] 메쉬 {0} 모델을 불러왔습니다. ({1})".format(role, file_path))
    return group


def _loadAll(file_path, mode, version=None):
    '''입력 경로의 버전 폴더에서 geom 파일(high/low)을 찾아 mode 로 불러오고 태그를 남긴다.
    {역할: 모델 그룹} 사전을 돌려준다. high 를 못 불러오면 UsdToolError, low 가 없으면 안내만 출력한다.'''
    files, version = geomFiles(file_path, version)
    loader = _loadUsdRole if mode == MODE_USD else _loadMeshRole
    groups = {}
    for role in ROLES:
        geom = files.get(role)
        group = loader(geom, role) if geom else None
        if group is None:
            if role == ROLE_HIGH:
                raise UsdToolError("high 모델을 불러오지 못했습니다: {0}".format(geom))
            print("[BeanPole] low 모델(*{0})이 없어 건너뜁니다. ({1})".format(ROLE_FILE_SUFFIX[role], version))
            continue
        _tagGroup(group, mode, role, file_path, version)
        groups[role] = cmds.ls(group, long=True)[0]
    print("[BeanPole] {0} 버전 모델링을 {1} 모드로 불러왔습니다.".format(version, MODE_LABEL.get(mode, mode)))
    return groups


def loadModel(file_path, mode, version=None):
    '''상위 USD 경로의 버전 폴더(version, 기본: 최신)에서 high/low geom 파일을 찾아
    지정한 모드('usd' / 'mesh')로 불러온다.
    이미 툴로 불러온 모델링이 있으면 UsdToolError (모드 전환을 사용해야 함).'''
    _requireUsd()
    _ensurePlugins()
    if findModelGroups():
        raise UsdToolError("이미 불러온 모델링이 있습니다. 모드나 버전을 바꾸려면 3번 전환 버튼을 사용해 주세요.")
    return _loadAll(file_path, mode, version)


# ----------------------------------------------------------------------
#  Constraint (driver ↔ 그룹/부품)
# ----------------------------------------------------------------------
def _worldMatrix(node):
    '''노드의 현재 월드 행렬(MMatrix)을 돌려준다.'''
    return om.MMatrix(cmds.xform(node, q=True, ws=True, matrix=True))


def _matrixToList(matrix):
    '''MMatrix 를 16개 float 리스트(row-major, cmds.xform matrix 순서)로 바꾼다.'''
    return [matrix.getElement(r, c) for r in range(4) for c in range(4)]


def _entry(item):
    '''기록 항목을 {'name': 대상 이름, 'offset': 16개 float 또는 None} 형태로 맞춘다.
    (구버전 기록은 이름 문자열만 있으므로 offset None — 재연결 시 maintainOffset 사용)'''
    if isinstance(item, dict):
        offset = item.get('offset')
        if not (isinstance(offset, list) and len(offset) == 16):
            offset = None
        return {'name': item.get('name'), 'offset': offset}
    return {'name': item, 'offset': None}


def _readTargets(driver):
    '''driver 노드에 기록된 constraint 대상 목록을 [{'name', 'offset'}] 로 돌려준다.'''
    raw = _getStringAttr(driver, TARGETS_ATTR)
    try:
        data = json.loads(raw) if raw else []
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    return [e for e in (_entry(item) for item in data) if e['name']]


def _recordTargets(driver, items):
    '''driver 의 constraint 대상 기록에 items(이름 또는 {'name','offset'})를 추가한다.
    같은 이름이 이미 있으면, 새 항목에 offset 이 있을 때만 offset 을 갱신한다.'''
    entries = _readTargets(driver)
    by_name = dict((e['name'], e) for e in entries)
    for item in items:
        new = _entry(item)
        old = by_name.get(new['name'])
        if old is None:
            entries.append(new)
            by_name[new['name']] = new
        elif new['offset'] is not None:
            old['offset'] = new['offset']
    _setStringAttr(driver, TARGETS_ATTR, json.dumps(entries))


def _hasConstraint(node, constraint_type):
    '''노드에 이미 constraint_type(parentConstraint / scaleConstraint)이 걸려 있는지 돌려준다.'''
    return bool(cmds.listRelatives(node, type=constraint_type, fullPath=True))


def _constrainOne(driver, target, name_func):
    '''target 을 driver 에 maintainOffset parentConstraint + scaleConstraint 로 붙인다.
    각각 이미 걸려 있으면 그 종류만 건너뛴다. 새로 건 것이 있으면 True.'''
    short = _shortName(target)
    created = False
    for constraint_type, command, descriptor in (('parentConstraint', cmds.parentConstraint, 'PAC'),
                                                  ('scaleConstraint', cmds.scaleConstraint, 'SCC')):
        if _hasConstraint(target, constraint_type):
            continue
        kwargs = {'mo': True}
        if name_func:
            kwargs['name'] = name_func(short, descriptor)
        command(driver, target, **kwargs)
        created = True
    return created


def _withLowCounterparts(targets, low_map):
    '''targets 에 low 그룹의 대응 노드(이름에 low 를 넣은 노드)를 덧붙여 돌려준다.
    (대응 노드를 못 찾은 개수도 함께 돌려줌)'''
    result, missing = list(targets), 0
    for target in targets:
        short = _shortName(target)
        low = lowName(short)
        if low == short:
            continue  # 이미 low 노드
        if low in low_map:
            if low_map[low] not in result:
                result.append(low_map[low])
        else:
            missing += 1
    return result, missing


def constrainToDriver(driver, targets, name_func=None, low_map=None):
    '''targets(그룹/부품)와 low 대응 노드를 driver 에 parent+scale constraint 로 붙이고, 대상 이름을 기록한다.
    name_func(target_short_name, descriptor) 가 주어지면 constraint 노드 이름으로 사용한다.
    (새로 연결한 대상, 이미 걸려 있어 건너뛴 대상, low 대응 노드를 못 찾은 개수) 를 돌려준다.'''
    targets = [t for t in targets if t != driver and cmds.objExists(t)]
    all_targets, low_missing = _withLowCounterparts(targets, low_map or {})
    done, skipped = [], []
    for target in all_targets:
        if _constrainOne(driver, target, name_func):
            done.append(target)
        else:
            skipped.append(target)
    if targets:
        _recordTargets(driver, [_shortName(t) for t in targets])  # 기록은 사용자가 지정한 대상만 (low 는 규칙으로 유도)
    return done, skipped, low_missing


def _lowMap():
    '''현재 low 모델 그룹 아래 노드의 {짧은 이름: 롱네임} 사전을 돌려준다.'''
    return _descendantMap([g for g in findModelGroups() if modelRole(g) == ROLE_LOW])


def constrainSelection(name_func=None):
    '''선택한 조인트 1개와 그룹/부품들을 parent+scale constraint 로 연결한다. (low 대응 노드 포함)
    결과 안내 문구를 돌려준다.'''
    selection = cmds.ls(sl=True, long=True) or []
    joints = [n for n in selection if cmds.nodeType(n) == 'joint']
    targets = [n for n in selection if cmds.nodeType(n) != 'joint']
    if len(joints) != 1:
        raise UsdToolError("조인트 1개와 연결할 그룹(또는 부품)을 함께 선택해 주세요.")
    if not targets:
        raise UsdToolError("조인트와 함께 연결할 그룹(또는 부품)을 선택해 주세요.")
    done, skipped, low_missing = constrainToDriver(joints[0], targets, name_func, _lowMap())
    message = "{0}개를 {1} 에 연결했습니다. (low 포함, parent+scale)".format(len(done), _shortName(joints[0]))
    if skipped:
        message += "\n이미 constraint 가 있어 건너뜀: {0}".format(', '.join(_shortName(s) for s in skipped))
    if low_missing:
        message += "\nlow 대응 노드를 찾지 못함: {0}개".format(low_missing)
    return message


# ----------------------------------------------------------------------
#  모드 전환
# ----------------------------------------------------------------------
def _meshSkinClusters(groups):
    '''groups 아래 메쉬들에 걸린 skinCluster 목록을 돌려준다.'''
    meshes = cmds.listRelatives(groups, ad=True, type='mesh', fullPath=True) or []
    if not meshes:
        return []
    history = cmds.listHistory(meshes, pruneDagObjects=True) or []
    return list(set(cmds.ls(history, type='skinCluster') or []))


def highName(name):
    '''low 노드 이름에서 low 토큰을 뺀 high 이름을 돌려준다. low 이름이 아니면 None.
    예: carC_body_low_GRP -> carC_body_GRP'''
    tokens = name.split('_')
    if 'low' not in tokens:
        return None
    tokens.remove('low')
    return '_'.join(tokens)


def _isMirroredLow(name, high_names):
    '''low 노드이면서 high 쪽에 대응 노드가 있는지 돌려준다.
    이런 low 노드의 연결은 기록하지 않고 high 연결을 따라 자동으로 만든다(low 는 high 의 거울).'''
    high = highName(name)
    return bool(high) and high in high_names


def _highNames(groups):
    '''high 모델 그룹 아래 노드의 짧은 이름 집합을 돌려준다.'''
    return set(_descendantMap([g for g in groups if modelRole(g) == ROLE_HIGH]).keys())


def _recordSkinTargets(groups):
    '''skinCluster 중 인플루언스가 조인트 1개뿐인(강체 바인드) 메쉬를 그 조인트의 constraint 대상으로 기록한다.
    high 대응 노드가 있는 low 메쉬는 기록하지 않는다(재연결 시 high 를 따라 자동 연결).'''
    high_names = _highNames(groups)
    for sc in _meshSkinClusters(groups):
        influences = cmds.skinCluster(sc, q=True, influence=True) or []
        if len(influences) != 1:
            continue
        offset = _skinOffset(sc)
        entries = []
        for shape in cmds.skinCluster(sc, q=True, geometry=True) or []:
            parent = cmds.listRelatives(shape, parent=True) or []
            if parent and not _isMirroredLow(_shortName(parent[0]), high_names):
                entries.append({'name': _shortName(parent[0]), 'offset': offset})
        if entries:
            _recordTargets(influences[0], entries)


def _skinOffset(sc):
    '''강체 skinCluster(인플루언스 1개)의 "조인트 기준 메쉬 오프셋" 행렬을 16개 float 로 돌려준다.
    바인드 시점의 메쉬 월드 행렬(geomMatrix) x 바인드 시점 조인트의 역행렬(bindPreMatrix) 이므로
    지금 포즈와 무관하다. 계산할 수 없으면 None.'''
    try:
        indices = cmds.getAttr('{0}.matrix'.format(sc), multiIndices=True) or []
        if len(indices) != 1:
            return None
        geom = om.MMatrix(cmds.getAttr('{0}.geomMatrix'.format(sc)))
        bind_pre = om.MMatrix(cmds.getAttr('{0}.bindPreMatrix[{1}]'.format(sc, indices[0])))
        return _matrixToList(geom * bind_pre)
    except Exception as e:
        print("[BeanPole] {0} 바인드 오프셋 계산 실패(재연결 시 현재 위치 기준으로 연결): {1}".format(sc, e))
        return None


def _recordConstraintTargets(groups):
    '''groups 아래 parentConstraint 중 driver 가 1개인 것을 driver 의 constraint 대상으로 기록한다.
    (사용자가 직접 건 constraint 도 모드 전환 후 이어지게 하기 위함)
    high 대응 노드가 있는 low 노드의 constraint 는 기록하지 않는다 — low 는 항상 high 를 따라가므로,
    high 쪽 constraint 를 지웠는데 low 쪽에만 남아 있던 것이 되살아나는 일을 막는다.
    driver 가 여러 개인 대상 이름 목록을 돌려준다.'''
    inside = set(_descendantMap(groups).values())
    high_names = _highNames(groups)
    multi = []
    for pc in cmds.listRelatives(groups, ad=True, type='parentConstraint', fullPath=True) or []:
        parent = cmds.listRelatives(pc, parent=True, fullPath=True) or []
        if not parent:
            continue
        target = _shortName(parent[0])
        if _isMirroredLow(target, high_names):
            continue
        drivers = cmds.parentConstraint(pc, q=True, targetList=True) or []
        if len(drivers) != 1:
            multi.append(target)
            continue
        driver = cmds.ls(drivers[0], long=True)
        if not driver or driver[0] in inside:
            continue  # 모델링 내부끼리의 constraint 는 모델링과 함께 사라지므로 기록하지 않음
        # constraint 가 걸린 상태의 "대상 월드 x driver 월드 역행렬" = 연결 오프셋 (포즈와 무관하게 일정)
        offset = _worldMatrix(parent[0]) * _worldMatrix(driver[0]).inverse()
        _recordTargets(driver[0], [{'name': target, 'offset': _matrixToList(offset)}])
    return multi


def _printRecords(title):
    '''현재 driver 별 constraint 기록을 Script Editor 에 출력한다. (모드 전환 문제 확인용)'''
    print("[BeanPole] {0}".format(title))
    drivers = _recordedDrivers()
    if not drivers:
        print("    (기록 없음)")
    for driver in drivers:
        items = ['{0}{1}'.format(e['name'], '' if e['offset'] else ' (오프셋 없음)') for e in _readTargets(driver)]
        print("    {0} -> {1}".format(_shortName(driver), ', '.join(items) or '-'))


def _rememberPlacement(groups):
    '''모델 그룹별 원래 부모, lodVisibility 입력 연결, 로컬 행렬을 {역할: (부모, 연결 소스, 로컬 행렬)} 로 기억한다.'''
    placement = {}
    for group in groups:
        parent = cmds.listRelatives(group, parent=True, fullPath=True) or []
        source = cmds.listConnections('{0}.lodVisibility'.format(group), s=True, d=False, p=True) or []
        local = cmds.xform(group, q=True, os=True, matrix=True)
        placement[modelRole(group)] = (parent[0] if parent else None, source[0] if source else None, local)
    return placement


def _restorePlacement(new_groups, placement):
    '''새 모델 그룹을 원래 부모 아래로 옮기고(로컬 행렬도 원래대로), lodVisibility(variant) 연결을 복원한다.
    relative 로 붙이므로 리그가 포즈를 잡고 있어도 그룹이 리그와 어긋나지 않는다.'''
    for role, group in new_groups.items():
        parent, source, local = placement.get(role, (None, None, None))
        if parent and cmds.objExists(parent):
            group = cmds.ls(cmds.parent(group, parent, relative=True)[0], long=True)[0]
            new_groups[role] = group
            if local:
                cmds.xform(group, os=True, matrix=local)
        if source and cmds.objExists(source.split('.')[0]):
            cmds.connectAttr(source, '{0}.lodVisibility'.format(group), f=True)


def _deleteModel(groups, mode):
    '''모델링 데이터와 그 연결만 삭제한다. (메쉬: skinCluster, 공통: 그룹 아래 constraint)
    컨트롤러와 조인트는 건드리지 않는다.'''
    if mode == MODE_MESH:
        skins = _meshSkinClusters(groups)
        if skins:
            cmds.delete(skins)
    cmds.delete(groups)  # 그룹 아래 parent/scale constraint 도 함께 삭제됨


def _recordedDrivers():
    '''constraint 대상 기록 어트리뷰트가 있는 driver 노드 목록을 돌려준다.'''
    drivers = cmds.ls('*.{0}'.format(TARGETS_ATTR), objectsOnly=True, long=True, recursive=True) or []
    return sorted(set(drivers))


def _clearRecords():
    '''모든 driver 의 constraint 대상 기록을 비운다.
    모드 전환 직전에 호출해, 기록이 "지금 씬에 실제로 걸려 있는 연결"만 담도록 한다.
    (이미 지운 constraint 가 예전 기록 때문에 되살아나 이중으로 걸리는 문제 방지)'''
    for driver in _recordedDrivers():
        _setStringAttr(driver, TARGETS_ATTR, json.dumps([]))


def _constrainWithOffset(driver, target, offset, name_func):
    '''기록된 오프셋(MMatrix)으로 target 을 driver 에 연결한다.
    target 을 "오프셋 x driver 현재 월드" 위치로 먼저 옮긴 뒤 maintainOffset 으로 걸면,
    Maya 가 잡는 오프셋이 기록된 오프셋과 같아진다 → 리그가 포즈를 잡고 있어도 어긋나지 않음.
    offset 이 None(구버전 기록)이면 현재 위치 기준(maintainOffset)으로 건다. 새로 건 것이 있으면 True.'''
    if offset is not None and not _hasConstraint(target, 'parentConstraint'):
        try:
            cmds.xform(target, ws=True, matrix=_matrixToList(offset * _worldMatrix(driver)))
        except Exception as e:
            print("[BeanPole] {0} 위치 맞춤 실패(현재 위치 기준으로 연결): {1}".format(_shortName(target), e))
    return _constrainOne(driver, target, name_func)


def reconnectRecorded(new_groups, name_func=None):
    '''driver 노드에 기록된 대상을 새 모델링에서 이름으로 찾아 기록된 오프셋 그대로 다시 연결한다.
    기록에는 high 대상만 있으므로(low 는 high 의 거울) low 대응 노드는 자동으로 함께 연결하고,
    low 오프셋은 "불러온 직후 low/high 상대 위치 x high 오프셋"으로 계산한다.
    (연결 수, 찾지 못한 이름 목록) 을 돌려준다.'''
    high_map = _descendantMap([g for r, g in new_groups.items() if r == ROLE_HIGH])
    low_map = _descendantMap([g for r, g in new_groups.items() if r == ROLE_LOW])
    # 연결로 노드가 움직이기 전에, 불러온 직후(기본 상태)의 월드 행렬을 모두 기억해 둔다
    rest = dict((node, _worldMatrix(node)) for node in set(high_map.values()) | set(low_map.values()))

    count, missing = 0, []
    for driver in _recordedDrivers():
        for entry in _readTargets(driver):
            name = entry['name']
            node = high_map.get(name) or low_map.get(name)
            if not node:
                missing.append(name)
                continue
            offset = om.MMatrix(entry['offset']) if entry['offset'] else None
            pairs = [(node, offset)]
            low = lowName(name)
            if low != name and low in low_map:
                low_node = low_map[low]
                low_offset = rest[low_node] * rest[node].inverse() * offset if offset is not None else None
                pairs.append((low_node, low_offset))
            for target, target_offset in pairs:
                if _constrainWithOffset(driver, target, target_offset, name_func):
                    count += 1
    return count, missing


def switchMode(target_mode, file_path='', name_func=None, version=None):
    '''모델링을 target_mode('usd' / 'mesh') · version 으로 바꾼다. 결과 안내 문구를 돌려준다.
    version 을 주지 않으면 지금 불러온 버전(기록이 없는 구버전 그룹은 최신)을 쓴다.
    같은 모드에서 버전만 바꾸는 것도 된다. 컨트롤러/조인트는 유지하고, 현재 모델링과 그 연결만 지운 뒤
    새로 불러와 기록된 constraint 를 이름으로 다시 걸고 부모/variant 연결을 복원한다.'''
    _requireUsd()
    _ensurePlugins()
    groups = findModelGroups()
    if not groups:
        raise UsdToolError("툴로 불러온 모델링이 없습니다. 먼저 1번 '불러오기'를 해 주세요.")
    mode = currentMode(groups)
    loaded_version = currentVersion(groups)
    version = version or loaded_version or None
    if mode == target_mode and (version or '') == loaded_version:
        raise UsdToolError("이미 {0} {1} 상태입니다.".format(MODE_LABEL.get(target_mode, target_mode), loaded_version))
    file_path = currentFile(groups) or file_path
    if not file_path:
        raise UsdToolError("원본 USD 경로를 찾을 수 없습니다. 경로를 입력해 주세요.")
    # 삭제 전에 불러올 geom 파일이 있고 열리는지 먼저 확인
    files, version = geomFiles(file_path, version)
    _rootPrim(openStage(files[ROLE_HIGH], force=True))

    # 삭제 전 기록: 강체 skinCluster, 지금 걸려 있는 constraint, 부모/variant 연결
    # 기록은 매번 비우고 새로 만든다 → 이미 지운 constraint 는 다시 걸리지 않음
    _clearRecords()
    if mode == MODE_MESH:
        _recordSkinTargets(groups)
    multi = _recordConstraintTargets(groups)
    _printRecords("모드 전환 직전 constraint 기록 (driver -> 대상, low 는 high 를 따라 자동):")
    placement = _rememberPlacement(groups)
    print("[BeanPole] 모델 그룹 배치 기억: {0}".format(placement))
    _deleteModel(groups, mode)

    new_groups = _loadAll(file_path, target_mode, version)
    _restorePlacement(new_groups, placement)
    count, missing = reconnectRecorded(new_groups, name_func)

    message = "{0} {1} → {2} {3} 으로 바꿨습니다.\n기록된 연결 {4}개를 다시 연결했습니다. (low 포함, parent+scale)".format(
        MODE_LABEL.get(mode or '', '-'), loaded_version or '-', MODE_LABEL[target_mode], version, count)
    if ROLE_LOW not in new_groups:
        message += "\nlow 모델(*{0})이 없어 high 만 불러왔습니다.".format(ROLE_FILE_SUFFIX[ROLE_LOW])
    if missing:
        message += "\n찾지 못한 대상 {0}개: {1}".format(len(missing), ', '.join(missing[:10]))
    if multi:
        message += "\ndriver 가 여러 개라 옮기지 못한 constraint {0}개: {1}".format(len(multi), ', '.join(multi[:10]))
    return message
