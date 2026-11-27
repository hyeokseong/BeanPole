# -*- coding: utf-8 -*-
"""
[요약]
BeanPole tool ver. 3.07 — 자동차 리깅 자동화 툴의 코어 로직 + 메인 윈도우.

[설명]
차체(Root)와 바퀴(Wheel) 메쉬를 등록하고 Build 하면 조인트, 컨트롤러, 바퀴 자동 회전,
Bank/Suspension/Handle/Default, 계층 구조, dx rig, variant 까지 한 번에 만들어 준다.
기존에 headOffice / assemble / automobileParts(9개 모듈)로 분리되어 있던 코드를
하나의 파이썬 파일로 통합한 버전이다. (UI는 .ui 파일 없이 코드로 직접 생성 + QSS)

동반 파일 (코드/데이터/UI 분리 — 같은 폴더에 함께 배포):
    buildBeanPoleData.json   컨트롤러 커브 좌표 11종 (필수 — 없으면 컨트롤러 생성 불가)
    buildBeanPoleUI.py       UI 위젯/레이아웃 구성 (필수 — 없으면 UI 생성 불가)
    buildBeanPoleStyle.qss   UI 스타일 (없으면 스타일 없이 마야 기본 룩으로 표시)
    buildBeanPoleUsd.py      USD 연동 — 불러오기/Constraint/메쉬↔USD 모드 전환 (없으면 USD 기능만 비활성)

클래스 의존성 순서:
    Auxillary  →  MakingRoot / MakingWheel / AutoWheel / MakingBank /
    MakingSuspension / MakingHandle / MakingDefault / MakingHierarchy  →  AssembleCar  →  BeanPole(UI)

[사용법]
beanPole 폴더를 sys.path 에 추가한 뒤 Maya Script Editor(Python)에서 실행한다.

    import buildBeanPole
    reload(buildBeanPole)   # Python 3: from importlib import reload
    buildBeanPole.openUI()

UI 없이 단계별로 직접 호출할 수도 있다.

    car = buildBeanPole.AssembleCar()
    car.addRoot(cmds.ls(sl=True))
    car.addWheel(cmds.ls(sl=True))
    car.addBank()
    car.addSuspension()
    car.addHandle()
    car.addDefault()
    car.addAutoWheel()
    car.addHierarchyAll()
    car.addAuxillary()
"""

# Import Python Modules
import json       # 컨트롤러 메타데이터(빌드 정보) 직렬화/역직렬화용

# Import Maya Modules
import maya.cmds as cmds
import maya.mel as mel
import maya.OpenMayaUI as omui

# Import Qt Modules (PySide2 / PySide6 호환)
try:
    from PySide2 import QtCore, QtGui, QtWidgets
    from PySide2.QtWidgets import QMessageBox
    from shiboken2 import wrapInstance
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtWidgets import QMessageBox
    from shiboken6 import wrapInstance

# QAction 위치 호환: PySide2는 QtWidgets, PySide6는 QtGui에 위치
try:
    QAction = QtWidgets.QAction
except AttributeError:
    QAction = QtGui.QAction

# 툴 버전 — 수정할 때마다 0.01씩 올리고, 동반 모듈(buildBeanPoleUI / buildBeanPoleUsd)의 VERSION 도
# 같은 값으로 맞춘다. UI 하단에 표시되며, 동반 모듈 버전이 다르면 불일치로 표시된다(교체/reload 누락 확인용).
VERSION = '3.07'

# Python 2/3 호환: Python 3에는 long 타입이 없으므로 int로 대체
try:
    long
except NameError:
    long = int


# ----------------------------------------------------------------------
#  네이밍 (팀 nameConvention V2 규격, 내장 구현)
#  - 팀 공용 nameConvention 모듈을 import 하지 않고 자체 구현으로 조립한다
#    (마야 세션에 다른 툴이 올린 구버전 모듈과의 충돌 방지 — plan.md v1.16~1.17 참고).
#  - 이름 형식: {Side}_{Function}_{PartName}_{Position}_{Index}_{Seq}_{Descriptor}
#    값이 없는 슬롯은 생략되고, 숫자(Index/Seq)는 3자리 zero-pad로 정규화된다.
#  - 바퀴 계열 노드는 메쉬 이름에서 파생하지 않고 wheel_node_name으로 직접 조립한다
#    (partName 'wheel' 고정, side별로 앞바퀴(Z 최대)부터 seq 001, 002... — assignWheelSeq에서 확정).
#  - 생성되는 모든 이름은 nameConvention v2.7.1 validate_name(strict=True) 통과를
#    확인함. 단, F 계열(CONF/NULF/LOCF — 4자 descriptor)은 파이프라인 의미가 있어
#    사용자 합의로 기존 이름을 유지한다(descriptor 3자 규칙 위반이지만 보류).
# ----------------------------------------------------------------------
def build_name(partName, descriptor, side="", function="", position="",
               index=None, seq=None):
    '''V2 슬롯 순서대로 노드 이름을 조립한다.
    예: build_name("root", "JNT", side="C", function="Skin") -> 'C_Skin_root_JNT' '''
    parts = [p for p in (side, function, partName) if p]
    if position:
        parts.append(position)
    if index is not None:
        parts.append(str(int(index)).zfill(3))
    if seq is not None:
        parts.append(str(int(seq)).zfill(3))
    parts.append(descriptor)
    return '_'.join(parts)


def replace_suffix(node, new_suffix):
    '''이름의 마지막 토큰(JNT/CON 등 타입 표기)만 new_suffix로 교체한다.
    예: replace_suffix('bikeWheel_001_JNT', 'CON') -> 'bikeWheel_001_CON' '''
    if '_' not in node:
        return node + '_' + new_suffix
    return node.rsplit('_', 1)[0] + '_' + new_suffix


# 바퀴 분석 정보(checkLeftRightCenter의 left/right/center) -> V2 Side 슬롯 문자
_SIDE_LETTER = {'left': 'L', 'right': 'R', 'center': 'C'}


def _camelMerge(tokens):
    '''언더스코어로 나뉜 단어 토큰들을 하나의 camelCase partName으로 모은다.
    예: ['bike', 'wheel'] -> 'bikeWheel' (V2의 partName은 단일 camelCase 토큰이어야 함)'''
    if not tokens:
        return ''
    merged = tokens[0]
    for t in tokens[1:]:
        merged += t[:1].upper() + t[1:]
    return merged


def derive_name(base, descriptor, side='', function='', position=''):
    '''base 노드 이름에서 partName과 숫자(Index/Seq)를 추출해, 지정한 Side/Function/Position/
    Descriptor로 V2 이름({Side}_{Function}_{PartName}_{Position}_{Index}_{Seq}_{Descriptor})을 만든다.
    - partName: base의 단어 토큰들을 camelCase 하나로 모은다(bike_wheel -> bikeWheel).
      V2의 partName은 단일 camelCase 토큰이어야 validator/파서가 슬롯을 정확히 해석한다.
    - base에 이미 붙어 있던 Side(C/L/R)·Function(PascalCase) 토큰은 제거하고 인자로 다시 지정한다.
    - side에는 바퀴 분석 정보(left/right/center)를 _SIDE_LETTER로 변환한 L/R/C를 넣는다.
    예: derive_name('bike_wheel_001_JNT', 'CON', side='L', position='sub')
            -> 'L_bikeWheel_sub_001_CON'
        derive_name('bike_wheel_001_PLY', 'JNT')
            -> 'bikeWheel_001_JNT' '''
    short = base.split('|')[-1]  # DAG 경로면 짧은 이름만 사용
    tokens = short.split('_')
    if len(tokens) > 1:
        tokens.pop()  # 마지막 토큰(JNT/PLY 등 타입 표기) 제거
    # 끝의 숫자 토큰(최대 2개: Index/Seq) 분리
    nums = []
    while tokens and tokens[-1].isdigit() and len(nums) < 2:
        nums.insert(0, tokens.pop())
    # 앞의 Side(C/L/R)·Function(PascalCase) 토큰 제거 — 파생 시 인자로 다시 지정되므로 중복 방지
    if len(tokens) > 1 and tokens[0] in ('C', 'L', 'R'):
        tokens.pop(0)
    if len(tokens) > 1 and tokens[0][:1].isupper():
        tokens.pop(0)
    part = _camelMerge(tokens) or short
    index = int(nums[0]) if len(nums) == 2 else None
    seq = int(nums[-1]) if nums else None
    return build_name(part, descriptor, side=side, function=function,
                      position=position, index=index, seq=seq)


def wheel_node_name(descriptor, side, seq, function='', position=''):
    '''바퀴 노드 이름을 직접 조립한다 — partName은 'wheel'로 고정(메쉬 이름과 무관).
    side는 바퀴 분석값(left/right/center), seq는 빌드 시 확정된 바퀴 번호
    (side별로 앞바퀴부터 001, 002... — assignWheelSeq 참고).
    예: wheel_node_name('CON', 'left', 1) -> 'L_wheel_001_CON'
        wheel_node_name('JNT', 'left', 1, function='Skin') -> 'L_Skin_wheel_001_JNT' '''
    return build_name('wheel', descriptor, side=_SIDE_LETTER.get(side, side or ''),
                      function=function, position=position, seq=seq)


def getMayaWin():
    ptr = omui.MQtUtil.mainWindow()
    mayaMainWindow = wrapInstance(long(ptr), QtWidgets.QMainWindow)
    return mayaMainWindow


def printNotice(message):
    '''Script Editor에 눈에 띄는 안내 문구를 출력한다.
    cmds.warning / cmds.error 를 쓰지 않으므로 노란색·빨간색 경고창(뷰포트 메시지)은 뜨지 않는다.'''
    print("")
    print("=" * 70)
    print("[BeanPole] >>> {0}".format(message))
    print("=" * 70)


def isUsdNode(node):
    '''등록된 노드가 USD 부품(pxrUsdReferenceAssembly)인지 돌려준다. USD 모듈이 없으면 항상 False.'''
    return _USD is not None and _USD.isUsdNode(node)


def getWorldBBox(node):
    '''노드의 월드 바운딩박스 [minX, minY, minZ, maxX, maxY, maxZ] 를 돌려준다.
    메쉬는 기존처럼 cmds.xform(bb)을 쓰고, USD 부품은 xform 값이 0 으로 나오므로
    buildBeanPoleUsd.computeWorldBBox(pxr BBoxCache)로 계산한다.'''
    if isUsdNode(node):
        bbox = _USD.computeWorldBBox(node)
        if bbox:
            return bbox
        cmds.warning("[getWorldBBox] USD 바운딩박스 계산 실패, xform 값을 사용: {0}".format(node))
    return cmds.xform(node, q=True, boundingBox=True, ws=True)


def matchJointToNode(jnt, node):
    '''조인트를 노드의 바운딩박스 중심(center pivot)에 맞춘다.
    메쉬는 기존 방식(복제 → centerPivot → matchTransform → 복제본 삭제)을 유지하고,
    USD 부품은 복제/centerPivot 이 동작하지 않으므로 바운딩박스 중심으로 위치만 맞춘다.'''
    if isUsdNode(node):
        bbox = getWorldBBox(node)
        center = [(bbox[0] + bbox[3]) / 2.0, (bbox[1] + bbox[4]) / 2.0, (bbox[2] + bbox[5]) / 2.0]
        cmds.xform(jnt, ws=True, t=center)
        return
    node_copy = cmds.duplicate(node)[0]  # 반환값이 리스트이므로 [0]으로 변환
    cmds.xform(node_copy, cpc=True)  # centerPivot
    cmds.matchTransform(jnt, node_copy)  # 조인트 위치 맞추기 위함
    cmds.delete(node_copy)


def undo(func):
    def wrapper(*args, **kwargs):
        cmds.undoInfo(openChunk=True)
        try:
            ret = func(*args, **kwargs)
        finally:
            cmds.undoInfo(closeChunk=True)
        return ret
    return wrapper


# ============================================================================
#  Auxillary  -  공용 유틸리티 (커브 생성, 색상, DX 리그 파이프라인, Variant 등)
# ============================================================================
class Auxillary(object):
    def __init__(self):
        self.Color = {'red': 13, 'blue': 6, 'yellow': 17, 'peach': 20, 'sky': 18, 'white': 16}

    # 컨트롤러 색상 바꾸기
    def replaceColor(self, objects=None, color=None):
        '''
        기능 :
            선택한 컨트롤러의 색상을 바꿔준다.
        파라미터 :
            컨트롤러 이름, 색깔
        리턴값:
            None
        '''
        if cmds.objectType(objects) == 'joint':
            cmds.setAttr("{}.overrideEnabled".format(objects), 1)
            cmds.setAttr("{}.overrideColor".format(objects), self.Color[color])
        else:
            shapeName = cmds.listRelatives(objects, shapes=True)[0]
            cmds.setAttr("{}.overrideEnabled".format(shapeName), 1)
            cmds.setAttr("{}.overrideColor".format(shapeName), self.Color[color])

    def makeCurve(self, obj=None, curvePoints=None, curveName=None):
        '''
        기능 :
            로케이터의 위치 기준으로 컨트롤러를 만들어준다.
        파라미터 :
            위치가 있는 로케이터, 컨트롤러의 모양을 나타내는 좌표값, 생성될 컨트롤러의 이름
        리턴값:
            컨트롤러 이름, nul이름
        '''
        # 여기서 실제 컨트롤러 생성 로직을 작성
        if obj != None:
            position = cmds.xform(obj, q=True, ws=True, t=True)
            con = cmds.curve(d=1, p=curvePoints, name=curveName)  # 일반적인 컨트롤러는 보통 이렇게만 해도 되는데
        else:
            position = [0, 0, 0]  # 튜플로 바꾸면 curve가 곡선이 안나온다 cmds.xform(t=[...]) xform에 t은 리스트로 들어가는게 정상동작이기 때문이다.
            con = cmds.curve(d=2, p=curvePoints, name=curveName)  # 바닥 커브 세개는 이렇게 하지 않으면 안된다

        # CONF 계열(F 접미사)과 일반 CON은 접미사만 다르고 생성 절차가 동일하다
        if 'CONF' in curveName:
            suffix, nul_suffix = 'CONF', 'NULF'
        else:
            suffix, nul_suffix = 'CON', 'NUL'
        nul = cmds.createNode("transform", name=replace_suffix(curveName, nul_suffix))

        old_shape = cmds.listRelatives(con, shapes=True)[0]
        cmds.rename(old_shape, con.replace(suffix, suffix + 'Shape'))
        cmds.xform(con, ws=True, t=position)
        cmds.xform(nul, ws=True, t=position)
        cmds.parent(con, nul)

        return con, nul

    def hierarchyTireAutoGRP(self):
        if cmds.listRelatives('tireAuto_GRP', p=True) == ['auxillary_GRP']:
            return
        else:
            cmds.parent("tireAuto_GRP", "auxillary_GRP")

    def geometry_hierarchy(self):
        '''
        기능:
            모델 그룹(*_model_GRP)과 low 그룹(*_model_low_GRP)을 geometry 그룹안에 넣기.
            cmds.objExists 는 와일드카드를 확장하지 않으므로 cmds.ls 로 그룹을 찾는다.
            없는 그룹은 만들지 않고 None 으로 반환한다(이후 단계에서 해당 처리를 건너뜀).
        리턴값:
            [모델 그룹 이름 또는 None, low 모델 그룹 이름 또는 None]
        '''
        parent_group = 'geometry_GRP'
        result = []
        for pattern, label in (('*_model_GRP', 'high'), ('*_model_low_GRP', 'low')):
            found = cmds.ls(pattern)
            if not found:
                printNotice("{0} 모델 그룹({1})이 없어 관련 처리를 건너뜁니다.".format(label, pattern))
                result.append(None)
                continue
            if len(found) > 1:
                printNotice("{0} 모델 그룹({1})이 여러 개입니다. 첫 번째({2})만 사용합니다.".format(
                    label, pattern, found[0]))
            grp = found[0]
            # 이미 geometry 그룹 안에 있으면 parent를 다시 호출하지 않는다
            current_parent = cmds.listRelatives(grp, parent=True)
            if current_parent and current_parent[0] == parent_group:
                print("{0} is already parented".format(grp))
            else:
                cmds.parent(grp, parent_group)
            result.append(grp)
        return result

    def addControllers(self, attr):
        node = attr.split('.')[0]
        result = cmds.getAttr(attr)

        selected = cmds.ls(sl=True)
        if len(selected) == 1:
            for i in cmds.ls('*_CON', l=True):
                if i.find(node) > -1:
                    result += cmds.ls(i)
        else:
            try:
                selected.remove(node)  # 중복 실행하면 이 부분에서 에러가 난다
            except Exception as e:
                print('[Auxillary.addControllers] 중복')
            result += selected

        if not result:
            return
        result = list(set(result))
        result.sort()
        cmds.setAttr(attr, *([len(result)] + result), type='stringArray')
        return result

    def addSelectedMeshes(self, attr):
        selected = cmds.ls(sl=True)
        if len(selected) < 1:
            return

        dxrigs = cmds.ls(sl=True, type='dxRig')
        selected = list(set(selected) - set(dxrigs))  # 모델링 그룹선택하고 dx 선택하니까 모델링 그룹만 selected에 넣기 위함

        result = cmds.getAttr(attr)
        node = attr.split('.')[0]
        attrName = attr.split('.')[-1]

        if cmds.getAttr('%s.rigType' % node) == 5:
            result += selected
        else:
            meshType = ['surfaceShape', 'nurbsCurve']
            if attrName == 'simMeshes':
                meshType = ['surfaceShape', 'nurbsCurve']
            meshes = cmds.ls(selected, dag=True, type=meshType, ni=True, l=True)
            for i in meshes:
                if i.find(node) > -1:
                    trans_node = cmds.listRelatives(i, p=True)
                    result.append(trans_node[0])

        result = list(set(result))
        result.sort()
        cmds.setAttr(attr, *([len(result)] + result), type='stringArray')
        return result

    def addSkinJoints(self, attr):
        node = attr.split('.')[0]

        result = list()
        for i in cmds.ls('*_Skin_*_JNT', l=True):
            if i.find(node) > -1:
                result += cmds.ls(i, type='joint')

        if not result:
            return
        cmds.setAttr(attr, *([len(result)] + result), type='stringArray')
        return result

    def dx_rename(self, model):
        if cmds.objExists('dxRig1'):
            new = "{}_rig_GRP".format(model)
            old = "dxRig1"
            cmds.rename(old, new)

    def dx_change(self, obj):
        '''
        기능:
            dx rig 이름을 모델 그룹 기준으로 바꾸기
        파라미터:
            obj - 모델 그룹이름 (없거나 씬에 존재하지 않으면 안내만 출력하고 건너뜀)
        '''
        if not obj or not cmds.objExists(obj):
            printNotice("모델 그룹이 없어 dx rig 설정을 건너뜁니다.")
            return
        # dx rig 이름 바꾸기
        modelingName = obj.split('_')[0]
        self.dx_rename(modelingName)  # 이 페이지에서 만든 함수
        objLow = obj.replace('model_GRP', 'model_low_GRP')
        # dx rig attribute 설정
        cmds.setAttr('{}_rig_GRP'.format(modelingName) + '.assetName', modelingName, type='string')
        cmds.setAttr('{}_rig_GRP'.format(modelingName) + '.rigType', 3)
        self.addControllers("{}_rig_GRP.controllers".format(modelingName))
        self.addSkinJoints("{}_rig_GRP.skinJoints".format(modelingName))
        cmds.select(cl=True)
        cmds.select(obj)
        self.addSelectedMeshes("{}_rig_GRP.renderMeshes".format(modelingName))
        cmds.select(cl=True)
        if cmds.objExists(objLow):
            cmds.select(objLow)
            self.addSelectedMeshes("{}_rig_GRP.lowMeshes".format(modelingName))
        else:
            printNotice("low 그룹({0})이 없어 lowMeshes 등록을 건너뜁니다.".format(objLow))

    def createVariant(self):  # Variant 컨트롤러 생성하는 기능.
        posList = _CURVES["variant"]
        vCon = cmds.curve(p=posList, d=1)
        vCon = cmds.rename(vCon, 'variant_CONF')
        vConShp = cmds.listRelatives(vCon, s=1)[0]
        cmds.setAttr('%s.lineWidth' % vConShp, 2)
        cmds.setAttr('%s.overrideEnabled' % vConShp, 1)
        cmds.setAttr('%s.overrideColor' % vConShp, 31)

        attrList = ['variant', 'LOD_type', 'variationType', 'modelType', 'skinType']
        enumList = [" ", "high:low", "red:green:blue", "fat:normal:slim", "skin:bone"]

        for i in range(len(attrList)):
            cmds.addAttr(vCon, ln=attrList[i], at='enum', en=enumList[i], k=True)
        for ax in 'xyz':
            for trs in 'trs':
                attr = trs + ax
                cmds.setAttr('%s.%s' % (vCon, attr), l=True, k=False, cb=False)
        cmds.setAttr('%s.visibility' % vCon, l=True, k=False, cb=False)
        vNul = cmds.group(n=replace_suffix(vCon, 'NUL'), em=1)  # variant_CONF -> variant_NUL (nameConvention)
        cmds.parent(vCon, vNul)
        cmds.move(15, 0, 0, vNul)
        cmds.select(cl=True)

    def checkVariant(self, sel):  # 기존 variant가 있는지 확인해보고 이전 setRange 노드 삭제 해주는 기능
        if cmds.objExists("variant_NUL"):
            # objExists 는 와일드카드를 확장하지 않으므로 cmds.ls 로 이전 setRange 노드를 찾아 삭제
            for pattern in ('*_model_low_SRG', '*_model_SRG'):
                old_nodes = cmds.ls(pattern)
                if old_nodes:
                    cmds.delete(old_nodes)
        else:
            self.createVariant()

    def _deleteVariantTypeAttrs(self):
        '''variant_CONF의 구형 enum 어트리뷰트(variationType/modelType/skinType)를 제거한다.'''
        for attr in ('variationType', 'modelType', 'skinType'):
            mel.eval('catch (`deleteAttr -attribute "{0}" "variant_CONF"`);'.format(attr))

    def connectVariant(self, sel):  # 만들어진 variant에 연결해주는 기능
        if cmds.objExists('variant_CONF.variationType'):
            self._deleteVariantTypeAttrs()

        newNameHigh = '_'.join(sel[0].split('_')[:2] + ['SRG'])  # 예: car_model_GRP -> car_model_SRG
        newNameLow = '_'.join(sel[1].split('_')[:3] + ['SRG'])   # 예: car_model_low_GRP -> car_model_low_SRG

        highRNG = cmds.createNode('setRange', n=newNameHigh)
        lowRNG = cmds.createNode('setRange', n=newNameLow)

        mel.eval('setAttr "%s.oldMaxX" 1;' % highRNG)
        mel.eval('setAttr "%s.minX" 1;' % highRNG)

        mel.eval('setAttr "%s.oldMaxX" 1;' % lowRNG)
        mel.eval('setAttr "%s.maxX" 1;' % lowRNG)

        mel.eval('connectAttr -f variant_CONF.LOD_type %s.valueX;' % highRNG)
        mel.eval('connectAttr -f variant_CONF.LOD_type %s.valueX;' % lowRNG)

        mel.eval('connectAttr -f %s.outValueX %s.lodVisibility;' % (highRNG, sel[0]))
        mel.eval('connectAttr -f %s.outValueX %s.lodVisibility;' % (lowRNG, sel[1]))

    def variant_connect(self, high, low):
        '''
        기능: high/low 모델 그룹이 모두 있을 때만 variant 컨트롤러를 만들고(없으면 생성) LOD 연결을 한다.
              하나라도 없으면 variant 컨트롤러도 만들지 않고 Script Editor 에 안내만 출력한 뒤 건너뛴다.
        파라미터:
            high - 모델 그룹 (없으면 None)
            low - low 모델 그룹 (없으면 None)
        '''
        if not high or not low:
            printNotice("high/low 모델 그룹이 모두 있어야 하므로 variant 생성/연결을 건너뜁니다.")
            return

        sel = [high, low]
        self.checkVariant(sel)    # variant 컨트롤러가 없으면 생성, 있으면 이전 setRange 노드 삭제
        self.connectVariant(sel)  # 구형 어트리뷰트 정리 후 LOD 연결

    def hierarchyVariant(self):
        '''variant_NUL 을 otherControl_GRP 아래로 옮긴다(variant 가 생성되지 않았으면 건너뜀).'''
        if not cmds.objExists('variant_NUL'):
            return
        if cmds.listRelatives('variant_NUL', p=True) != ['otherControl_GRP']:
            cmds.parent("variant_NUL", "otherControl_GRP")
        else:
            return

    def connectTransformGRP(self):
        place_init = '{}.initScale'.format("place_CON")
        transform_connectList = cmds.listConnections('transform_GRP', s=True, d=False, p=True) or []
        if place_init in transform_connectList:
            return
        cmds.connectAttr(place_init, '{}.scaleX'.format("transform_GRP"))
        cmds.connectAttr(place_init, '{}.scaleY'.format("transform_GRP"))
        cmds.connectAttr(place_init, '{}.scaleZ'.format("transform_GRP"))

        cmds.parentConstraint("move_CON", "transform_GRP", mo=1)

    def initScaleConnect(self):
        if cmds.objExists('cluster_NUL'):
            return
        moveCurve = "move_CONShape.cv[0:7]"
        directCurve = "direction_CONShape.cv[0:7]"
        placeCurve = "place_CONShape.cv[0:7]"
        cmds.select(cl=True)
        cmds.select(moveCurve)
        cmds.select(directCurve, add=1)
        cmds.select(placeCurve, add=1)
        deformCluter_node, cluster_handle = cmds.cluster()
        for i in ['X', 'Y', 'Z']:
            cmds.connectAttr('{0}.initScale'.format('place_CON'), '{0}.scale{1}'.format(cluster_handle, i), f=True)

        if cmds.listRelatives(cluster_handle, p=True) != ['cluster_NUL']:  # 이미 연결되어있으면 지나가기
            cmds.group(n='cluster_NUL', empty=True)
            cmds.parent(cluster_handle, 'cluster_NUL')
            cmds.parent('cluster_NUL', 'auxillary_GRP')
            cmds.setAttr('{}.visibility'.format('auxillary_GRP'), 0)
        else:
            return

    def lockAndhideScaleVisibility(self):
        '''
        기능:
            스케일 값과 visibility 값 lock and hide 하기
        '''
        axisGRP = ["X", "Y", "Z"]
        controller_grp = cmds.ls('*CON')
        for con in controller_grp:
            for axis in axisGRP:
                cmds.setAttr("{}.scale{}".format(con, axis), lock=True, keyable=False, channelBox=False)
            cmds.setAttr("{}.visibility".format(con), lock=True, keyable=False, channelBox=False)


# ============================================================================
#  MakingRoot  -  차체(Root) 컨트롤러 / 조인트
# ============================================================================
class MakingRoot(object):
    def __init__(self, root=None):
        self.root_info = {}  # 인스턴스별로 독립적이어야함
        self.root = root
        self.aux = Auxillary()  # makeCurve, replaceColor 같은 함수를 불러오기 위해 사용

    def checkFunction(self):
        if not self.root:
            return

        root = self.root[0]  # dict의 키값에는 list가 들어갈 수 없다.
        if root not in self.root_info:  # if [객체] in [딕셔너리] / in연산자는 오직 key에 대해서만 동작한다.
            self.root_info[root] = []

        if not isinstance(self.root_info[root], dict):  # boolean
            self.root_info[root] = {
                'bounding_box': None,
                'joint': None,
                'root_controller': None,
                'body_controller': None
            }

    def decomposeRoot(self):
        '''
        기능:
            몸체 메쉬의 바운딩 박스를 구하는 함수
        파라미터:
            없음
        리턴값:
            root_info
        '''
        root = next(iter(self.root_info))  # root_info의 키값이 하나임이 확실하기 때문에 for문 대신 쓰는 방법
        if not cmds.objExists(root):
            cmds.warning("[decomposeRoot] 존재하지 않는 오브젝트: {}".format(root))
            return self.root_info  # 존재하지 않는 객체로 xform을 호출하면 에러가 나므로 조기 반환

        bbox = getWorldBBox(root)  # list # 바운딩 박스 구하기 (min_x, min_y, min_z, max_x, max_y, max_z) — USD 부품도 지원
        self.root_info[root]['bounding_box'] = bbox

        return self.root_info

    def createJoint(self):
        '''
        기능:
            해당 바퀴 중심축에 조인트 생성
        파라미터:
            없음
        리턴값:
            바퀴 정보 (dict)
        '''
        root = next(iter(self.root_info))  # root_info 안에 첫번째 키값을 리턴 root가 하나임이 확실할 때 for문 대신 쓰는 방법
        if not cmds.objExists(root):
            cmds.warning("[createJoint] 존재하지 않는 오브젝트: {}".format(root))
            return self.root_info  # 존재하지 않는 객체는 duplicate가 불가능하므로 조기 반환

        if self.root_info[root].get('joint'):  # 중복방지
            cmds.warning("[createJoint] 이미 조인트가 존재함: {}".format(root))
            return self.root_info  # 이미 조인트가 등록되어 있으면 재생성하지 않고 반환

        if not isUsdNode(root):  # USD 부품은 히스토리가 없음
            try:
                cmds.DeleteHistory(root)
            except Exception:
                pass

        new_joint_name = build_name("root", "JNT", side="C", function="Skin")  # -> C_Skin_root_JNT

        if not cmds.objExists(new_joint_name):
            jnt = cmds.createNode('joint', n=new_joint_name)
            cmds.setAttr("{}.radius".format(jnt), 5)  # 바인드를 위해 조인트가 잘 보이게 하기 위함
            matchJointToNode(jnt, root)  # 바운딩박스 중심에 조인트 위치 맞추기 (메쉬/USD 공용)
            self.root_info[root]['joint'] = jnt
        else:
            self.root_info[root]['joint'] = new_joint_name
            cmds.warning("[createJoint] 이미 조인트가 있음: {}".format(new_joint_name))

        return self.root_info

    def createRootController(self):
        '''
        기능:
            몸통 메쉬를 기준으로 root 컨트롤러를 만들어준다
        파라미터:
            없음
        리턴값:
            없음
        '''
        root = next(iter(self.root_info))  # root_info 딕셔너리의 키값을 나타냄, 키값이 하나임이 확실할 때 쓰는 함수
        info = self.root_info[root]  # root_info의 value값을 받아옴
        bbox = info.get('bounding_box')
        jnt = info.get('joint')

        # 중복 방지
        if cmds.objExists('C_root_CON') and info.get('root_controller'):  # root 컨트롤러가 scene에 존재하거나 딕셔너리에 등록이 이미 되어있는지 확인
            return self.root_info

        if cmds.objExists('C_root_CON'):  # 이미 툴 실행해서 root를 만들었는데 정보가 초기화되어서 컨트롤러가 존재하지만 정보는 사라진 경우
            info['root_controller'] = {
                'con': 'C_root_CON',
                'nul': 'C_root_NUL'
            }
            return self.root_info

        cube_curve_points = _CURVES["rootCube"]

        # 컨트롤러 생성
        con, nul = self.aux.makeCurve(jnt, cube_curve_points, build_name("root", "CON", side="C"))  # -> C_root_CON
        self.aux.replaceColor(con, 'yellow')

        # 'WheelAll' 채널 (float 타입 채널 추가)
        ## keyable = True 안하면 채널창에 보이지 않는다**
        if not cmds.attributeQuery('wheelAll', node=con, exists=True):
            cmds.addAttr(con, longName='wheelAll', attributeType='float', defaultValue=0.0, keyable=True)

        # 'autoWheel' 채널 (boolean 타입 채널 추가)
        ## keyable = True 안하면 채널창에 보이지 않는다**
        if not cmds.attributeQuery('autoWheel', node=con, exists=True):
            cmds.addAttr(con, longName='autoWheel', attributeType='bool', defaultValue=False, keyable=True)

        # root_info 딕셔너리에 저장
        info['root_controller'] = {
            'con': con,
            'nul': nul
        }
        # 바로 위에 구문으로 충분하지만 갱신이 제대로 안될 수 도 있고 이렇게 한번 더 명시하므로써 직관적으로 보이게 하기 위함, 중복은 당연히 발생하지 않음
        self.root_info[root] = info

        return self.root_info

    def createBodyController(self):
        '''
        기능:
            root의 위치에 body 컨트롤러를 생성합니다.
        파라미터:
            없음
        리턴값:
            root_info (dict)
        '''
        root = next(iter(self.root_info))  # root_info 딕셔너리의 키값을 나타냄, 키값이 하나임이 확실할 때 쓰는 함수
        info = self.root_info[root]
        jnt = info.get('joint')
        if not jnt or not cmds.objExists(jnt):
            cmds.warning("[createBodyController] 조인트 없음: {}".format(root))
            return self.root_info

        cube_curve_points = _CURVES["rootCube"]

        # 컨트롤러 생성
        conF, nulF = self.aux.makeCurve(jnt, cube_curve_points, "C_body_CONF")

        # body 컨트롤러 숨김
        cmds.setAttr('{0}Shape.visibility'.format(conF), False)  # {}이 여러개일 경우 {0} {1} {2} 이런식으로 순서를 명시해줘야 정확히 값이 들어감
        cmds.setAttr('{0}Shape.lodVisibility'.format(conF), False)

        # root_info 딕셔너리에 저장
        info['body_controller'] = {
            'con': conF,
            'nul': nulF
        }
        # 바로 위에 구문으로 충분하지만 갱신이 제대로 안될 수 도 있고 이렇게 한번 더 명시하므로써 직관적으로 보이게 하기 위함, 중복은 당연히 발생하지 않음
        self.root_info[root] = info

        return self.root_info


# ============================================================================
#  MakingWheel  -  바퀴(Wheel) 컨트롤러 / 조인트 / 널
# ============================================================================
class MakingWheel(object):  # super를 사용하려면 모든 부모 클래쓰에 (object)를 넣어야 new-style이어서 제대로 작동함
    def __init__(self, wheel_list=None):  # wheel_list 는 선택된 바퀴 리스트
        #self.Color = { 'red':13, 'blue':6, 'yellow':17 , 'peach':20 , 'sky':18 , 'white':16 }
        self.wheel_info = {}  # 인스턴스별로 독립적이어야함
        wheel_list = wheel_list or []  # A or B 이면 A 가 참이면 A 이고 A가 거짓이면 B가 된다
        for wheel in wheel_list:
            if wheel not in self.wheel_info:  # 선택된 바퀴 이름이 없으면 그 이름을 key값으로 딕셔너리에 추가
                self.wheel_info[wheel] = []

            if not isinstance(self.wheel_info[wheel], dict):  # value가 딕셔너리가 아니면 , 딕셔너리 구조로 초기화
                self.wheel_info[wheel] = {  # 기본적인 value 딕셔너리 틀
                    'bounding_box': None,
                    'side': None,
                    'joint': None,
                    'main_controller': {'con': None, 'nul': None},
                    'sub_controller': {'con': None, 'nul': None},
                    'nulls': None
                }

        self.aux = Auxillary()  # makeCurve, replaceColor 같은 함수를 불러오기 위해 사용
        #print (self.wheel_info) # debugging

    def decomposeWheel(self):
        '''
        기능:
            선택된 바퀴의 바운딩박스를 전부 구해주는 함수
        파라미터:
            없음
        리턴값:
            바퀴 정보 (dict)
        '''
        for wheel in list(self.wheel_info.keys()):  # 선택된 key 하나하나 추출하기
            if not cmds.objExists(wheel):
                cmds.warning("존재하지 않는 오브젝트들: {}".format(wheel))
                continue
            bbox = getWorldBBox(wheel)  # list # 바운딩 박스 구하기 (min_x, min_y, min_z, max_x, max_y, max_z) — USD 부품도 지원
            self.wheel_info[wheel]['bounding_box'] = bbox  # 'bounding_box' 키에 입력

        return self.wheel_info

    def checkLeftRightCenter(self):
        '''
        기능:
            바퀴 정보를 받아서 바운딩 박스를 기준으로 바퀴 판별(left, right, center)
        파라미터:
            없음
        리턴값:
            바퀴 정보 (dict)
        '''
        # 모든 바퀴의 중심 X 좌표 평균을 구하여 동적 중심(center) 기준으로 삼는다.
        all_avg_x = []
        for wheel in list(self.wheel_info.keys()):
            bbox = self.wheel_info[wheel].get('bounding_box')
            if bbox:
                all_avg_x.append((bbox[0] + bbox[3]) / 2.0)

        global_center_x = sum(all_avg_x) / len(all_avg_x) if all_avg_x else 0.0

        for wheel in list(self.wheel_info.keys()):  # list() 파이썬3로 넘어가면 dict.keys()가 리스트 형태가 아니어서 문제가 될 수 있음
            bbox = self.wheel_info[wheel].get('bounding_box')  # 중복확인
            if not bbox:
                cmds.warning('[checkLeftRightCenter] bounding_box 없음: {}'.format(wheel))
                continue

            # 이미 seq가 부여된 바퀴는 이전 빌드에서 컨트롤러 이름이 side로 고정돼 있으므로 재분류하지 않는다.
            # (추가 빌드로 global_center_x가 이동해도 기존 바퀴 side를 유지해야 노드 이름/색상/태그가 어긋나지 않음)
            if self.wheel_info[wheel].get('seq'):
                continue

            min_x, max_x = bbox[0], bbox[3]
            avg_x = (min_x + max_x) / 2.0

            # 전체 바퀴 중심 기준 상대적 위치 판별 (오차 허용범위 0.1)
            relative_x = avg_x - global_center_x

            if relative_x > 0.1:
                self.wheel_info[wheel]['side'] = 'left'
            elif relative_x < -0.1:
                self.wheel_info[wheel]['side'] = 'right'
            else:
                self.wheel_info[wheel]['side'] = 'center'

        #print ("checkLeftRightCenter 함수 완료")
        return self.wheel_info

    def assignWheelSeq(self):
        '''
        기능:
            side(left/right/center)별로 바퀴 번호(seq)를 확정한다.
            앞바퀴(Z값 큰 쪽)부터 001, 002... 순서로 부여하며, 한 번 부여된 번호는
            고정된다(메타데이터 JSON 태그로 함께 저장/복원되므로 재빌드 시에도 유지).
            나중에 추가 등록된 바퀴는 해당 side의 기존 최대 번호 다음을 이어받는다.
        파라미터:
            없음
        리턴값:
            바퀴 정보 (dict)
        '''
        by_side = {}
        for wheel, info in self.wheel_info.items():
            if info.get('side') and info.get('bounding_box'):
                by_side.setdefault(info['side'], []).append(wheel)

        for side, wheels in by_side.items():
            used = [self.wheel_info[w]['seq'] for w in wheels if self.wheel_info[w].get('seq')]
            next_seq = max(used) + 1 if used else 1

            # 번호가 없는 바퀴만 앞(Z 최대) -> 뒤 순으로 정렬해 다음 번호부터 부여
            new_wheels = [w for w in wheels if not self.wheel_info[w].get('seq')]
            new_wheels.sort(key=lambda w: (self.wheel_info[w]['bounding_box'][2]
                                           + self.wheel_info[w]['bounding_box'][5]) / 2.0,
                            reverse=True)
            for w in new_wheels:
                self.wheel_info[w]['seq'] = next_seq
                next_seq += 1

        return self.wheel_info

    def createJoint(self):
        '''
        기능:
            해당 바퀴 중심축에 조인트 생성
        파라미터:
            없음
        리턴값:
            바퀴 정보 (dict)
        '''
        for wheel in list(self.wheel_info.keys()):  # list() 파이썬3로 넘어가면 dict.keys()가 리스트 형태가 아니어서 문제가 될 수 있음
            bbox = self.wheel_info[wheel].get('bounding_box')  # 바운딩 박스가 없으면 넘어감
            if not bbox:
                cmds.warning('[createJoint] bounding_box 없음: {}'.format(wheel))
                continue

            wheel_jnt = self.wheel_info[wheel].get('joint')

            if wheel_jnt and cmds.objExists(wheel_jnt):  # wheel_info 안에 등록은 되어있는데 scene에 조인트가 존재하지 않은 경우
                continue

            if not isUsdNode(wheel):  # USD 부품은 히스토리가 없음
                try:
                    cmds.DeleteHistory(wheel)
                except Exception:
                    pass  # 히스토리가 없는 경우 예외 무시

            # 확정된 side/seq로 스킨 조인트 이름을 직접 조립 (메쉬 이름과 무관)
            # 예: 왼쪽 앞바퀴 -> L_Skin_wheel_001_JNT
            info = self.wheel_info[wheel]
            new_joint_name = wheel_node_name('JNT', info.get('side'), info.get('seq'), function='Skin')

            if not cmds.objExists(new_joint_name):
                jnt = cmds.createNode('joint', n=new_joint_name)
                cmds.setAttr('{}.radius'.format(jnt), 5)
                matchJointToNode(jnt, wheel)  # 바운딩박스 중심에 조인트 위치 맞추기 (메쉬/USD 공용)
                self.wheel_info[wheel]['joint'] = jnt
            else:
                self.wheel_info[wheel]['joint'] = new_joint_name
                cmds.warning("[createJoint] 이미 조인트 있음: {}".format(new_joint_name))

        #print ("createJoint 함수 완료")
        return self.wheel_info

    def createMainWheelController(self):
        '''
        기능:
            바퀴 조인트를 기준으로 main 컨트롤러를 만들어준다
        파라미터:
            없음
        리턴값:
            [바퀴 main 컨트롤러 이름, 바퀴 main NUL 이름] -> {wheel_info} 에 추가
        '''
        wheelMain_curve_points = _CURVES["wheelMain"]

        for wheel in list(self.wheel_info.keys()):
            jnt = self.wheel_info[wheel].get('joint')  # [wheel][joint] 는 해당 값이 없으면 keyError가 나는데 .get은 값이 없으면 None을 리턴해줘서 더 안정적이다.
            if not jnt or not cmds.objExists(jnt):  # 값은 있는데 씬에서 object가 삭제된 경우도 있을 수 있기 때문에 더 완벽하게 처리함
                cmds.warning("[createMainWheelController] joint 없음: {}".format(wheel))
                continue

            wheel_main = self.wheel_info[wheel].get('main_controller')

            if wheel_main:
                main_Con = wheel_main['con']
            else:
                main_Con = None

            if wheel_main and cmds.objExists(main_Con):  # wheel_info 안에 등록은 되어있는데 scene에 조인트가 존재하지 않은 경우
                continue

            info = self.wheel_info[wheel]
            con_name = wheel_node_name('CON', info.get('side'), info.get('seq'))  # 예: L_wheel_001_CON

            # 컨트롤러 생성
            if not cmds.objExists(con_name):
                con, nul = self.aux.makeCurve(jnt, wheelMain_curve_points, con_name)
            else:
                con, nul = con_name, replace_suffix(con_name, 'NUL')  # 이미 있으면 이름만 처리(CON -> NUL)

            # 컨트롤러 색상 지정
            side = self.wheel_info[wheel].get('side')
            if side == 'left':
                self.aux.replaceColor(con, 'blue')
            elif side == 'right':
                self.aux.replaceColor(con, 'red')
            elif side == 'center':
                self.aux.replaceColor(con, 'yellow')
            else:
                cmds.warning("[createMainWheelController] side 정보 없음: {}".format(wheel))
                continue

            # 딕셔너리에 main Controller 저장
            self.wheel_info[wheel]['main_controller'] = {'con': con, 'nul': nul}
        #print ("createMainWheelController 함수 완료")

        return self.wheel_info

    def createSubWheelController(self):
        '''
        기능:
            바퀴 조인트를 기준으로 sub컨트롤러를 만들어준다
        파라미터:
            없음
        return:
            [바퀴 sub 컨트롤러 이름, 바퀴 sub NUL 이름] -> {wheel_info} 에 추가
        '''
        wheelSub_L_curve_points = _CURVES["wheelSub_L"]
        wheelSub_R_curve_points = _CURVES["wheelSub_R"]

        for wheel in list(self.wheel_info.keys()):
            jnt = self.wheel_info[wheel].get('joint')  # [wheel][joint] 는 해당 값이 없으면 keyError가 나는데 .get은 값이 없으면 None을 리턴해줘서 더 안정적이다.
            if not jnt or not cmds.objExists(jnt):  # 값은 있는데 씬에서 object가 삭제된 경우도 있을 수 있기 때문에 더 완벽하게 처리함
                cmds.warning("[createSubWheelController] joint 없음: {}".format(wheel))
                continue

            wheel_sub = self.wheel_info[wheel].get('sub_controller')

            if wheel_sub:
                sub_Con = wheel_sub['con']
            else:
                sub_Con = None

            if wheel_sub and cmds.objExists(sub_Con):  # 중복방지
                continue

            # 'sub'는 기능이 아니므로 Position 슬롯에 둔다
            info = self.wheel_info[wheel]
            sub_con_name = wheel_node_name('CON', info.get('side'), info.get('seq'), position='sub')  # 예: L_wheel_sub_001_CON

            # 컨트롤러 생성
            if not cmds.objExists(sub_con_name):
                side = self.wheel_info[wheel].get('side')
                if side in ['left', 'center']:
                    con, nul = self.aux.makeCurve(jnt, wheelSub_L_curve_points, sub_con_name)
                elif side == 'right':
                    con, nul = self.aux.makeCurve(jnt, wheelSub_R_curve_points, sub_con_name)
                else:
                    cmds.warning("[createSubWheelController] side 정보 없음: {}".format(wheel))
                    continue
            else:  # 이미 있으면 이름만 처리
                con = sub_con_name
                nul = replace_suffix(sub_con_name, 'NUL')  # Sub_xxx_CON -> Sub_xxx_NUL

            # 컨트롤러 색상 지정
            side = self.wheel_info[wheel].get('side')
            if side == 'left':
                self.aux.replaceColor(con, 'sky')
            elif side == 'right':
                self.aux.replaceColor(con, 'peach')
            elif side == 'center':
                self.aux.replaceColor(con, 'yellow')

            # 딕셔너리에 sub Controller 저장
            self.wheel_info[wheel]['sub_controller'] = {'con': con, 'nul': nul}

        return self.wheel_info

    def createWheelNulls(self):  # 이름 따야해서 조인트 선택하기로 함
        '''
        기능 : 선택한 조인트 위치에 autoWheel을 위한 세팅
        파라미터 :
            없음
        리턴값 :
            auto_NUL_name, wheelAll_NUL_Name (str) -> {wheel_info} 에 추가
        '''
        for wheel in list(self.wheel_info.keys()):
            jnt = self.wheel_info[wheel].get('joint')
            if not jnt or not cmds.objExists(jnt):
                cmds.warning("[createWheelNulls] 조인트 없음: {}".format(wheel))
                continue

            nulls = self.wheel_info[wheel].get('nulls')

            if nulls:
                auto_nul = nulls['auto_NUL']
            else:
                auto_nul = None

            if nulls and cmds.objExists(auto_nul):  # 중복방지
                continue

            try:
                joint_position = cmds.xform(jnt, q=True, ws=True, t=True)
            except Exception as e:
                cmds.warning("[createWheelNulls] 조인트 위치를 가져오지 못했습니다.: {}".format(jnt))
                continue

            # 널 이름: 확정된 side/seq로 직접 조립 (예: L_Auto_wheel_001_NUL)
            info = self.wheel_info[wheel]
            auto_NUL_name = wheel_node_name('NUL', info.get('side'), info.get('seq'), function='Auto')
            wheelAll_NUL_Name = wheel_node_name('NUL', info.get('side'), info.get('seq'), function='WheelAll')

            if not cmds.objExists(auto_NUL_name):  # 중복방지
                auto_NUL = cmds.createNode('transform', n=auto_NUL_name)
                cmds.xform(auto_NUL, ws=True, t=joint_position)
            else:  # 중복되었다면 이름만 전달
                auto_NUL = auto_NUL_name

            if not cmds.objExists(wheelAll_NUL_Name):
                wheelAll_NUL = cmds.createNode('transform', n=wheelAll_NUL_Name)
                cmds.xform(wheelAll_NUL, ws=True, t=joint_position)
            else:
                wheelAll_NUL = wheelAll_NUL_Name

            # parent hierarchy
            try:
                cmds.parent(wheelAll_NUL, auto_NUL)
            except Exception as e:  # 이미 hierarchty로 들어가있으면 지나감
                print(e)
                pass

            # 딕셔너리에 저장
            self.wheel_info[wheel]['nulls'] = {
                'auto_NUL': auto_NUL,
                'wheelAll_NUL': wheelAll_NUL
            }

        return self.wheel_info

    def hierarchyWheelController(self):
        '''
        기능:
            컨트롤러 및 널 노드를 parentHierarchy로 연결
        파라미터:
            없음
        리턴값:
            바퀴 정보 (wheel_info) # dict
        '''
        # wheel_GRP 생성
        if cmds.objExists('wheel_GRP'):
            pass
        else:
            cmds.createNode('transform', n="wheel_GRP")

        for wheel in list(self.wheel_info.keys()):
            info = self.wheel_info[wheel]

            main_con = info.get('main_controller', {}).get('con')  # info.get('main_controller').get('con') 이라고 썼는데 만약 'main_controller' 키가 없다면 keyError가 난다.
            main_nul = info.get('main_controller', {}).get('nul')
            sub_con = info.get('sub_controller', {}).get('con')
            sub_nul = info.get('sub_controller', {}).get('nul')
            auto_NUL = info.get('nulls', {}).get('auto_NUL')
            wheelAll_NUL = info.get('nulls', {}).get('wheelAll_NUL')

            # wheelAll_NUL → auto_NUL → sub_con → sub_nul → main_con → main_nul
            # 재진입 가드: 이미 해당 부모의 자식이면 parent를 다시 호출하지 않는다(추가 빌드 시 'already a child' 에러 방지).
            try:
                if auto_NUL and sub_con and cmds.listRelatives(auto_NUL, p=True) != [sub_con]:
                    cmds.parent(auto_NUL, sub_con)
                if sub_nul and main_con and cmds.listRelatives(sub_nul, p=True) != [main_con]:
                    cmds.parent(sub_nul, main_con)
            except Exception as e:
                cmds.warning("[hierarchyWheelController] parent 처리 중 오류: {}".format(e))
                continue

            # parent 연결
            try:
                if main_nul and cmds.listRelatives(main_nul, p=True) != ['wheel_GRP']:
                    cmds.parent(main_nul, 'wheel_GRP')
            except RuntimeError as e:
                cmds.warning("[wheelHierarchy] parent 실패: {0} / 에러: {1}".format(main_nul, e))

        return self.wheel_info

    def parentConstraintWheel(self):
        '''
        기능:
            auto_NUL과 joint를 parentConstraint로 연결
        파라미터:
            없음
        리턴값:
            바퀴 정보 (wheel_info) # dict
        '''
        for wheel in list(self.wheel_info.keys()):
            info = self.wheel_info[wheel]
            wheel_NUL = info.get('nulls', {}).get('wheelAll_NUL')
            jnt = info.get('joint')
            if not wheel_NUL or not jnt or not cmds.objExists(jnt):
                cmds.warning("[parentConstraintWheel] wheel_NUL 또는 joint 없음 {}".format(wheel))
                continue

            existing = cmds.listConnections(jnt, type='parentConstraint')  # 조인트에 parentConstraint가 연결 되어있는지 확인하고 연결이 없거나 다른거로 연결되어있으면 None
            if existing:  # 중복방지
                continue

            try:
                cmds.parentConstraint(wheel_NUL, jnt, mo=1)
            except Exception as e:
                cmds.warning("[parentConstraintWheel] parentConstraint 오류: {}".format(wheel))
                continue

        return self.wheel_info

    # frame_NUL이 있으면 조인트들을 하이라키 시켜버리기
    def jointHierarchy(self):
        '''
        기능:
            이미 빌드가 끝난 뒤 추가로 바퀴 빌드를 원할 경우
        '''
        if not cmds.objExists('frameSuspension_NUL'):
            return

        for wheel, info in self.wheel_info.items():
            if cmds.listRelatives(info['joint'], p=True) != ['frameSuspension_NUL']:
                cmds.parent(info['joint'], 'frameSuspension_NUL')  # wheel_info 딕셔너리의 벨류값들 중 2번째 인덱스에 해당하는 값이 조인트를 나타냄
            else:
                continue


# ============================================================================
#  AutoWheel  -  이동거리 기반 바퀴 자동 회전 노드 네트워크
# ============================================================================
class AutoWheel(object):
    def __init__(self, wheel_info=None):
        self.wheel_info = wheel_info or {}
        self.aux = Auxillary()  # 부모 클래쓰에서 선언됐기 때문에 생략
        # 증분 빌드용: 지정되면 그 바퀴들만 처리(추가 빌드 시 기존 바퀴 재연결 방지). None이면 전체 처리.
        self.only_wheels = None

    def _skipWheel(self, wheel):
        '''only_wheels가 지정된 경우, 그 집합에 없는 바퀴는 건너뛴다(증분 빌드).'''
        return self.only_wheels is not None and wheel not in self.only_wheels

    def measureDiameter(self):
        '''
        기능 :
            wheel_info에서 바퀴의 바운딩 박스 정보를 가져와 지름을 구해준다.
        파라미터 :
            None
        return :
            None
        '''
        for wheel, info in self.wheel_info.items():
            if self._skipWheel(wheel):
                continue
            bbox = info.get('bounding_box')
            if not bbox or len(bbox) < 6:  # bounding_box가 제대로 계산되지 않았을 때
                cmds.warning("[measureDiameter] {} : bounding_box 없음/형식 오류".format(wheel))
                continue
            # 바운딩 박스의 폭 (Z축) 기준으로 지름과 반지름 계산
            # bbox[0], bbox[3]은 X축을 나타내고 bbox[1], bbox[4]는 Y축을 나타내고 bbox[2], bbox[5]는 Z축을 나타낸다.
            diameter = float(bbox[5]) - float(bbox[2])
            info['diameter'] = diameter
        return self.wheel_info

    def wheelEtc(self):
        '''
        기능 :
            skin 조인트 리스트를 기준으로 각 바퀴별로 autoWheel을 위한 기능 세팅을 해준다.
        파라미터 :
            None
        리턴값 :
            (nul 이름, 오리엔트 nul 이름, 포인트 nul 이름, 컨트롤러 이름, 로케이터 이름)
            이렇게 튜플 형태로 묶여서 리스트로 뱉어냅니다.
        '''
        tireAuto_grp = "tireAuto_GRP"  # autoWheel을 만드는 노드들을 한곳에 정리
        grp = tireAuto_grp  # 추가 빌드 시 그룹이 이미 존재해도 이름을 항상 확보(아래 initScale 연결의 grp 미정의 NameError 방지)
        if not cmds.objExists(tireAuto_grp):
            grp = cmds.createNode('transform', n=tireAuto_grp)
        if cmds.objExists('place_CON') and cmds.attributeQuery('initScale', node='place_CON', exists=True):
            for ax in ("X", "Y", "Z"):
                dst = "{0}.scale{1}".format(grp, ax)
                if cmds.isConnected("place_CON.initScale", dst):  # 추가 빌드 시 이미 연결돼 있으면 경고 없이 건너뜀
                    continue
                try:
                    cmds.connectAttr("place_CON.initScale", dst)
                except Exception:
                    pass

        for wheel, info in self.wheel_info.items():
            if self._skipWheel(wheel):
                continue
            jnt = info.get('joint')
            if not jnt or not cmds.objExists(jnt):
                cmds.warning("[wheelEtc] {}: joint 없음".format(wheel))
                continue

            auto_block = info.get('auto', {})
            # autoWheel 노드 이름: 확정된 side/seq로 직접 조립 (예: L_AutoWheel_wheel_001_CON)
            side, seq = info.get('side'), info.get('seq')
            autoCon = auto_block.get('autoCon') or wheel_node_name('CON', side, seq, function='AutoWheel')
            autoNul = auto_block.get('autoNul') or wheel_node_name('NUL', side, seq, function='AutoWheel')
            orientNul = auto_block.get('orientNul') or wheel_node_name('NUL', side, seq, function='AutoOrient')
            pointNul = auto_block.get('pointNul') or wheel_node_name('NUL', side, seq, function='AutoPoint')
            locName = auto_block.get('locName') or wheel_node_name('LOCF', side, seq)  # LOCF(F 계열 4자 descriptor)는 CONF와 함께 보류 — 기존 접미사 유지

            pos = cmds.xform(jnt, q=True, ws=True, t=True)

            if not cmds.objExists(orientNul):
                orientNul = cmds.createNode('transform', n=orientNul)
                cmds.xform(orientNul, ws=True, t=pos)
            if not cmds.objExists(pointNul):
                pointNul = cmds.createNode('transform', n=pointNul)
                cmds.xform(pointNul, ws=True, t=pos)
            if not cmds.objExists(autoNul):
                autoNul = cmds.createNode('transform', n=autoNul)
                cmds.xform(autoNul, ws=True, t=pos)
            if not cmds.objExists(autoCon):
                autoCon = cmds.createNode('transform', n=autoCon)
                cmds.xform(autoCon, ws=True, t=pos)
            if not cmds.objExists(locName):
                locName = cmds.spaceLocator(name=locName)[0]
                cmds.xform(locName, ws=True, t=pos)
                try:
                    cmds.setAttr("{}.visibility".format(locName), 0)
                except Exception:
                    pass

            # hierarchy 정리
            try:
                # pointNul -> orientNul -> tireAuto_GRP
                if cmds.listRelatives(pointNul, p=True) != [orientNul]:  # 이미 하위구조상태인지 확인
                    cmds.parent(pointNul, orientNul)
                if cmds.listRelatives(orientNul, p=True) != [tireAuto_grp]:  # 이미 하위구조상태인지 확인
                    cmds.parent(orientNul, tireAuto_grp)

                if cmds.listRelatives(autoCon, p=True) != [autoNul]:
                    cmds.parent(autoCon, autoNul)
                if cmds.listRelatives(locName, p=True) != [autoCon]:
                    cmds.parent(locName, autoCon)
                if cmds.listRelatives(autoNul, p=True) != [tireAuto_grp]:
                    cmds.parent(autoNul, tireAuto_grp)

            except Exception as e:
                cmds.warning("[wheelEtc] {0}: parent 오류: {1}".format(wheel, e))

            info['auto'] = {
                'orientNul': orientNul,
                'pointNul': pointNul,
                'locName': locName,
                'autoNul': autoNul,
                'autoCon': autoCon
            }

        return self.wheel_info

    def setupConstriant(self):
        '''
        기능:
            autoWheel을 위한 연결(move_CON이 없으면 실행이 불가능함)
        파라미터:
            None
        리턴값:
            None
        '''
        for wheel, info in self.wheel_info.items():
            if self._skipWheel(wheel):
                continue
            auto = info.get('auto', {})
            orientNul = auto.get('orientNul')
            pointNul = auto.get('pointNul')
            locName = auto.get('locName')
            autoNul = auto.get('autoNul')
            autoCon = auto.get('autoCon')

            # 필수 노드 검증
            if not (orientNul and pointNul and locName):
                cmds.warning("[setupConstriant] {}: auto 불완전".format(wheel))
                continue

            # 1) LOCF -> pointNul (이미 pointConstraint가 있으면 건너뜀 — 추가 빌드 시 중복 컨스트레인트 방지)
            if not (cmds.listConnections(pointNul, type='pointConstraint') or []):
                try:
                    cmds.pointConstraint(locName, pointNul, mo=1)
                except Exception:
                    pass

            # 2) controller -> orientNul
            if autoCon and cmds.objExists(autoCon):
                if not (cmds.listConnections(orientNul, type='orientConstraint') or []):
                    try:
                        cmds.orientConstraint(autoCon, orientNul, mo=1)
                    except Exception:
                        pass
            else:
                cmds.warning("[setupConstriant] {}: 컨트롤러가 없습니다.".format(wheel))

            # 3) move_CON -> orientNul
            if cmds.objExists("move_CON"):
                if not (cmds.listConnections(orientNul, type='pointConstraint') or []):
                    try:
                        cmds.pointConstraint("move_CON", orientNul, mo=1)
                    except Exception:
                        pass

        return self.wheel_info

    def createAutoWheel(self):
        '''
        기능:
            autoWheel로써 핵심 기능
        파라미터:
            None
        리턴값:
            None
        '''
        root_ctrl = "C_root_CON"
        if not cmds.objExists(root_ctrl):
            cmds.warning("[createAutoWheel] '{}'이 없습니다".format(root_ctrl))
            return self.wheel_info

        # autoWheel 속성이 없는지 확인 후 생성
        if not cmds.attributeQuery('autoWheel', node=root_ctrl, exists=True):
            try:
                cmds.addAttr(root_ctrl, ln='autoWheel', at='double', min=0, max=1, dv=1, k=True)
            except Exception as e:
                cmds.warning("[createAutoWheel] 'autoWheel' 어트리뷰트 추가 실패: {}".format(e))

        for wheel, info in self.wheel_info.items():
            if self._skipWheel(wheel):
                continue
            # 지름 가져오기
            diameter = info.get("diameter")
            if diameter is None:
                bbox = info.get('bounding_box')
                if bbox:
                    diameter = float(bbox[5] - bbox[2])  # z축 길이
                    info['diameter'] = diameter
                else:
                    cmds.warning("[createAutoWheel] 지름, 바운딩박스 없음: {}".format(wheel))
                    continue

            auto_nul = (info.get('nulls') or {}).get('auto_NUL')
            point_nul = (info.get('auto') or {}).get('pointNul')
            if not auto_nul or not cmds.objExists(auto_nul):
                cmds.warning("[createAutoWheel] auto_NUL 없음: {}".format(wheel))
                continue
            if not point_nul or not cmds.objExists(point_nul):
                cmds.warning("[createAutoWheel] pointNul 없음: {}".format(wheel))
                continue

            # md 노드 이름은 메쉬 이름이 아니라 side+seq 기반(nameConvention)으로 조립한다.
            # (메쉬 이름 의존 시 특수문자가 들어가면 Maya가 sanitize → 이름 불일치로 멱등화/삭제가 깨짐)
            # 이미 있으면 재사용한다(반복 빌드 시 _md1/_md2 고아 노드 누적 방지). setAttr/connectAttr(f=True)는 멱등.
            side, seq = info.get('side'), info.get('seq')

            # 1) 원주 = 지름 * π
            circ_md = wheel_node_name('MPD', side, seq, function='AutoCircumference')
            if not cmds.objExists(circ_md):
                circ_md = cmds.createNode('multiplyDivide', n=circ_md)
            cmds.setAttr(circ_md + '.operation', 1)          # Multiply
            cmds.setAttr(circ_md + '.input1X', float(diameter))
            cmds.setAttr(circ_md + '.input2X', 3.141592)

            # 2) 회전수 = 이동거리(Z) / 원주
            rot_md = wheel_node_name('MPD', side, seq, function='AutoRotation')
            if not cmds.objExists(rot_md):
                rot_md = cmds.createNode('multiplyDivide', n=rot_md)
            cmds.setAttr(rot_md + '.operation', 2)           # Divide
            cmds.connectAttr(point_nul + '.translateZ', rot_md + '.input1X', f=True)
            cmds.connectAttr(circ_md + '.outputX', rot_md + '.input2X', f=True)

            # 3) 각도(도) = 회전수 * 360
            deg_md = wheel_node_name('MPD', side, seq, function='AutoDegree')
            if not cmds.objExists(deg_md):
                deg_md = cmds.createNode('multiplyDivide', n=deg_md)
            cmds.setAttr(deg_md + '.operation', 1)           # Multiply
            cmds.connectAttr(rot_md + '.outputX', deg_md + '.input1X', f=True)
            cmds.setAttr(deg_md + '.input2X', 360)

            # 4) 토글 적용 = 각도 * C_root_CON.autoWheel(0~1)
            toggle_md = wheel_node_name('MPD', side, seq, function='AutoToggle')
            if not cmds.objExists(toggle_md):
                toggle_md = cmds.createNode('multiplyDivide', n=toggle_md)
            cmds.setAttr(toggle_md + '.operation', 1)        # Multiply
            cmds.connectAttr(deg_md + '.outputX', toggle_md + '.input1X', f=True)
            cmds.connectAttr(root_ctrl + '.autoWheel', toggle_md + '.input2X', f=True)

            # 5) auto_NUL.rotateX에 최종 연결
            cmds.connectAttr(toggle_md + '.outputX', auto_nul + '.rotateX', f=True)

            # 6) 메인 컨트롤러 NUL을 루트에 따라가게(중복 제어 방지)
            autoNul = (info.get('auto') or {}).get('autoNul')
            if autoNul and cmds.objExists(autoNul):
                existing = cmds.listConnections(autoNul, type='parentConstraint') or []
                if not existing:
                    try:
                        cmds.parentConstraint(root_ctrl, autoNul, mo=1)
                    except Exception as e:
                        cmds.warning("[createAutoWheel] parentConstraint 실패: {0} -> {1} / {2}".format(root_ctrl, autoNul, e))

        return self.wheel_info

    def connectWheelAll(self):
        '''
        기능:
            wheelAll 연결
        파라미터:
            None
        '''
        root_ctrl = "C_root_CON"
        if not cmds.objExists(root_ctrl):
            cmds.warning("[connectWheelAll] '{}'이 없습니다".format(root_ctrl))
            return self.wheel_info

        # wheelAll 속성이 없는지 확인 후 생성
        if not cmds.attributeQuery('wheelAll', node=root_ctrl, exists=True):
            try:
                cmds.addAttr(root_ctrl, ln='wheelAll', at='double', dv=0.0, k=True)
            except Exception as e:
                cmds.warning("[connectWheelAll] 'wheelAll' 어트리뷰트 추가 실패: {}".format(e))
                return self.wheel_info

        for wheel, info in self.wheel_info.items():
            if self._skipWheel(wheel):
                continue
            wheelAll_nul = (info.get('nulls') or {}).get('wheelAll_NUL')
            if not wheelAll_nul or not cmds.objExists(wheelAll_nul):
                cmds.warning("[connectWheelAll] {}: wheelAll_NUL없음".format(wheel))
                continue

            dst_attr = "{}.rotateX".format(wheelAll_nul)
            src_attr = "{}.wheelAll".format(root_ctrl)

            # 연결 (기존 연결이 있어도 강제 갱신)
            try:
                cmds.connectAttr(src_attr, dst_attr, f=True)
            except Exception as e:
                cmds.warning("[connectWheelAll] 연결 실패: {0} -> {1} / {2}".format(src_attr, dst_attr, e))

        return self.wheel_info


# ============================================================================
#  MakingBank  -  Bank(기울기) 컨트롤러
# ============================================================================
class MakingBank(object):  # 클래스 상속은 부모 클래스의 함수를 자식 클래스가 그대로 사용할 수 있게 하기 위함이지 데이터 전달을 위해 쓰는건 아니다.
    def __init__(self, wheel_info=None, root_info=None):  # 선택적 인자
        self.bank_info = {}  # 인스턴스별로 독립적이어야함
        self.wheel_info = wheel_info or {}  # wheel_info 받아오기 # A or B 이면 A 가 참이면 A 이고 A가 거짓이면 B가 된다
        self.root_info = root_info or {}  # root_info 받아오기

        self.aux = Auxillary()  # 부모 클래쓰에서 선언됐기 때문에 생략

    def getBankCoordinates(self):  # bank를 위한 좌표 따내기
        '''
        기능:
            wheel_info안에 들어있는 바퀴 리스트들의 bank 좌표 따내기(좌우에 따라 구하는 bank좌표값 다름)
        파라미터:
            없음
        리턴값:
            없음
        '''
        for wheel, info in self.wheel_info.items():
            wheel_bbox = info['bounding_box']
            wheel_dir = info['side']

            if wheel_dir == 'left':
                xmax = wheel_bbox[3]

                zmin = wheel_bbox[2]
                zmax = wheel_bbox[5]
                zavg = (zmin + zmax) / 2

                info['bank_xform'] = [xmax, 0, zavg]

            elif wheel_dir == 'right':
                xmin = wheel_bbox[0]

                zmin = wheel_bbox[2]
                zmax = wheel_bbox[5]
                zavg = (zmin + zmax) / 2

                info['bank_xform'] = [xmin, 0, zavg]

            else:  # 바퀴가 center인 경우
                #print ("가운데에 있는 바퀴는 bank를 생성하지 않습니다.")
                info['bank_xform'] = None

    def createWheelBankController(self):
        '''
        기능:
            wheel_info에서 좌표를 추출해서 맨앞과 맨 뒤 구분 후 bank 컨트롤러 생성
        파라미터:
            없음
        리턴값:
            bank_info
        '''
        #print ('추출해낸 좌표값들 중 맨앞과 맨뒤 구분해내기')
        bankController_grp = []

        L_front, R_front = None, None
        L_back, R_back = None, None

        L_max_z, L_min_z = float('-inf'), float('inf')  # 음의 무한대, 양의 무한대
        R_max_z, R_min_z = float('-inf'), float('inf')

        for wheel, info in self.wheel_info.items():  # 딕셔너리 안에서 key, value값 추출하기
            if info['side'] == 'center':
                continue

            # 앞바퀴, 뒷바퀴 구분하기
            bank_z = info['bank_xform'][2]

            if info['side'] == 'left':  # 왼쪽 바퀴의 최대, 최소 구하기
                if bank_z > L_max_z:
                    L_max_z = bank_z
                    L_front = wheel
                if bank_z < L_min_z:
                    L_min_z = bank_z
                    L_back = wheel
            elif info['side'] == 'right':  # 왼쪽 바퀴의 최대, 최소 구하기
                if bank_z > R_max_z:
                    R_max_z = bank_z
                    R_front = wheel
                if bank_z < R_min_z:
                    R_min_z = bank_z
                    R_back = wheel

        # 바로 위에서 맨앞과 맨뒤 바퀴를 추출해냈고 그걸 아래 포문에 리스트로 넣음
        for wheel in [L_front, R_front, L_back, R_back]:
            if not wheel:
                continue
            info = self.wheel_info[wheel]
            bank_coords = info['bank_xform']
            loc = cmds.spaceLocator()[0]
            cmds.xform(loc, ws=True, t=bank_coords)  # 로케이터의 위치를 해당 좌표로 이동

            # 로케이터가 있어야 컨트롤러를 만들 수 있게 makeCurve 함수를 짜놓아서 locator를 만들었음
            bank_curve_points = _CURVES["bank"]
            # 컨트롤러 이름: 확정된 side/seq로 직접 조립 (예: L_Bank_wheel_001_CON)
            name = wheel_node_name('CON', info.get('side'), info.get('seq'), function='Bank')

            if not cmds.objExists(name):
                con, nul = self.aux.makeCurve(loc, bank_curve_points, name)
            else:
                con = name
                nul = replace_suffix(con, 'NUL')  # Bank_xxx_CON -> Bank_xxx_NUL

            cmds.delete(loc)  # 로케이터는 위치만 잡아주고 삭제

            #색깔 넣기
            color = 'blue' if info['side'] == 'left' else 'red'  # 삼향 연산자
            self.aux.replaceColor(con, color)

            # bank_info를 딕셔너리로 관리
            self.bank_info[wheel] = {
                'con': con,
                'nul': nul
            }

        return self.bank_info

    def createBodyBankController(self):
        '''
        기능:
            root_info에서 좌표를 추출해서 맨앞과 맨 뒤 구분 후 bank 컨트롤러 생성
        파라미터:
            없음
        리턴값:
            bank_info
        '''
        bank_curve_points = _CURVES["bank"]

        root = next(iter(self.root_info))  # root가 하나임이 확실하기 때문에 for문 대신 이렇게 바꿈
        info = self.root_info[root]
        bbox = info['bounding_box']
        minZ, maxZ = bbox[2], bbox[5]

        controllers = {}  # 각 NUL/CON을 임시 저장

        for suffix, zval in [('back', minZ), ('front', maxZ)]:
            pos = [0, 0, zval]
            loc = cmds.spaceLocator()[0]
            cmds.xform(loc, ws=True, t=pos)
            # bank 이름: V2 규칙으로 조립 — Side(C, 차체는 중앙) + Function(Bank) + PartName(root 키에서 추출) + Position(back/front) + CON
            # 예) 키 'root' -> 'C_Bank_root_back_CON', 'carBody_PLY' -> 'C_Bank_carBody_back_CON'
            # (키가 어떤 형태든 V2 슬롯으로 재조립되므로, 예전 replace('PLY', …) 방식에서 키에 'PLY'가
            #  없을 때 이름 중복("More than one object matches name") 에러가 나던 문제도 발생하지 않는다)
            name = derive_name(root, 'CON', side='C', function='Bank', position=suffix)
            if not cmds.objExists(name):
                con, nul = self.aux.makeCurve(loc, bank_curve_points, name)
            else:
                con = name
                nul = replace_suffix(name, 'NUL')  # C_Bank_xxx_CON -> C_Bank_xxx_NUL

            self.aux.replaceColor(con, 'yellow')
            cmds.delete(loc)

            controllers['{}_CON'.format(suffix)] = con
            controllers['{}_NUL'.format(suffix)] = nul

        # 네개의 값을 하나의 딕셔너리 value로 저장
        self.bank_info[root] = controllers

        return self.bank_info


# ============================================================================
#  MakingSuspension  -  서스펜션 컨트롤러
# ============================================================================
class MakingSuspension(object):  # new-style
    def __init__(self, wheel_info=None, root_info=None):
        self.aux = Auxillary()
        self.frame_nul = None

    def checkFunction(self, wheel_info=None, root_info=None):
        if not wheel_info or not root_info:
            print("[wheel_info], [root_info]가 없습니다.")
            return
        if not isinstance(wheel_info, dict) or not wheel_info:
            cmds.warning("[MakingSuspension] wheel_info가 비어있거나 딕셔너리가 아닙니다")
            self.wheel_info = {}
        else:
            self.wheel_info = wheel_info

        if not isinstance(root_info, dict) or not root_info:
            cmds.warning("[MakingSuspension] root_info가 비어있거나 딕셔너리가 아닙니다")
        else:
            self.root_info = root_info

    def createSuspensionController(self):
        '''
        기능:
            suspension 컨트롤러 생성, 자동차 몸체의 바운딩 박스 z축 길이만큼 +y방향에 위치
        리턴값:
            suspension 컨트롤러 이름, suspension nul 이름
        '''
        if cmds.objExists("suspension_NUL") or cmds.objExists("suspension_CON"):
            cmds.warning("[createSuspensionController] 이미 suspension 컨트롤러가 존재합니다.")
            return (False, False)

        if not self.root_info:
            cmds.warning("[createSuspensionController] root_info 데이터가 없습니다")
            return (False, False)

        root_keys = next(iter(self.root_info))
        if not root_keys:
            cmds.warning("[createSuspensionController] root_info에 key가 없습니다.")
            return (False, False)

        root_data = self.root_info[root_keys]
        if not isinstance(root_data, dict) or len(root_data) == 0:
            cmds.warning("[createSuspensionController] root_info의 값이 리스트/튜플이 아닙니다.")

        if isinstance(root_data, dict):
            bbox = root_data['bounding_box']
            suspension_ty = bbox[4]
        else:
            cmds.warning("[createSuspensionController] bounding_box 데이터가 올바르지 않습니다.")
            return (False, False)

        root_jntY = cmds.getAttr('{}.translateY'.format(root_data['joint']))
        suspension_ty += float(root_jntY)  # root 조인트 기준으로 바운딩 박스 Y 만큼 위에 위치시킴
        position = (0, suspension_ty, 0)
        locs = cmds.spaceLocator()
        if not locs:
            cmds.warning("[createSuspensionController] 로케이터 생성 실패")
        loc = locs[0]
        cmds.xform(loc, ws=True, t=position)

        con, nul = self.aux.makeCurve(loc, _CURVES["suspension"], "suspension_CON")
        cmds.delete(loc)
        self.aux.replaceColor(con, 'yellow')

        # 컨트롤러 limit
        try:
            cmds.transformLimits(con, ty=(-5, 5), ety=(True, True))
            cmds.transformLimits(con, tx=(-15, 15), etx=(True, True))
            cmds.transformLimits(con, tz=(-10, 10), etz=(True, True))

            # rotate 잠금
            for axis in ['X', 'Y', 'Z']:
                cmds.setAttr(con + ".rotate{}".format(axis), lock=True, keyable=False, channelBox=False)
            cmds.setAttr(con + ".visibility", lock=True, keyable=False, channelBox=False)
        except Exception as e:
            cmds.warning("[createSuspensionController] transformLimits 실패")
        return (con, nul)

    def createFrameNul(self):
        '''
        기능:
            frameSuspension_NUL transform 노드를 생성하고, 이미 존재하면 기존 노드를 반환
        '''
        name = 'frameSuspension_NUL'
        if cmds.objExists(name):
            cmds.warning("[createFrameNul] 이미 {0}가 존재합니다. 기존 노드를 반환합니다.".format(name))
            self.frame_nul = name
        else:
            self.frame_nul = cmds.createNode('transform', n=name)
        return self.frame_nul

    def connectSuspension(self, source, target):
        '''
        기능: suspension 컨트롤러를 연결하는 기능
        파라미터:
            source - suspension 컨트롤러 이름
            target - 'frameSuspension_NUL'
        '''
        if not (cmds.objExists(source) and cmds.objExists(target)):
            cmds.warning("[connectSuspension] source 또는 target 노드가 존재하지 않습니다.")
            return

        # 각 연결을 반복문으로 처리
        connect_data = [
            ('translateY', 0.3, 'translateY'),
            ('translateX', -0.3, 'rotateZ'),
            ('translateZ', 0.5, 'rotateX')
        ]

        for src_attr, mult, tgt_attr in connect_data:
            # nameConvention: Side=C, Function=Suspension, PartName=frame, Position=구동 대상 attr, Descriptor=MPD
            # 예: C_Suspension_frame_translateY_MPD / _rotateZ_MPD / _rotateX_MPD
            node_name = build_name('frame', 'MPD', side='C', function='Suspension', position=tgt_attr)
            if cmds.objExists(node_name):
                cmds.warning("[connectSuspension] multiplyDivde 노드'{0}'가 이미 존재합니다".format(node_name))
                mult_node = node_name
            else:
                mult_node = cmds.createNode("multiplyDivide", name=node_name)
            cmds.setAttr(mult_node + ".input2X", mult)
            cmds.connectAttr(source + "." + src_attr, mult_node + ".input1X", force=True)
            cmds.connectAttr(mult_node + ".outputX", target + "." + tgt_attr, force=True)


# ============================================================================
#  MakingHandle  -  핸들(앞바퀴 조향) 컨트롤러
# ============================================================================
class MakingHandle(object):
    def __init__(self, wheel_info=None, root_info=None):  # 선택적 인자
        self.wheel_info = wheel_info or {}  # A or B 이면 A 가 참이면 A 이고 A가 거짓이면 B가 된다
        self.root_info = root_info or {}  # A or B 이면 A 가 참이면 A 이고 A가 거짓이면 B가 된다
        self.aux = Auxillary()

    def createHandle(self):
        '''
        기능: 앞 바퀴 컨트롤러 생성(핸들 컨트롤러 생성)
        리턴값:
            컨트롤러 이름, nul 이름
        '''
        # 중복체크
        if cmds.objExists("frontHandle_NUL") or cmds.objExists("frontHandle_CON"):
            cmds.warning("[createHandle] 이미 frontHandle 컨트롤러가 존재합니다.")
            return (False, False)

        # root_info에서 bounding_box 추출
        if not self.root_info or not isinstance(self.root_info, dict):
            cmds.warning("[createHandle] root_info가 없거나 딕셔너리 형태가 아닙니다.")
            return (False, False)

        # 딕셔너리 값 중 첫번째 root값에서 bounding_box 찾기
        root = next(iter(self.root_info.keys()))  # 첫번째 key
        try:
            info = self.root_info[root]
            if isinstance(info, dict) and 'bounding_box' in info:
                bbox = info.get('bounding_box')
            else:
                cmds.warning("[createHandle] root_info 내부 구조를 파악할 수 없습니다.")
                return (False, False)
        except Exception as e:
            cmds.warning("[createHandle] root_info에서 bounding_box 추출 실패")
            return (False, False)

        if not bbox or not isinstance(bbox, (list, tuple)):
            cmds.warning("[createHandle] boundin_box 정보가 부족합니다.")
            return (False, False)

        handle_tz = bbox[5] + 5  # maxZ + 5

        loc = cmds.spaceLocator()[0]
        cmds.xform(loc, ws=True, t=(0, 0, handle_tz))

        # 컨트롤러 생성 (frontHandle 중복은 함수 시작에서 이미 차단됨)
        con, nul = self.aux.makeCurve(loc, _CURVES["handle"], "frontHandle_CON")
        cmds.delete(loc)  # 기준점을 잡아준 로케이터 지우기
        self.aux.replaceColor(con, 'yellow')

        # 채널 잠금
        for axis in ['X', 'Y', 'Z']:
            try:
                cmds.setAttr(con + ".scale{}".format(axis), lock=True, keyable=False, channelBox=False)
                cmds.setAttr(con + ".translate{}".format(axis), lock=True, keyable=False, channelBox=False)
            except:
                cmds.warning("[createHandle] translate, scale 채널 잠금 오류 발생")
                pass
        for axis in ['X', 'Z']:
            try:
                cmds.setAttr(con + ".rotate{}".format(axis), lock=True, keyable=False, channelBox=False)
            except:
                cmds.warning("[createHandle] rotate 채널 잠금 오류 발생")
                pass
        try:
            cmds.setAttr(con + ".visibility", lock=True, keyable=False, channelBox=False)
        except:
            cmds.warning("[createHandle] visibility 잠금 오류 발생")
            pass

        return con, nul

    def handleConnect(self, controller):
        front_wheels = [
            wheel for wheel, info in self.wheel_info.items()
            if info.get('bounding_box') and info['bounding_box'][5] > 0
        ]

        if len(front_wheels) < 2:  # 앞바퀴 두개가 없는 경우
            return False

        for wheel in front_wheels:
            info = self.wheel_info[wheel]
            main_nul = info.get('main_controller', {}).get('nul')
            if not main_nul or not cmds.objExists(main_nul):
                cmds.warning("[handleConnect] main_nul 없음 {}".format(wheel))
                continue

            src_attr = '{}.rotateY'.format(controller)
            dst_attr = '{}.rotateY'.format(main_nul)

            # 이미 연결됐는지 확인하기
            existing = cmds.listConnections(dst_attr, s=True, d=False)  # bool
            if existing and src_attr.split('.')[0] in existing:
                continue
            try:
                cmds.connectAttr(src_attr, dst_attr, force=True)
            except Exception as e:
                cmds.warning('connectAttr 실패: {} -> {} / 에러: {}'.format(src_attr, dst_attr, e))

        return True  # 모두 합치는 코드에서 쓰임


# ============================================================================
#  MakingDefault  -  DX 리그 기본 그룹/글로벌 컨트롤러 생성
# ============================================================================
class MakingDefault(object):
    def __init__(self):
        self.Color = {'red': 13, 'blue': 6, 'yellow': 17, 'peach': 20}
        self.aux = Auxillary()

    def createGroupNode(self):
        if cmds.objExists("dxRig1") is False:
            try:
                dxrig_node = cmds.createNode('dxRig', n='dxRig1')  # dxRig plug-in 필요
            except Exception:
                dxrig_node = cmds.createNode('transform', n='dxRig1')
        else:
            dxrig_node = "dxRig1"
        controllers_specs = [
            ('place', _CURVES["place"], 'dxRig1', 'blue'),
            ('direction', _CURVES["direction"], 'place_CON', 'yellow'),
            ('move', _CURVES["move"], 'direction_CON', 'red')
        ]
        for ctrl_name, pts, parent_name, color in controllers_specs:
            con_name, nul_name = "{}_CON".format(ctrl_name), "{}_NUL".format(ctrl_name)
            if not cmds.objExists(con_name):
                con, nul = self.aux.makeCurve(None, pts, con_name)
                cmds.parent(nul, parent_name)
                self.aux.replaceColor(con, color)
                try:
                    cmds.closeCurve(con, ch=True, ps=False, rpo=True, bb=0.5, bki=False, p=0.1)
                except Exception as e:
                    cmds.warning("[createGroupNode] 커브의 문제가 생겼습니다.")

            if con_name == 'place_CON':
                try:
                    if not cmds.attributeQuery('initScale', node='place_CON', exists=True):
                        cmds.addAttr('place_CON', ln='initScale', at='double', dv=1, k=True)  # ln(longname) 속성의 이름, at(attributeType) double: 부동소수점 타입, dv(defaultValue) 기본값, k(keyable) True: 채널박스에서 보이고 키를 줄 수 있음
                except Exception as e:
                    cmds.warning("[createGroupNode] 'initScale' 속성 추가 실패 {0}".format(e))

        group_names = [
            'transform_GRP', 'control_GRP', 'otherControl_GRP',
            'joint_GRP', 'skinJoint_GRP', 'frameSuspension_NUL',
            'noneTransform_GRP', 'geometry_GRP', 'auxillary_GRP'
        ]
        for grp in group_names:
            if cmds.objExists(grp) is False:
                cmds.group(n=grp, empty=True)

        #hierarchy로 정리

        func_name = 'createGroupNode'  # 경고 메시지 표기용 함수 이름

        def try_parent(source=None, destination=None, func=None):  # 내부 함수는 self를 쓰지 않음.
            if cmds.objExists(source):  # source가 없는경우
                if cmds.objExists(destination):  # destination이 없는 경우
                    try:
                        cmds.parent(source, destination)
                    except Exception as e:
                        cmds.warning("[{0}] {1}".format(func, e))
                else:
                    cmds.warning("[{0}] {1}가 존재하지 않습니다.".format(func, destination))
            else:
                cmds.warning("[{0}] {1}가 존재하지 않습니다.".format(func, source))

        # 반복적으로 쓰이는 구문이어서 함수화 시켰음
        try_parent(source='transform_GRP', destination=dxrig_node, func=func_name)
        try_parent('control_GRP', 'transform_GRP', func_name)
        try_parent('otherControl_GRP', 'control_GRP', func_name)
        try_parent('joint_GRP', 'transform_GRP', func_name)
        try_parent('skinJoint_GRP', 'joint_GRP', func_name)
        try_parent('frameSuspension_NUL', 'skinJoint_GRP', func_name)
        try_parent('noneTransform_GRP', dxrig_node, func_name)
        try_parent('geometry_GRP', 'noneTransform_GRP', func_name)
        try_parent('auxillary_GRP', 'noneTransform_GRP', func_name)

        print("default set Success")


# ============================================================================
#  MakingHierarchy  -  생성된 노드 전체 하이라키 정리
# ============================================================================
class MakingHierarchy(object):
    def __init__(self, wheel_info=None, root_info=None, bank_info=None):
        self.wheel_info = wheel_info or {}  # A or B 이면 A 가 참이면 A 이고 A가 거짓이면 B가 된다
        self.root_info = root_info or {}  # A or B 이면 A 가 참이면 A 이고 A가 거짓이면 B가 된다
        self.bank_info = bank_info or {}
        self.aux = Auxillary()  # 부모 클래쓰에서 선언됐기 때문에 생략

    def wheelHierarchy(self):
        '''
        기능:
            바퀴 정보(wheel_info)에서 각 바퀴의 메인 컨트롤러 NUL을 'C_body_CONF'에 parent 시킨다.
        '''
        if not isinstance(self.wheel_info, dict) or not self.wheel_info:
            cmds.warning("[wheelHierarchy] wheel_info가 비어있거나 딕셔너리가 아닙니다.")
            return

        if not cmds.objExists('wheel_GRP') or not cmds.objExists('C_body_CONF'):
            cmds.warning("[wheelHierarchy] 'C_body_CONF' or 'wheel_GRP'가 존재하지 않습니다.")
            return
        if cmds.listRelatives('wheel_GRP', p=True) == ['C_body_CONF']:
            #cmds.warning(("[wheelHierarchy] 'wheel_GRP'가 이미 'C_body_CONF'의 하위구조입니다."))
            return
        cmds.parent('wheel_GRP', 'C_body_CONF')

    def suspensionHierarchy(self):
        '''
        기능:
            suspension_NUL을 'C_body_CONF'에 parent로 정리하기
        '''
        suspension_nul = 'suspension_NUL'
        parent_node = 'C_body_CONF'

        if not cmds.objExists(suspension_nul):
            #cmds.warning("[suspensionHierarchy] '{0}'이 존재하지 않습니다.".format(suspension_nul))
            return

        if not cmds.objExists(parent_node):
            cmds.warning("[suspensionHierarchy] '{0}'이 존재하지 않습니다.".format(parent_node))
            return

        if cmds.listRelatives(suspension_nul, p=True) == [parent_node]:
            return
        try:
            cmds.parent(suspension_nul, parent_node)
        except RuntimeError as e:
            cmds.warning("[suspensionHierarchy] parent 실패: {0} -> {1} / 에러: {2}".format(suspension_nul, parent_node, e))

    def handleHierarchy(self):
        '''
        기능:
            handle_NUL을 'C_body_CONF'에 parent로 연결
        '''
        handle_nul = 'frontHandle_NUL'
        parent_node = 'C_body_CONF'

        if not cmds.objExists(handle_nul):  # 오류발생을 방지하기 위함이었지만 자전거같은 경우는 예외이기 때문에 경고창 삭제
            #cmds.warning("[handleHierarchy] '{0}'이 존재하지 않습니다.".format(handle_nul))
            return

        if not cmds.objExists(parent_node):
            cmds.warning("[handleHierarchy] '{0}'이 존재하지 않습니다.".format(parent_node))
            return

        try:
            cmds.parent(handle_nul, parent_node)
        except RuntimeError as e:
            cmds.warning("[handleHierarchy] parent 실패: {0} -> {1} / 에러: {2}".format(handle_nul, parent_node, e))

    def bankHierarchy(self):
        '''
        기능:
            bank 정보를 받아와서 hierarchy로 정리하기
        '''
        # 어떤 경로로 빠져나가더라도 bodyNulFHierarchy가 참조할 수 있도록 항상 먼저 초기화
        self.child_con = None
        self.parent_nul = None

        # bank_info 존재 여부 체크
        if not hasattr(self, 'bank_info') or not self.bank_info:
            #cmds.warning("[bankHierarchy] bank_info 데이터가 없습니다.") # 오류발생을 방지하기 위함이었지만 자전거같은 경우는 예외이기 때문에 경고창 삭제
            self.child_con = None
            self.parent_nul = None
            return

        wheel_values = []
        body_values = []
        back_con = None  # root bank 때문에
        back_nul = None  # root bank 때문에
        front_con = None  # root bank 때문에
        front_nul = None  # root bank 때문에
        for bank in self.bank_info.keys():
            bank_data = self.bank_info[bank]
            if isinstance(bank_data, dict):
                con = bank_data.get('con')
                nul = bank_data.get('nul')
                if con and nul:
                    wheel_values.append([con, nul])
                else:  # root bank 때문에
                    if not back_con:
                        back_con = bank_data.get('back_CON')
                    if not back_nul:
                        back_nul = bank_data.get('back_NUL')
                        body_values.append([back_con, back_nul])
                    if not front_con:
                        front_con = bank_data.get('front_CON')
                    if not front_nul:
                        front_nul = bank_data.get('front_NUL')
                        body_values.append([front_con, front_nul])
                    #cmds.warning("[bankHierarchy] {}의 CON 또는 NUL의 정보가 없습니다".format(bank))
            else:
                cmds.warning("[bankHierarchy] {}의 데이터 구조가 dict가 아닙니다".format(bank))
                return

        # 컨트롤러의 개수가 2개 미만이면 연결 의미 없음
        if len(wheel_values) < 2:
            cmds.warning("[bankHierarchy] bank 컨트롤러가 2개 미만입니다. hierarchy를 건너뜁니다.")
            return

        for i in range(len(wheel_values) - 1):
            nul = wheel_values[i][1]
            con = wheel_values[i + 1][0]
            if cmds.objExists(nul) and cmds.objExists(con):
                try:
                    cmds.parent(nul, con)
                except Exception as e:
                    cmds.warning('[bankHierarchy] {0} -> {1} parent 실패: {2}'.format(nul, con, e))
            else:
                cmds.warning("[bankHierarchy] {0} 또는 {1}가 존재하지 않습니다.".format(nul, con))

        if cmds.listRelatives(wheel_values[-1][1], p=True) != [body_values[0][0]]:  # 이미 하위구조인지 확인하는 절차
            cmds.parent(wheel_values[-1][1], body_values[0][0])  # body_values[0][0] -> back_CON

        if cmds.listRelatives(body_values[0][1], p=True) != [body_values[1][0]]:
            cmds.parent(body_values[0][1], body_values[1][0])

        # 가장 하위 CON, 상위 NUL 정보 저장
        self.child_con = wheel_values[0][0]  # bank 컨트롤러중 가장 하위에 위치한 컨트롤러 이름 추출
        self.parent_nul = body_values[-1][1]  # bank 컨트롤러 중 가장 상위에 위치한 컨트롤러의 NUL 이름 추출

    def bodyNulFHierarchy(self):
        '''
        기능:
            body_NULF을 hierarchy로 정리하기
        '''
        # 필수 속성 확인
        if not hasattr(self, 'child_con') or not hasattr(self, 'parent_nul'):
            cmds.warning('[bodyNulFHierarchy] self.child_con 또는 self.parent_nul 속성이 없습니다.')

        # 오브젝트 존재 확인
        if not cmds.objExists('C_body_NULF'):
            cmds.warning("[bodyNulFHierarchy] C_body_NULF 오브젝트가 없습니다.")
            return
        if not cmds.objExists('C_root_CON'):
            cmds.warning("[bodyNulFHierarchy] C_root_CON 오브젝트가 없습니다.")
            return
        if not cmds.objExists('C_body_CONF'):
            cmds.warning("[bodyNulFHierarchy] C_body_CONF 오브젝트가 없습니다.")
            return
        if not cmds.objExists('skinJoint_GRP'):
            cmds.warning("[bodyNulFHierarchy] skinJoint_GRP 오브젝트가 없습니다.")
            return

        try:
            cmds.parent('C_body_NULF', self.child_con)
            cmds.parent(self.parent_nul, 'C_root_CON')
            cmds.parentConstraint('C_body_CONF', 'skinJoint_GRP', mo=1)
        except Exception as e:
            if cmds.listRelatives('C_body_NULF', p=True) != ['C_root_CON']:
                cmds.parent('C_body_NULF', 'C_root_CON')  # 바퀴가 4개가 아니거나 홀수이거나 하면 bank를 만들지 않기 때문에 실행되어야하는 명령
            cmds.parentConstraint('C_body_CONF', 'skinJoint_GRP', mo=1)  # 바퀴가 4개가 아니어도 반드시 실행되어야하는 명령
            #cmds.warning("[bodyNulFHierarchy] 오류 발생: {0}".format(e))

    def rootHierarchy(self):
        '''
        기능:
            root_NUL을 hierarchy로 정리하기
        '''
        if cmds.listRelatives('C_root_NUL', p=True) == ['control_GRP']:
            return
        if cmds.objExists('C_root_NUL') and cmds.objExists('control_GRP'):
            try:
                cmds.parent('C_root_NUL', 'control_GRP')
            except RuntimeError as e:
                cmds.warning("[rootHierarchy] parent 실패: {0}".format(e))
        else:
            if not cmds.objExists('C_root_NUL'):
                cmds.warning("[rootHierarchy] C_root_NUL이 존재하지 않습니다")
            if not cmds.objExists('control_GRP'):
                cmds.warning("[rootHierarchy] control_GRP이 존재하지 않습니다")

    def hierarchyJoint(self):
        '''
        자동차 바디와 바퀴의 조인트를 frame_nul 아래로 parent
        '''
        if not cmds.objExists('frameSuspension_NUL'):
            cmds.warning("[hierarchyJoint] frame_nul이 존재하지 않습니다.")
            return

        # body
        root_key = next(iter(self.root_info))
        if not root_key:
            cmds.warning("[hierarchyJoint] root_info에 key가 없습니다")
            return
        root_data = self.root_info[root_key]
        if isinstance(root_data, dict) and len(root_data) > 1 and cmds.objExists(root_data['joint']):
            if cmds.listRelatives(root_data['joint'], p=True) == ['frameSuspension_NUL']:  # 이미 하위구조인 경우
                pass
            else:
                cmds.parent(root_data['joint'], 'frameSuspension_NUL')

        for wheel in self.wheel_info.keys():
            if cmds.listRelatives(self.wheel_info[wheel]['joint'], p=True) == ['frameSuspension_NUL']:  # 이미 하위구조인 경우
                continue
            else:
                cmds.parent(self.wheel_info[wheel]['joint'], 'frameSuspension_NUL')  # wheel_info 딕셔너리의 벨류값들 중 2번째 인덱스에 해당하는 값이 조인트를 나타냄


# ============================================================================
#  AssembleCar  -  파사드 (모든 빌더 오케스트레이션)
# ============================================================================
class AssembleCar(object):  # 다른 빌더 클래스와 동일하게 new-style로 통일
    TAG_DATA_ATTR = 'beanPoleData'  # 각 컨트롤러에 붙는 복원용 JSON 태그(숨김) 어트리뷰트
    WHEEL_TAG_ATTRS = ('side', 'seq', 'skinJoint', 'mainCon', 'mainNul', 'subCon', 'subNul', 'diameter')  # 바퀴 표시 태그
    ROOT_TAG_ATTRS = ('skinJoint', 'rootCon', 'rootNul')  # root 표시 태그
    LEGACY_META_NODE = 'C_beanPole_META'           # 구버전 중앙 메타 노드(저장 시 잔재 정리 대상)
    LEGACY_WHEEL_LINK_ATTR = 'beanPoleController'  # 구버전 바퀴 정보 노드(*_NTW) 식별용 어트리뷰트

    def __init__(self):
        # 빌더 인스턴스 초기화
        self.wheel_builder = MakingWheel([])
        self.root_builder = MakingRoot([])
        self.bank_builder = MakingBank()
        self.suspension_builder = MakingSuspension()
        self.handle_builder = MakingHandle()
        self.default_builder = MakingDefault()
        self.hierarchy_builder = MakingHierarchy()
        self.auto_wheel_builder = AutoWheel()
        self.aux_builder = Auxillary()

        # 정보 저장용
        self.wheel_info = {}
        self.root_info = {}
        self.bank_info = {}

    # ----------------------------------------------------------------------
    #  메타데이터(컨트롤러 태그 방식)
    #  - 중앙 노드 없이 빌드 정보를 각 컨트롤러 커브에 태그(어트리뷰트)로 직접 기록한다.
    #  - 바퀴: 각 바퀴 메인 컨트롤러에 표시용 flat 태그 + 복원용 JSON 태그(숨김).
    #  - root: C_root_CON에 표시용 flat 태그 + 복원용 JSON 태그(숨김).
    #  - 태그가 컨트롤러에 붙으므로 컨트롤러가 삭제되면 정보도 함께 사라진다(별도 정리 불필요).
    # ----------------------------------------------------------------------
    def _cleanupLegacyMeta(self):
        '''구버전 중앙 메타 노드(C_beanPole_META)와 바퀴별 정보 노드(*_NTW) 잔재를 정리한다.
        (컨트롤러 태그 방식으로 전환하면서 더 이상 사용하지 않음. undo 청크 내라 함께 롤백됨)'''
        stale = []
        if cmds.objExists(self.LEGACY_META_NODE):
            stale.append(self.LEGACY_META_NODE)
        for n in (cmds.ls('*_NTW', '*:*_NTW', type='network') or []):
            try:
                if cmds.attributeQuery(self.LEGACY_WHEEL_LINK_ATTR, node=n, exists=True):
                    stale.append(n)
            except Exception:
                pass
        for n in stale:
            try:
                cmds.delete(n)
            except Exception:
                pass

    # ----- 컨트롤러 태그 기록 -----------------------------------------------
    #  표시용 태그: 핵심 정보를 평범한(flat) string 어트리뷰트로 기록(Extra Attributes에서 바로 읽힘).
    #  복원용 태그: 항목 전체(bounding_box/nulls/auto 등 중첩 포함)를 JSON 한 줄로 기록(숨김).
    def _setReadableAttr(self, node, attr, value):
        '''node에 string 어트리뷰트 attr가 없으면 만들고 value(문자열)를 기록한다.'''
        if not node or value is None or not cmds.objExists(node):
            return
        if not cmds.attributeQuery(attr, node=node, exists=True):
            cmds.addAttr(node, ln=attr, dt='string')
        try:
            cmds.setAttr('{0}.{1}'.format(node, attr), str(value), type='string')
        except Exception as e:
            cmds.warning("[_setReadableAttr] {0}.{1} 기록 실패: {2}".format(node, attr, e))

    def _clearTagAttrs(self, node, names):
        '''node에서 지정한 태그 어트리뷰트만 제거한다(다시 기록하기 전 stale 값 방지).
        이름을 지정해서만 지우므로 wheelAll/autoWheel 같은 리그용 사용자 채널은 건드리지 않는다.'''
        for a in names:
            if not cmds.attributeQuery(a, node=node, exists=True):
                continue
            try:
                cmds.deleteAttr('{0}.{1}'.format(node, a))
            except Exception:
                pass

    def _writeTagJson(self, node, role, mesh, info):
        '''컨트롤러에 복원용 JSON 태그(숨김)를 기록한다. (loadMetaData의 복원 소스)'''
        try:
            data = json.dumps({'version': 1, 'role': role, 'mesh': mesh, 'info': info})
        except Exception as e:
            cmds.warning("[_writeTagJson] 직렬화 실패 {0}: {1}".format(node, e))
            return
        if not cmds.attributeQuery(self.TAG_DATA_ATTR, node=node, exists=True):
            cmds.addAttr(node, ln=self.TAG_DATA_ATTR, dt='string', hidden=True)  # 복원용(숨김)
        try:
            cmds.setAttr('{0}.{1}'.format(node, self.TAG_DATA_ATTR), data, type='string')
        except Exception as e:
            cmds.warning("[_writeTagJson] setAttr 실패 {0}: {1}".format(node, e))

    def _writeWheelTags(self):
        '''각 바퀴 메인 컨트롤러에 해당 바퀴의 빌드 정보를 태그로 기록한다.
        (컨트롤러를 선택하면 Attribute Editor의 Extra Attributes에서 바로 읽을 수 있다)'''
        for mesh, info in self.wheel_info.items():
            if not isinstance(info, dict):
                continue
            main = info.get('main_controller') or {}
            sub = info.get('sub_controller') or {}
            con = main.get('con')
            if not con or not cmds.objExists(con):
                continue
            self._clearTagAttrs(con, self.WHEEL_TAG_ATTRS)  # 다시 기록하기 전 stale 값 정리
            self._setReadableAttr(con, 'side', info.get('side'))
            self._setReadableAttr(con, 'seq', info.get('seq'))
            self._setReadableAttr(con, 'skinJoint', info.get('joint'))
            self._setReadableAttr(con, 'mainCon', main.get('con'))
            self._setReadableAttr(con, 'mainNul', main.get('nul'))
            self._setReadableAttr(con, 'subCon', sub.get('con'))
            self._setReadableAttr(con, 'subNul', sub.get('nul'))
            self._setReadableAttr(con, 'diameter', info.get('diameter'))
            self._writeTagJson(con, 'wheel', mesh, info)  # 전체 정보(중첩 포함)는 복원용 JSON으로

    def _writeRootTags(self):
        '''root 컨트롤러(C_root_CON)에 root 빌드 정보를 태그로 기록한다.'''
        for mesh, info in self.root_info.items():
            if not isinstance(info, dict):
                continue
            rc = info.get('root_controller') or {}
            con = rc.get('con')
            if not con or not cmds.objExists(con):
                continue
            self._clearTagAttrs(con, self.ROOT_TAG_ATTRS)
            self._setReadableAttr(con, 'skinJoint', info.get('joint'))
            self._setReadableAttr(con, 'rootCon', rc.get('con'))
            self._setReadableAttr(con, 'rootNul', rc.get('nul'))
            self._writeTagJson(con, 'root', mesh, info)

    def saveMetaData(self):
        '''현재 wheel_info / root_info를 각 컨트롤러의 태그(어트리뷰트)로 기록한다.
        바퀴는 각 바퀴 메인 컨트롤러에, root는 C_root_CON에 표시용 flat 태그와 복원용 JSON 태그(숨김)를 기록.
        태그는 컨트롤러에 붙어 있어 컨트롤러가 삭제되면 함께 사라진다(stale 정리 자동).'''
        self._cleanupLegacyMeta()  # 구버전 중앙 노드(C_beanPole_META)/바퀴 노드(*_NTW) 잔재 정리
        self._writeWheelTags()
        self._writeRootTags()

    def _pruneMissing(self, info_dict, group_key, node_key):
        '''info_dict에서 컨트롤러 노드가 더 이상 씬에 존재하지 않는 항목을 제거한 새 딕셔너리를 반환.
        해당 키(group_key.node_key)가 없으면 판별 불가로 보고 항목을 보존한다.'''
        pruned = {}
        for mesh, info in (info_dict or {}).items():
            if not isinstance(info, dict):
                continue
            node = (info.get(group_key) or {}).get(node_key)
            if node and not cmds.objExists(node):
                continue  # 컨트롤러가 사라진 항목은 복원하지 않음
            pruned[mesh] = info
        return pruned

    def loadMetaData(self):
        '''
        컨트롤러들에 기록된 JSON 태그(beanPoleData)를 읽어 wheel_info / root_info를 복원한다.
        복원된 딕셔너리는 AssembleCar와 각 빌더가 같은 객체를 공유하도록 주입한다.
        '''
        wheel_info = {}
        root_info = {}
        # 태그가 붙은 노드들을 수집한다 (네임스페이스 포함 검색)
        tagged = cmds.ls('*.{0}'.format(self.TAG_DATA_ATTR), '*:*.{0}'.format(self.TAG_DATA_ATTR), o=True) or []
        for node in set(tagged):
            raw = cmds.getAttr('{0}.{1}'.format(node, self.TAG_DATA_ATTR))
            if not raw:
                continue
            try:
                payload = json.loads(raw)
            except Exception as e:
                cmds.warning("[loadMetaData] 파싱 실패 {0}: {1}".format(node, e))
                continue
            role = payload.get('role')
            mesh = payload.get('mesh')
            info = payload.get('info')
            if role == 'wheel' and mesh and isinstance(info, dict):
                wheel_info[mesh] = info
            elif role == 'root' and mesh and isinstance(info, dict):
                root_info[mesh] = info
            elif 'wheel' in payload or 'root' in payload:
                # 구버전 중앙 메타 노드(C_beanPole_META)의 통합 JSON 호환 복원(컨트롤러 태그가 우선).
                # 다음 저장 시 _cleanupLegacyMeta가 노드를 정리하고 태그 방식으로 다시 기록된다.
                for m, i in (payload.get('wheel') or {}).items():
                    wheel_info.setdefault(m, i)
                for m, i in (payload.get('root') or {}).items():
                    root_info.setdefault(m, i)

        # 씬과 동기화: 외부에서 컨트롤러가 삭제된(=이제 존재하지 않는) 항목은 복원 대상에서 제외.
        # (기존 분산 방식은 attr이 컨트롤러와 함께 사라져 자동 정리됐으므로 동일한 견고성을 맞춘다)
        wheel_info = self._pruneMissing(wheel_info, 'main_controller', 'nul')
        root_info = self._pruneMissing(root_info, 'root_controller', 'con')

        # 복원된 딕셔너리를 공유 주입 (이후 add*/삭제/재빌드가 기존 정보를 인식)
        self.wheel_info = wheel_info
        self.root_info = root_info
        self.wheel_builder.wheel_info = wheel_info
        self.root_builder.root_info = root_info
        return wheel_info, root_info

    def syncWithScene(self):
        '''
        메모리의 wheel_info / root_info를 현재 씬 상태와 맞춘다.
        창을 띄운 채 새 씬을 열거나 Undo를 해도 이전 씬의 정보가 남아 있으므로, 빌드 시작 전에 호출한다.
        - root: C_root_CON이 씬에 없으면 root 빌드 정보를 모두 비운다(새 씬/undo 후 stale 키가 첫 번째 root로 잡히는 문제 방지)
        - wheel: 메인 컨트롤러(nul)가 씬에 없는 바퀴 항목을 제거한다
        빌더와 같은 딕셔너리 객체를 공유하므로 새로 만들지 않고 제자리에서(in-place) 정리한다.
        '''
        root_exists = cmds.objExists('C_root_CON')
        # car와 빌더가 서로 다른 객체를 가리킬 수 있으므로 둘 다 정리한다
        for root_info in (self.root_info, self.root_builder.root_info):
            if not root_exists:
                root_info.clear()
                continue
            for mesh in list(root_info.keys()):
                con = ((root_info.get(mesh) or {}).get('root_controller') or {}).get('con')
                if not con or not cmds.objExists(con):
                    del root_info[mesh]

        for wheel_info in (self.wheel_info, self.wheel_builder.wheel_info):
            for mesh in list(wheel_info.keys()):
                nul = ((wheel_info.get(mesh) or {}).get('main_controller') or {}).get('nul')
                if not nul or not cmds.objExists(nul):
                    del wheel_info[mesh]

    def addWheel(self, selectedWheel=None):
        '''
        기능:
            wheel 컨트롤러 만들어주는 기능
        파라미터:
            selectedWheel: 바퀴 메쉬 리스트
        '''
        selectedWheel = selectedWheel or []
        #새로 선택된 바퀴만 등록
        for w in selectedWheel:
            if w not in self.wheel_builder.wheel_info:
                self.wheel_builder.wheel_info[w] = {}  # 딕셔너리를 넣어줘야한다 wheel_info는 딕셔너리형태이기 때문

        assembleWheel = self.wheel_builder
        assembleWheel.decomposeWheel()
        assembleWheel.checkLeftRightCenter()
        assembleWheel.assignWheelSeq()  # side별 바퀴 번호(seq) 확정 — 모든 이름 조립에 앞서 수행
        assembleWheel.createJoint()
        assembleWheel.createMainWheelController()
        assembleWheel.createSubWheelController()
        assembleWheel.createWheelNulls()
        assembleWheel.hierarchyWheelController()
        self.wheel_info = assembleWheel.parentConstraintWheel()
        assembleWheel.jointHierarchy()  # 바퀴의 추가 빌드를 원할 때

        self.saveMetaData()  # 빌드 정보를 컨트롤러 태그로 기록

    def addRoot(self, selectedBody=None):
        '''
        기능:
            root 컨트롤러 만들어주는 기능
        파라미터:
            selectedBody: 몸체 메쉬 리스트
        '''
        selectedBody = selectedBody or []
        for b in selectedBody:
            if b not in self.root_builder.root_info:
                self.root_builder.root_info[b] = {}  # 딕셔너리를 넣어줘야한다 root_info는 딕셔너리형태이기 때문

        assembleRoot = self.root_builder
        assembleRoot.checkFunction()  # init 함수에 있던걸 따로 뺌/ 인스턴싱만 해도 wheel_info가 있는지 확인하고 없으면 return 해버려서 init에서 빼버림
        assembleRoot.decomposeRoot()
        assembleRoot.createJoint()
        self.root_info = assembleRoot.createRootController()
        assembleRoot.createBodyController()

        self.saveMetaData()  # 빌드 정보를 컨트롤러 태그로 기록

    def addBank(self):
        '''
        기능:
            bank 컨트롤러 만들어주는 기능
            << 단, 바퀴 개수가 4개 이상이고 짝수여야 한다 >>
        '''
        # 누적된 wheel_info 전달
        assembleBank = self.bank_builder
        assembleBank.wheel_info = self.wheel_info
        assembleBank.root_info = self.root_info
        assembleBank.getBankCoordinates()

        wheel_count = len(self.wheel_info)
        # bank은 좌/우로 분류된 바퀴가 양쪽에 모두 있어야 의미가 있다.
        # (예: 바퀴 4개가 전부 가운데(center)로 인식되는 경우 bank를 만들지 않고 건너뜀)
        sides = [info.get('side') for info in self.wheel_info.values()]
        has_left_right = ('left' in sides) and ('right' in sides)
        if wheel_count < 4 or wheel_count % 2 != 0 or not has_left_right:
            self.bank_info = {}
        else:
            self.bank_info = assembleBank.createWheelBankController()
            self.bank_info = assembleBank.createBodyBankController()

        self.saveMetaData()  # bank_xform 등이 추가된 wheel_info를 컨트롤러 태그에 갱신

    def addSuspension(self):
        '''
        기능:
            suspension 컨트롤러 생성 및 연결
        '''
        assembleSuspension = self.suspension_builder
        assembleSuspension.checkFunction(self.wheel_info, self.root_info)  # init 함수에 있던걸 따로 뺌/ 인스턴싱만 해도 wheel_info가 있는지 확인하고 없으면 return 해버려서 init에서 빼버림
        assembleSuspension.wheel_info = self.wheel_info
        assembleSuspension.root_info = self.root_info

        suspension_CON, suspension_NUL = assembleSuspension.createSuspensionController()
        if not suspension_CON:
            return
        frame_NUL = assembleSuspension.createFrameNul()
        assembleSuspension.connectSuspension(suspension_CON, frame_NUL)

    def addHandle(self):
        '''
        기능:
            handle 컨트롤러 만들어주는 기능
            << 단, 바퀴 개수가 4개 이상이고 짝수여야 한다 >>
        '''
        assembleHandle = self.handle_builder
        assembleHandle.wheel_info = self.wheel_info
        assembleHandle.root_info = self.root_info
        assembleHandle.bank_info = self.bank_info

        wheel_count = len(self.wheel_info)
        if wheel_count < 4 or wheel_count % 2 != 0:
            if wheel_count >= 2:
                handle_CON, handle_NUL = assembleHandle.createHandle()
                check = assembleHandle.handleConnect(handle_CON)
                if not check:
                    cmds.delete(handle_NUL)
                    return
            else:
                return
        else:  # 정상적인 상황
            handle_CON, handle_NUL = assembleHandle.createHandle()
            if not handle_CON:
                return
            assembleHandle.handleConnect(handle_CON)

    def addDefault(self):
        '''
        기능:
            dx rig 기본 파이프 라인 hierarchy 구조 생성
        '''
        if not cmds.objExists("place_CON"):
            self.default_builder.createGroupNode()
        else:
            return

    def addAutoWheel(self, new_wheels=None):
        '''
        기능:
            autoWheel에 필요한 노드 생성 및 연결
            << tireAuto_GRP >> 생성
        파라미터:
            new_wheels: 이번에 새로 추가된 바퀴 메쉬 리스트. 지정되면 그 바퀴들만 처리(증분 빌드).
                        None이면 전체 처리(최초 전체 빌드 autoBuild 경로).
        '''
        aw = self.auto_wheel_builder
        aw.wheel_info = self.wheel_info
        aw.root_info = self.root_info
        # None → 전체 / [] 포함 리스트 → 그 집합만 (빈 리스트면 처리할 신규 바퀴 없음)
        aw.only_wheels = None if new_wheels is None else set(new_wheels)

        aw.measureDiameter()
        aw.wheelEtc()
        aw.setupConstriant()
        aw.createAutoWheel()
        self.wheel_info = aw.connectWheelAll()

        self.saveMetaData()  # diameter/auto 등이 추가된 wheel_info를 컨트롤러 태그에 갱신

    def addHierarchyAll(self):
        '''
        기능:
            생성된 노드들을 hierarchy로 정리해준다
            << 바퀴 개수가 4개 이하이거나 홀수 개수이면 정리 방식이 달라짐 >>
        '''
        hb = self.hierarchy_builder
        hb.wheel_info = self.wheel_info
        hb.root_info = self.root_info
        hb.bank_info = self.bank_info

        hb.wheelHierarchy()
        hb.suspensionHierarchy()
        hb.handleHierarchy()
        hb.bankHierarchy()
        hb.bodyNulFHierarchy()
        hb.rootHierarchy()
        hb.hierarchyJoint()

    def addAuxillary(self):
        '''
        기능:
            Auxiliary 기능 통합 실행
        '''
        aux = self.aux_builder
        aux.hierarchyTireAutoGRP()
        high_model_GRP, low_model_GRP = aux.geometry_hierarchy()
        aux.dx_change(high_model_GRP)
        aux.variant_connect(high_model_GRP, low_model_GRP)
        aux.hierarchyVariant()
        aux.connectTransformGRP()
        aux.initScaleConnect()
        aux.lockAndhideScaleVisibility()


# ============================================================================
#  BeanPole  -  PySide2 GUI (UI 위젯은 buildBeanPoleUI.py 가 구성)
# ============================================================================
class BeanPole(QtWidgets.QMainWindow):
    dlg_instance = None

    def __init__(self, parent=None):
        # 기본 인자는 함수 정의 시점에 한 번만 평가되므로, getMayaWin()을 기본값으로 두면
        # Maya 메인 윈도우가 준비되기 전 import 시 잘못된 부모가 고정될 수 있다.
        # 따라서 None으로 두고 인스턴스 생성 시점에 부모를 조회한다.
        if parent is None:
            parent = getMayaWin()
        super(BeanPole, self).__init__(parent)
        # 위젯 구성은 buildBeanPoleUI.py(필수 동반 파일)가 담당. 위젯들이 self의
        # 어트리뷰트로 직접 추가되므로 기존 self.ui.* 참조와 호환된다.
        self.ui = self
        self.setWindowFlags(QtCore.Qt.Window)
        if _UI is None:
            cmds.error("[BeanPole] buildBeanPoleUI.py 를 찾지 못해 UI를 생성할 수 없습니다.")
        _UI.buildUI(self)
        self._applyVersionLabel()

        self.car = AssembleCar()
        self.car.loadMetaData()  # 컨트롤러 태그에서 기존 root/wheel 빌드 정보 복원
        self.createConnections()
        self.renewal()

    def _applyVersionLabel(self):
        '''UI 하단에 코어 버전을 표시하고, 동반 모듈(UI/USD) 버전이 다르면 불일치를 함께 표시한다.
        (파일 교체나 reload 가 제대로 됐는지 확인하기 위함 — Script Editor 에도 출력)'''
        versions = [('UI', getattr(_UI, 'VERSION', '?'))]
        if _USD is not None:
            versions.append(('USD', getattr(_USD, 'VERSION', '?')))
        mismatch = ['{0} {1}'.format(name, ver) for name, ver in versions if ver != VERSION]
        text = 'BeanPole ver {0}'.format(VERSION)
        if mismatch:
            text += '  (버전 불일치: {0})'.format(', '.join(mismatch))
        self.version_label.setText(text)
        print("[BeanPole] 버전: 코어 {0} / {1}".format(
            VERSION, ' / '.join('{0} {1}'.format(n, v) for n, v in versions)))

    def changeEvent(self, event):
        '''창이 다시 활성화될 때 씬 기준으로 USD 상태(불러오기 버튼 잠금, 전환 목록)를 갱신한다.
        (Undo 나 새 씬으로 모델이 사라졌는데 불러오기 버튼이 잠긴 채 남는 일을 막음)'''
        super(BeanPole, self).changeEvent(event)
        if event.type() == QtCore.QEvent.ActivationChange and self.isActiveWindow() \
                and hasattr(self, 'car'):
            self.refreshUsdState()

    def _stylesheet(self):
        '''Qt StyleSheet(QSS) - 툴 전체 시각 스타일.
        buildBeanPoleStyle.qss 가 정식 소스이며, 파일이 없으면 스타일 없이(마야 기본 룩) 표시된다.'''
        return _readStyleFile() or ''

    @classmethod
    def show_dialog(cls):
        if not cls.dlg_instance:
            cls.dlg_instance = BeanPole()
        if cls.dlg_instance.ui.isHidden():
            cls.dlg_instance.ui.show()
        else:
            cls.dlg_instance.ui.raise_()
            cls.dlg_instance.ui.activateWindow()

    def createConnections(self):
        self.ui.selectRoot_pushButton.clicked.connect(self.selectRoot)
        self.ui.clearRoot_pushButton.clicked.connect(self.clearRoot)
        self.ui.buildRoot_pushButton.clicked.connect(self.buildRoot)
        self.ui.selectWheel_pushButton.clicked.connect(self.selectWheel)
        self.ui.clearWheel_pushButton.clicked.connect(self.clearWheel)
        self.ui.buildWheel_pushButton.clicked.connect(self.buildWheel)  # buildWheel 내부에서 wheelList()를 명시적으로 호출함
        self.ui.createBP_pushButton.clicked.connect(self.autoBuild)

        # USD 그룹박스
        self.ui.usdBrowse_pushButton.clicked.connect(self.browseUsd)
        self.ui.usdPath_lineEdit.editingFinished.connect(self.refreshUsdVersions)
        self.ui.usdLoad_pushButton.clicked.connect(self.loadUsd)
        self.ui.usdConstraint_pushButton.clicked.connect(self.constrainUsd)
        self.ui.usdSwitch_pushButton.clicked.connect(self.switchUsdMode)
        self.ui.usdTarget_comboBox.currentIndexChanged.connect(self._updateSwitchButton)

        # Add right-click menu to arrangeWheel_listWidget for deletion
        self.ui.arrangeWheel_listWidget.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.ui.arrangeWheel_listWidget.customContextMenuRequested.connect(self.showWheelContextMenu)

        # Add Delete key support
        self.ui.arrangeWheel_listWidget.keyPressEvent = self.wheelListKeyPressEvent

        # 리스트에서 항목을 클릭/선택하면 곧바로 해당 노드를 뷰포트에서 선택 (별도 Select 버튼 제거)
        self.ui.arrangeWheel_listWidget.itemSelectionChanged.connect(self.selectBuiltWheel)

        # Wheels 목록 아래 새로고침 / 삭제 버튼 (위젯은 buildBeanPoleUI.py 가 만듦)
        self.ui.refreshWheel_pushButton.clicked.connect(self.wheelList)  # wheel_GRP 기준으로 리스트를 다시 채움
        self.ui.deleteWheel_pushButton.clicked.connect(self.deleteSelectedWheelBuildFromBtn)

    def selectBuiltWheel(self):
        # 리스트 선택 변경 시 호출되므로, 선택이 비어 있으면(예: 삭제 후) 조용히 반환
        selected_items = self.ui.arrangeWheel_listWidget.selectedItems()
        if not selected_items:
            return

        nodes_to_select = []
        for item in selected_items:
            wheel_name = item.text()
            if cmds.objExists(wheel_name):
                nodes_to_select.append(wheel_name)

        if nodes_to_select:
            cmds.select(nodes_to_select, r=True)
            print("[Select] {} 노드가 뷰포트에서 선택되었습니다.".format(nodes_to_select))

    def deleteSelectedWheelBuildFromBtn(self):
        selected_items = self.ui.arrangeWheel_listWidget.selectedItems()
        if not selected_items:
            QMessageBox.warning(self, "Warning", "삭제할 바퀴를 리스트에서 선택해 주세요.")
            return
        for item in selected_items:
            self.deleteSelectedWheelBuild(item)

    def wheelListKeyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key_Delete:
            selected_items = self.ui.arrangeWheel_listWidget.selectedItems()
            for item in selected_items:
                self.deleteSelectedWheelBuild(item)
        else:
            # 기본 이벤트 처리 유지
            QtWidgets.QListWidget.keyPressEvent(self.ui.arrangeWheel_listWidget, event)

    def showWheelContextMenu(self, pos):
        item = self.ui.arrangeWheel_listWidget.itemAt(pos)
        if item is not None:
            menu = QtWidgets.QMenu(self.ui)
            delete_action = QAction("빌드 삭제 (Delete)", self.ui)
            delete_action.triggered.connect(lambda: self.deleteSelectedWheelBuild(item))
            menu.addAction(delete_action)
            # mapToGlobal을 viewport()를 기준으로 호출해야 정확한 위치에 뜹니다.
            menu.exec_(self.ui.arrangeWheel_listWidget.viewport().mapToGlobal(pos))

    @undo
    def deleteSelectedWheelBuild(self, item):
        wheel_name = item.text()

        # 내부 assemble car 인스턴스의 wheel_info 에서 먼저 조회하여 연관된 노드들 확인
        keys_to_delete = []
        joints_to_delete = []
        autonodes_to_delete = []  # autoWheel 보조 노드(tireAuto_GRP 아래) + md 노드 — main_nul 서브트리에 없어 따로 삭제

        for orig_mesh, info in self.car.wheel_info.items():
            main_nul = info.get('main_controller', {}).get('nul')
            if main_nul == wheel_name:
                keys_to_delete.append(orig_mesh)
                # 관련된 조인트가 씬에 남아있다면 삭제 리스트에 추가
                jnt = info.get('joint')
                if jnt and cmds.objExists(jnt):
                    joints_to_delete.append(jnt)
                # autoWheel 보조 노드(autoNul/autoCon/orientNul/pointNul/locName)는 tireAuto_GRP 아래에
                # 따로 살아 있어 main_nul 삭제로는 지워지지 않음 → 남기면 재빌드 시 고아 노드 재사용 발생
                auto = info.get('auto', {})
                for key in ('autoNul', 'autoCon', 'orientNul', 'pointNul', 'locName'):
                    node = auto.get(key)
                    if node and cmds.objExists(node):
                        autonodes_to_delete.append(node)
                # autoWheel multiplyDivide 노드(DG 노드라 어떤 그룹에도 속하지 않음)
                # 현재 규칙: side+seq 기반(nameConvention). 구버전: 메쉬 이름 기반 — 둘 다 정리.
                side, seq = info.get('side'), info.get('seq')
                for role in ('AutoCircumference', 'AutoRotation', 'AutoDegree', 'AutoToggle'):
                    md = wheel_node_name('MPD', side, seq, function=role)
                    if cmds.objExists(md):
                        autonodes_to_delete.append(md)
                for suffix in ('circumference_md', 'rotations_md', 'deg360_md', 'toggle_md'):
                    md = '{0}_{1}'.format(orig_mesh, suffix)  # legacy(메쉬 이름 기반) 잔재 정리
                    if cmds.objExists(md):
                        autonodes_to_delete.append(md)

        # 마야 씬에서 해당 휠 그룹 삭제
        if cmds.objExists(wheel_name):
            cmds.delete(wheel_name)

        # 조인트도 함께 삭제
        for jnt in joints_to_delete:
            cmds.delete(jnt)

        # autoWheel 보조 노드 / md 노드 삭제 (서브트리 동반 삭제로 이미 사라졌을 수 있어 재확인)
        for node in autonodes_to_delete:
            if cmds.objExists(node):
                cmds.delete(node)

        # UI 리스트에서 제거
        row = self.ui.arrangeWheel_listWidget.row(item)
        self.ui.arrangeWheel_listWidget.takeItem(row)

        # 내부 딕셔너리 데이터 삭제
        for k in keys_to_delete:
            del self.car.wheel_info[k]

        # 남은 컨트롤러들의 태그를 갱신한다(삭제된 컨트롤러의 태그는 노드와 함께 이미 사라짐)
        self.car.saveMetaData()

        print("[Delete] {} 바퀴 빌드 및 관련 조인트가 성공적으로 삭제되었습니다.".format(wheel_name))

    def closeWindow(self):
        self.ui.close()

    def renewal(self):
        '''창을 열 때 씬 기준으로 Wheel List 와 USD 상태(경로/현재 모드)를 갱신한다.'''
        # wheelList()와 동일한 동작(씬 기준 목록 갱신 + stale 정리)이므로 위임한다
        self.wheelList()
        self.refreshUsdState()

    # ------------------------------------------------------------------
    #  USD (buildBeanPoleUsd.py)
    # ------------------------------------------------------------------
    def _usdReady(self):
        '''USD 모듈(buildBeanPoleUsd.py)과 pxr 모듈을 쓸 수 있는지 확인하고, 아니면 안내한다.'''
        if _USD is None:
            QMessageBox.warning(self, 'Warning', '{0} 을 찾지 못해 USD 기능을 사용할 수 없습니다.'.format(USD_FILE))
            return False
        if not _USD.isAvailable():
            QMessageBox.warning(self, 'Warning', 'USD(pxr) 모듈을 찾을 수 없습니다. Maya USD 플러그인을 확인해 주세요.')
            return False
        return True

    def _usdTargetMode(self):
        '''1단계 메쉬/USD 토글에서 선택된 불러오기 모드('usd' / 'mesh')를 돌려준다.'''
        return _USD.MODE_MESH if self.ui.usdModeMesh_pushButton.isChecked() else _USD.MODE_USD

    @staticmethod
    def _usdConstraintName(target, descriptor):
        '''USD 그룹/부품용 constraint 노드 이름. descriptor 는 PAC(parent) / SCC(scale).
        low 노드는 low 토큰을 Position 슬롯으로 옮겨 V2 규칙(숫자는 Index/Seq 슬롯에만)을 지킨다.
        예: carC_body_GRP -> C_Usd_carCBody_PAC, carC_window_001_low_PLY -> C_Usd_carCWindow_low_001_SCC'''
        tokens = target.split('|')[-1].split('_')
        position = ''
        if 'low' in tokens:
            tokens.remove('low')
            position = 'low'
        return derive_name('_'.join(tokens), descriptor, side='C', function='Usd', position=position)

    def refreshUsdState(self):
        '''씬의 모델링 태그를 읽어 USD 경로 입력칸(비어 있을 때), 불러오기 버전 목록,
        3단계 전환 목표 목록과 전환 버튼 문구를 갱신한다.'''
        self._usdState = (None, '')
        if _USD is None:
            self._refreshSwitchTargets('')
            return
        groups = _USD.findModelGroups()  # 모델 그룹 어트리뷰트로 찾음 (geometry_GRP 아래에 있어도 됨)
        mode = _USD.currentMode(groups)
        version = _USD.currentVersion(groups)
        self._usdState = (mode, version)
        # 이미 불러온 모델이 있으면 불러오기는 쓸 일이 없으므로 막는다 (바꾸기는 3번 전환으로)
        self.ui.usdLoad_pushButton.setEnabled(not mode)
        self.ui.usdLoad_pushButton.setToolTip(
            '불러온 상태입니다. 모드/버전은 3번 전환으로 바꿉니다.' if mode else '')
        path = _USD.currentFile(groups)
        if path and not self.ui.usdPath_lineEdit.text().strip():
            self.ui.usdPath_lineEdit.setText(path)
        self.refreshUsdVersions(version)
        self._refreshSwitchTargets(path)

    def _stateText(self, mode, version):
        '''모드와 버전을 "USD v003" 처럼 짧은 문구로 만든다.'''
        return '{0} {1}'.format(_USD.MODE_LABEL.get(mode, '-'), version or '').strip()

    def _refreshSwitchTargets(self, path):
        '''3단계 목표 콤보에 "모드 버전" 목록(최신 버전부터, 각 버전마다 반대 모드 먼저)을 채운다.
        기본 선택은 "반대 모드 + 지금 버전" (= 모드 전환). 불러온 모델링이 없으면 비운다.'''
        combo = self.ui.usdTarget_comboBox
        previous = combo.itemData(combo.currentIndex())  # 창 재활성화로 다시 채울 때 고른 목표 유지
        combo.blockSignals(True)
        combo.clear()
        mode, version = self._usdState
        if _USD is not None and mode:
            other = _USD.MODE_MESH if mode == _USD.MODE_USD else _USD.MODE_USD
            versions = _USD.listVersions(path) or ([version] if version else [])
            default = 0
            for name in versions:
                for target in (other, mode):
                    if target == other and name == version:
                        default = combo.count()
                    combo.addItem(self._stateText(target, name), '{0}|{1}'.format(target, name))
            # 이전 선택이 지금 상태와 같으면(방금 전환한 경우) 기본값(반대 모드)으로 되돌림
            keep = previous and str(previous) != '{0}|{1}'.format(mode, version)
            index = combo.findData(previous) if keep else -1
            combo.setCurrentIndex(index if index >= 0 else default)
        combo.blockSignals(False)
        self._updateSwitchButton()

    def _switchTarget(self):
        '''3단계 목표 콤보에서 고른 (모드, 버전) 을 돌려준다. 고를 것이 없으면 (None, None).'''
        data = self.ui.usdTarget_comboBox.itemData(self.ui.usdTarget_comboBox.currentIndex())
        if not data:
            return None, None
        mode, _, version = str(data).partition('|')
        return mode, version or None

    def _updateSwitchButton(self, *args):
        '''전환 버튼 글자를 "현재 → 목표" 로 바꾼다. (예: USD v003 → 메쉬 v004)'''
        mode, version = getattr(self, '_usdState', (None, ''))
        target_mode, target_version = self._switchTarget()
        btn = self.ui.usdSwitch_pushButton
        if _USD is None or not mode or not target_mode:
            btn.setText('전환')
            btn.setToolTip('모델을 불러온 뒤 사용할 수 있습니다.')
            return
        current = self._stateText(mode, version)
        if target_mode == mode and (target_version or '') == (version or ''):
            btn.setText('{0} (현재)'.format(current))
        else:
            # 화살표는 str 리터럴로 둔다 (Py2 에서 한글 str 과 unicode 를 섞으면 디코딩 오류)
            btn.setText('{0} → {1}'.format(current, self._stateText(target_mode, target_version)))
        btn.setToolTip('모델링만 바꾸고 컨트롤러/조인트와 constraint 연결은 유지합니다.')

    def refreshUsdVersions(self, select=None):
        '''경로 입력칸의 USD 경로 아래 버전 폴더(v001 …)를 최신순으로 버전 콤보박스에 채운다.
        select 버전이 목록에 있으면 그것을, 없으면 경로가 가리키는 버전, 그것도 없으면 맨 위(최신)를 고른다.'''
        combo = self.ui.usdVersion_comboBox
        previous = combo.currentText()
        combo.clear()
        if _USD is None:
            return
        path = self.ui.usdPath_lineEdit.text().strip()
        versions = _USD.listVersions(path)
        combo.addItems(versions)
        for name in (select, _USD.pathVersion(path), previous):
            if name and name in versions:
                combo.setCurrentIndex(versions.index(name))
                break

    def _usdSelectedVersion(self):
        '''버전 콤보박스에서 선택된 버전 이름을 돌려준다. 비어 있으면 None(최신 버전 사용).'''
        return self.ui.usdVersion_comboBox.currentText() or None

    def browseUsd(self):
        '''파일 선택 창으로 USD 파일 경로를 고르고 버전 목록을 갱신한다.'''
        start = self.ui.usdPath_lineEdit.text().strip()
        path = QtWidgets.QFileDialog.getOpenFileName(
            self, 'USD 파일 선택', start, 'USD (*.usd *.usda *.usdc);;All Files (*)')[0]
        if path:
            self.ui.usdPath_lineEdit.setText(path)
            self.refreshUsdVersions()

    @undo
    def loadUsd(self):
        '''입력한 상위 USD 경로의 선택한 버전(기본: 최신)을 선택한 모드(메쉬/USD)로 불러온다.'''
        if not self._usdReady():
            return
        path = self.ui.usdPath_lineEdit.text().strip()
        if not path:
            QMessageBox.warning(self, 'Warning', 'USD 파일 경로를 입력해 주세요.')
            return
        if not self.ui.usdVersion_comboBox.count():
            self.refreshUsdVersions()  # 목록이 비어 있으면(경로만 붙여 넣은 경우 등) 먼저 채움
        version = self._usdSelectedVersion()
        try:
            _USD.loadModel(path, self._usdTargetMode(), version)
        except _USD.UsdToolError as e:
            QMessageBox.warning(self, 'Warning', str(e))
            return
        finally:
            self.refreshUsdState()
        printNotice('USD 불러오기 완료: {0} ({1})'.format(path, _USD.currentVersion() or version))

    @undo
    def constrainUsd(self):
        '''선택한 조인트 1개와 그룹/부품들을 maintainOffset parentConstraint 로 연결한다.'''
        if not self._usdReady():
            return
        try:
            message = _USD.constrainSelection(self._usdConstraintName)
        except _USD.UsdToolError as e:
            QMessageBox.warning(self, 'Warning', str(e))
            return
        printNotice(message.replace('\n', ' / '))

    @undo
    def switchUsdMode(self):
        '''컨트롤러/조인트는 유지하고 모델링을 3단계에서 고른 모드·버전으로 바꾼다. (실행 전 확인)
        같은 모드에서 버전만 바꾸는 것도 같은 버튼으로 한다.'''
        if not self._usdReady():
            return
        mode, version = getattr(self, '_usdState', (None, ''))
        target, target_version = self._switchTarget()
        if not mode or not target:
            QMessageBox.warning(self, 'Warning', "먼저 1번 '불러오기'로 모델을 불러와 주세요.")
            return
        if target == mode and (target_version or '') == (version or ''):
            QMessageBox.information(self, '전환', '지금 상태와 같습니다. 바꿀 모드나 버전을 골라 주세요.')
            return
        answer = QMessageBox.question(
            self, '전환',
            '{0} → {1}\n\n현재 모델링과 그 연결(skinCluster / constraint)을 지우고 다시 불러옵니다.\n'
            '컨트롤러와 조인트는 유지됩니다. 진행할까요? (Ctrl+Z 로 되돌리기)'.format(
                self._stateText(mode, version), self._stateText(target, target_version)),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            message = _USD.switchMode(target, self.ui.usdPath_lineEdit.text().strip(),
                                      self._usdConstraintName, target_version)
        except _USD.UsdToolError as e:
            QMessageBox.warning(self, 'Warning', str(e))
            return
        finally:
            self.refreshUsdState()
        message += self._restoreModelHierarchy()
        QMessageBox.information(self, '전환', message)

    def _restoreModelHierarchy(self):
        '''모드 전환 후 새 모델 그룹을 Auto Build 때와 같은 방식으로 다시 정리한다.
        geometry_GRP 가 있으면 그 아래로 넣고, variant 가 있으면 LOD(lodVisibility) 연결을 새로 만든다.
        (모델 그룹을 지울 때 연결돼 있던 setRange 노드도 함께 지워질 수 있으므로 기존 빌드 함수로 재생성)
        결과 창에 덧붙일 문구를 돌려준다.'''
        if not cmds.objExists('geometry_GRP'):
            return ''  # 아직 Auto Build 전이면 정리할 것이 없음
        aux = Auxillary()
        high, low = aux.geometry_hierarchy()
        if cmds.objExists('variant_NUL') and high and low:
            aux.variant_connect(high, low)
            return '\ngeometry_GRP 배치와 variant 연결을 다시 적용했습니다.'
        return '\ngeometry_GRP 배치를 다시 적용했습니다.'

    def selectRoot(self):
        '''
        root 메쉬 선택
        '''
        root = cmds.ls(sl=True)
        self.ui.selectRoot_listWidget.addItems(root)

    def clearRoot(self):
        self.ui.selectRoot_listWidget.clear()

    @undo
    def buildRoot(self):
        '''
        root build
        '''
        # root는 한 번만 빌드 가능: 이미 root 컨트롤러가 있으면 재빌드를 막는다.
        # (바퀴와 달리 root는 차체 1개 기준이므로 중복 빌드 시 컨트롤러/조인트가 꼬일 수 있다)
        if cmds.objExists('C_root_CON'):
            QMessageBox.warning(self, 'Warning', 'root는 이미 빌드되어 있어 다시 빌드할 수 없습니다.')
            self.ui.selectRoot_listWidget.clear()
            return

        self.car.syncWithScene()  # 새 씬/undo 후 남은 이전 빌드 정보 정리 (stale 키가 root로 잡히는 문제 방지)

        lw = self.ui.selectRoot_listWidget
        root = [lw.item(i).text() for i in range(lw.count())]  # list widget에서 가져오기
        if not root:
            QMessageBox.warning(self, 'Warning', '루트(Root) 메쉬를 등록해 주세요.')
            self.ui.selectRoot_listWidget.clear()
            return

        if len(root) > 1 and any(isUsdNode(r) for r in root):
            # USD 부품은 복제/polyUnite 로 합칠 수 없으므로 대표 부품 1개만 받는다
            QMessageBox.warning(self, 'Warning', 'USD 부품은 대표 부품 1개만 Root로 등록해 주세요.')
            return

        created_root_ply = False  # 우리가 만든 임시 합본 메쉬인지 표시 (단일 메쉬일 땐 사용자 원본이라 삭제 금지)
        if len(root) > 1:  # 여러 개의 메쉬는 복제본을 합쳐 하나의 root 메쉬(root_PLY)로 만든다 → 합친 전체 바운딩박스 중심에 root 생성
            root_dup = cmds.duplicate(root)  # 원본 보존을 위해 복제본을 합침
            root_PLY = cmds.polyUnite(root_dup, ch=1, mergeUVSets=1, cp=True, name='root_PLY')[0]  # 반환값 리스트의 [0]이 합쳐진 메쉬
            cmds.delete(root_PLY, ch=True)  # 히스토리 삭제
            root = [root_PLY]
            created_root_ply = True

        self.car.addRoot(root)  # 루트 빌드 (bounding_box/joint 계산 및 컨트롤러 생성)

        # root_PLY는 위치/바운딩박스 측정용 임시 메쉬이므로 빌드 직후 삭제한다.
        # (조인트·컨트롤러는 이미 생성됐고 이후 파이프라인은 root 메쉬를 참조하지 않음)
        if created_root_ply and cmds.objExists(root[0]):
            cmds.delete(root[0])

        # 임시 합본 메쉬 이름(root_PLY)이 root_info의 키로 남으면 컨트롤러 태그(JSON)에 그대로
        # 노출되므로, 안정적인 이름('root')으로 교체한다. (키를 이름 재료로 쓰는 bank 네이밍은
        # createBodyBankController에서 키에 'PLY'가 없어도 동작하도록 처리되어 있음)
        if created_root_ply and 'root_PLY' in self.car.root_info:
            self.car.root_info['root'] = self.car.root_info.pop('root_PLY')
            self.car.root_builder.root_info = self.car.root_info  # 빌더와 동일 객체 공유 보장
            self.car.saveMetaData()  # 교체된 키로 컨트롤러 태그를 다시 기록

        self.ui.selectRoot_listWidget.clear()

    @undo
    def selectWheel(self):
        '''
        바퀴 메쉬 선택
        '''
        wheel = cmds.ls(sl=True)
        self.ui.selectWheel_listWidget.addItems(wheel)

    def clearWheel(self):
        self.ui.selectWheel_listWidget.clear()

    @undo
    def buildWheel(self):
        '''
        바퀴 build
        '''
        lw = self.ui.selectWheel_listWidget
        wheel = [lw.item(i).text() for i in range(lw.count())]  # list widget에서 가져오기
        if not wheel:
            QMessageBox.warning(self, 'Warning', '바퀴(Wheel) 메쉬를 등록해 주세요.')
            self.ui.selectWheel_listWidget.clear()
            return
        self.car.syncWithScene()  # 새 씬/undo 후 남은 이전 빌드 정보 정리
        # 추가 빌드: 이번에 새로 등록되는(기존 wheel_info에 없는) 바퀴만 추려 autoWheel을 그 바퀴에만 적용
        new_wheels = [w for w in wheel if w not in self.car.wheel_info]
        self.car.addWheel(wheel)  # 바퀴 빌드
        if cmds.objExists('place_CON'):
            self.car.addAutoWheel(new_wheels)  # 신규 바퀴에만 autoWheel 연결(기존 바퀴 재연결 안 함)
        self.ui.selectWheel_listWidget.clear()
        self.wheelList()  # 빌드 후 Wheel List 위젯 갱신 (기존에는 버튼에 별도 슬롯으로 연결되어 있던 것을 명시적 호출로 정리)

    def wheelList(self):
        '''
        Wheel List 위젯을 씬의 wheel_GRP 자식 기준으로 다시 채운다(새로고침).
        Maya Undo는 씬 노드만 되돌리고 UI 리스트/내부 wheel_info 딕셔너리는 되돌리지 않으므로,
        undo 후에도 실제 씬 상태와 일치하도록 ① 리스트를 먼저 비우고 ② 사라진 바퀴를 wheel_info에서 정리한 뒤
        ③ wheel_GRP가 있으면 그 자식으로 다시 채운다.
        '''
        lw = self.ui.arrangeWheel_listWidget
        lw.clear()  # 먼저 비운다: wheel_GRP가 없어도(undo 등) stale 항목이 남지 않도록

        # 씬에 더 이상 존재하지 않는(=컨트롤러가 사라진) 바퀴는 내부 wheel_info에서도 제거하여 동기화
        try:
            for mesh in list(self.car.wheel_info.keys()):
                info = self.car.wheel_info.get(mesh) or {}
                main_nul = (info.get('main_controller') or {}).get('nul')
                if not main_nul or not cmds.objExists(main_nul):
                    del self.car.wheel_info[mesh]
        except Exception as e:
            cmds.warning("[wheelList] wheel_info 동기화 중 오류: {}".format(e))

        if not cmds.objExists('wheel_GRP'):  # undo로 wheel_GRP 자체가 사라진 경우 빈 리스트 유지
            return
        wheel_grp = cmds.listRelatives('wheel_GRP', c=True, type='transform') or []
        lw.addItems(wheel_grp)

    @undo
    def autoBuild(self):
        '''Create Auto Build: 체크된 옵션(Bank/Suspension/Handle)과 기본 빌드를 순서대로 실행한다.'''
        self.car.syncWithScene()  # 새 씬/undo 후 남은 이전 빌드 정보 정리
        # 옵션은 켜고 끄는 토글 버튼 (켜져 있으면 포함)
        if self.ui.bank_checkBox.isChecked():
            self.car.addBank()

        if self.ui.suspension_checkBox.isChecked():
            self.car.addSuspension()

        if self.ui.handle_checkBox.isChecked():
            self.car.addHandle()

        self.car.addDefault()
        self.car.addAutoWheel()
        self.car.addHierarchyAll()
        self.car.addAuxillary()


# develop function
def openUI():
    global beanPole
    try:
        beanPole.closeWindow()
        beanPole.deleteLater()
    except:
        pass
    beanPole = BeanPole()
    beanPole.ui.show()


# ============================================================================
#  CURVE DATA  -  컨트롤러 모양 좌표
#  ※ 좌표 데이터는 buildBeanPoleData.json 의 "curves" 항목이 정식 소스(필수 파일)이며,
#     import 시 아래 _loadCurveData 가 읽어 _CURVES 를 채웁니다.
#     클래스 메서드 내부에서는 기존대로 _CURVES["key"] 형태로 참조합니다.
# ============================================================================
_CURVES = {}


# ----------------------------------------------------------------------
#  외부 파일 로드 (buildBeanPoleData.json / buildBeanPoleStyle.qss)
#  - buildBeanPoleData.json: 컨트롤러 커브 좌표의 정식 소스(필수). 없으면 경고가 뜨고
#    컨트롤러 커브를 만들 수 없다. buildBeanPole.py 와 같은 폴더에 함께 배포할 것.
#  - buildBeanPoleStyle.qss: UI 스타일(QSS)의 정식 소스. 없으면 경고가 뜨고 스타일 없이
#    (마야 기본 룩) 표시된다 — 기능은 동작.
#  - buildBeanPoleUI.py: UI 위젯/레이아웃 구성 모듈(필수). 없으면 경고가 뜨고 UI 생성 불가.
#  - buildBeanPoleUsd.py: USD 연동 모듈(선택). 없으면 USD 기능만 비활성, 메쉬 방식은 정상 동작.
# ----------------------------------------------------------------------
DATA_FILE = 'buildBeanPoleData.json'
STYLE_FILE = 'buildBeanPoleStyle.qss'
UI_FILE = 'buildBeanPoleUI.py'
USD_FILE = 'buildBeanPoleUsd.py'


def _scriptDir():
    import os
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        return os.getcwd()  # Script Editor 등 __file__ 이 없는 경우


def _loadCurveData():
    '''buildBeanPoleData.json 의 "curves" 를 읽어 _CURVES 를 채운다(필수 데이터 파일).
    파일이 없거나 깨졌으면 경고만 출력한다(툴 UI는 뜨지만 컨트롤러 커브 생성 불가).'''
    import os
    path = os.path.join(_scriptDir(), DATA_FILE)
    if not os.path.isfile(path):
        cmds.warning("[BeanPole] {0} 이 없습니다. buildBeanPole.py 와 같은 폴더에 두세요. "
                     "(커브 좌표가 없어 컨트롤러 생성 불가)".format(DATA_FILE))
        return
    try:
        with open(path, 'r') as f:
            data = json.load(f)
    except (IOError, OSError, ValueError) as e:
        cmds.warning("[BeanPole] {0} 읽기 실패(컨트롤러 생성 불가): {1}".format(DATA_FILE, e))
        return
    curves = data.get('curves') if isinstance(data, dict) else None
    if not isinstance(curves, dict):
        cmds.warning("[BeanPole] {0} 에 'curves' 항목이 없습니다(컨트롤러 생성 불가).".format(DATA_FILE))
        return
    for key, pts in curves.items():
        if isinstance(pts, list) and pts:
            _CURVES[key] = pts
        else:
            cmds.warning("[BeanPole] {0} 의 '{1}' 좌표가 비어 있거나 형식이 달라 무시함.".format(DATA_FILE, key))
    # 로드 결과를 Script Editor에서 바로 확인할 수 있도록 출력
    print("[BeanPole] 커브 데이터 로드: {0} ({1}종)".format(DATA_FILE, len(_CURVES)))


def _readStyleFile():
    '''buildBeanPoleStyle.qss(UI 스타일의 정식 소스) 내용을 돌려준다.
    없거나 읽기 실패면 None — UI는 스타일 없이(마야 기본 룩) 표시되고 기능은 동작한다.'''
    import os
    import io
    path = os.path.join(_scriptDir(), STYLE_FILE)
    if not os.path.isfile(path):
        cmds.warning("[BeanPole] {0} 이 없습니다. buildBeanPole.py 와 같은 폴더에 두세요. "
                     "(UI가 기본 스타일로 표시됨)".format(STYLE_FILE))
        return None
    try:
        with io.open(path, 'r', encoding='utf-8') as f:
            text = f.read()
    except (IOError, OSError, ValueError) as e:
        cmds.warning("[BeanPole] {0} 읽기 실패(UI가 기본 스타일로 표시됨): {1}".format(STYLE_FILE, e))
        return None
    if not text.strip():
        cmds.warning("[BeanPole] {0} 내용이 비어 있습니다(UI가 기본 스타일로 표시됨).".format(STYLE_FILE))
        return None
    # 로드 결과를 Script Editor에서 바로 확인할 수 있도록 출력
    print("[BeanPole] 스타일 로드: {0}".format(STYLE_FILE))
    return text


def _loadCompanionModule(file_name, label, missing_note):
    '''같은 폴더의 동반 모듈(file_name)을 로드해 돌려준다. 실패 시 None.
    이미 로드돼 있으면 reload 하여, buildBeanPole 재로드 시 동반 모듈 수정도 함께 반영되게 한다.
    label 은 출력용 이름, missing_note 는 없을 때 영향 안내 문구.'''
    import os
    import sys
    import importlib
    mod_name = os.path.splitext(file_name)[0]
    d = _scriptDir()
    if d not in sys.path:
        sys.path.insert(0, d)
    if mod_name in sys.modules:
        try:
            from importlib import reload as _reload  # Python 3
        except ImportError:
            _reload = reload  # Python 2 내장 reload
        try:
            mod = _reload(sys.modules[mod_name])
            print("[BeanPole] {0} 로드: {1} (reload)".format(label, file_name))
            return mod
        except Exception as e:
            cmds.warning("[BeanPole] {0} reload 실패(기존 로드본 사용): {1}".format(file_name, e))
            return sys.modules[mod_name]
    if not os.path.isfile(os.path.join(d, file_name)):
        cmds.warning("[BeanPole] {0} 이 없습니다. buildBeanPole.py 와 같은 폴더에 두세요. "
                     "({1})".format(file_name, missing_note))
        return None
    try:
        mod = importlib.import_module(mod_name)
    except Exception as e:
        cmds.warning("[BeanPole] {0} 로드 실패({1}): {2}".format(file_name, missing_note, e))
        return None
    print("[BeanPole] {0} 로드: {1}".format(label, file_name))
    return mod


def _loadUIModule():
    '''buildBeanPoleUI.py(UI 위젯 구성 모듈, 필수)를 로드해 돌려준다. 실패 시 None.'''
    return _loadCompanionModule(UI_FILE, 'UI 모듈', 'UI 생성 불가')


def _loadUsdModule():
    '''buildBeanPoleUsd.py(USD 연동 모듈, 선택)를 로드해 돌려준다. 실패 시 None — USD 기능만 비활성.'''
    return _loadCompanionModule(USD_FILE, 'USD 모듈', 'USD 기능 비활성, 메쉬 방식은 정상 동작')


_loadCurveData()
_UI = _loadUIModule()
_USD = _loadUsdModule()
