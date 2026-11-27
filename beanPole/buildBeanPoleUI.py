# -*- coding: utf-8 -*-
"""
[요약]
BeanPole UI 모듈 — 메인 윈도우의 위젯/레이아웃을 구성한다. (buildBeanPole.py 의 필수 동반 파일)

[설명]
BeanPole 메인 윈도우에 들어가는 위젯과 레이아웃을 코드로 직접 생성한다
(.ui 파일 미사용, 스타일은 buildBeanPoleStyle.qss — buildBeanPole.py 쪽에서 읽어 적용).
위젯은 모두 윈도우의 어트리뷰트(win.xxx_pushButton 등)로 추가되므로,
buildBeanPole.py 의 슬롯/로직 코드는 self.ui.* 로 위젯을 참조한다.

화면은 작업 순서대로 위에서 아래로 놓인다.
  1. 모델 불러오기 : USD 경로 / 버전 / 메쉬·USD 선택 / 불러오기
  2. 리그 빌드     : Wheels 목록 + Root·Wheel 등록과 Build / 옵션 토글 / Auto Build
  3. 연결 · 전환   : Constraint / [목표 모드·버전 ▾ | 현재 → 목표 전환] (한 줄 띠)

[사용법]
직접 실행하지 않는다. buildBeanPole.py 가 같은 폴더에서 이 모듈을 임포트하여
BeanPole 윈도우 생성 시 buildUI(win) 을 호출한다.

    import buildBeanPole
    buildBeanPole.openUI()
"""

# Import Qt Modules (PySide2 / PySide6 호환)
try:
    from PySide2 import QtCore, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtWidgets


VERSION = '3.07'  # buildBeanPole.VERSION 과 같아야 함 (다르면 UI 하단에 불일치 표시)

# 위젯 높이 (px) — 주요 버튼은 크게, 보조 버튼은 작게
H_PRIMARY = 44   # 불러오기 / Auto Build / 전환
H_ACTION = 36    # Build / Constraint / 경로 입력
H_SMALL = 30     # + / x / 옵션 토글 / 목록 버튼
W_ICON = 36      # + / x / ... 버튼 폭


def _button(text, height=H_ACTION, width=None, name=None, checkable=False, tip=None):
    '''QPushButton 을 만든다. 높이/폭, QSS objectName, 토글 여부, 툴팁을 한 번에 지정한다.'''
    btn = QtWidgets.QPushButton(text)
    btn.setFixedHeight(height)
    if width:
        btn.setFixedWidth(width)
    if name:
        btn.setObjectName(name)
    if checkable:
        btn.setCheckable(True)
    if tip:
        btn.setToolTip(tip)
    btn.setCursor(QtCore.Qt.PointingHandCursor)
    return btn


def _stepHeader(number, title):
    '''단계 머리줄(동그란 번호 + 제목) 레이아웃을 만든다.'''
    row = QtWidgets.QHBoxLayout()
    row.setSpacing(6)
    num = QtWidgets.QLabel(str(number))
    num.setObjectName('stepNumber')
    num.setAlignment(QtCore.Qt.AlignCenter)
    num.setFixedSize(20, 20)
    row.addWidget(num)
    if title:
        label = QtWidgets.QLabel(title)
        label.setObjectName('stepTitle')
        row.addWidget(label)
    row.addStretch(1)
    return row


def _stepBox(name='stepBox'):
    '''단계 상자(QFrame)와 그 안의 세로 레이아웃을 만든다.'''
    box = QtWidgets.QFrame()
    box.setObjectName(name)
    layout = QtWidgets.QVBoxLayout(box)
    layout.setContentsMargins(10, 8, 10, 10)
    layout.setSpacing(6)
    return box, layout


def _registerRow(win, label, prefix, list_height):
    '''Root / Wheel 등록 줄(라벨, 선택 목록, +, x, Build)을 만들어 win 에 붙이고 레이아웃을 돌려준다.
    위젯 이름: {prefix}_listWidget 은 select{Prefix}_listWidget 규칙을 따른다.'''
    row = QtWidgets.QHBoxLayout()
    row.setSpacing(6)
    title = QtWidgets.QLabel(label)
    title.setObjectName('rowLabel')
    title.setFixedWidth(42)
    row.addWidget(title)

    lw = QtWidgets.QListWidget()
    lw.setFixedHeight(list_height)
    setattr(win, 'select{0}_listWidget'.format(prefix), lw)
    row.addWidget(lw, 1)

    add_btn = _button('+', list_height, W_ICON, tip='선택한 노드 등록')
    clear_btn = _button(u'✕', list_height, W_ICON, tip='등록 비우기')
    build_btn = _button('Build', list_height, 70)
    setattr(win, 'select{0}_pushButton'.format(prefix), add_btn)
    setattr(win, 'clear{0}_pushButton'.format(prefix), clear_btn)
    setattr(win, 'build{0}_pushButton'.format(prefix), build_btn)
    for btn in (add_btn, clear_btn, build_btn):
        row.addWidget(btn)
    return row


def _buildLoadStep(win):
    '''1단계 "모델 불러오기" 상자: USD 경로 / ... / 버전, 메쉬·USD 선택 / 불러오기.'''
    box, v = _stepBox('stepBoxFirst')
    v.addLayout(_stepHeader(1, '모델 불러오기'))

    path_h = QtWidgets.QHBoxLayout()
    path_h.setSpacing(6)
    win.usdPath_lineEdit = QtWidgets.QLineEdit()
    win.usdPath_lineEdit.setPlaceholderText('/show/.../asset/carC/model/model.usd')
    win.usdPath_lineEdit.setFixedHeight(H_ACTION)
    win.usdBrowse_pushButton = _button('...', H_ACTION, W_ICON, tip='USD 파일 찾기')
    win.usdVersion_comboBox = QtWidgets.QComboBox()
    win.usdVersion_comboBox.setFixedSize(84, H_ACTION)
    win.usdVersion_comboBox.setToolTip('불러올 버전 (맨 위가 최신)')
    path_h.addWidget(win.usdPath_lineEdit, 1)
    path_h.addWidget(win.usdBrowse_pushButton)
    path_h.addWidget(win.usdVersion_comboBox)
    v.addLayout(path_h)

    load_h = QtWidgets.QHBoxLayout()
    load_h.setSpacing(6)
    win.usdModeMesh_pushButton = _button('메쉬', H_PRIMARY, 72, checkable=True)
    win.usdModeUsd_pushButton = _button('USD', H_PRIMARY, 72, checkable=True)
    win.usdModeUsd_pushButton.setChecked(True)
    win.usdMode_buttonGroup = QtWidgets.QButtonGroup(box)
    win.usdMode_buttonGroup.setExclusive(True)
    win.usdMode_buttonGroup.addButton(win.usdModeMesh_pushButton)
    win.usdMode_buttonGroup.addButton(win.usdModeUsd_pushButton)
    win.usdLoad_pushButton = _button('불러오기', H_PRIMARY, name='loadButton')  # 첫 단계 — 글자만 강조색
    load_h.addWidget(win.usdModeMesh_pushButton)
    load_h.addWidget(win.usdModeUsd_pushButton)
    load_h.addWidget(win.usdLoad_pushButton, 1)
    v.addLayout(load_h)
    return box


def _buildRigStep(win):
    '''2단계 "리그 빌드" 상자: 왼쪽 Wheels 목록(새로고침/삭제), 오른쪽 Root·Wheel 등록 / 옵션 / Auto Build.'''
    box, v = _stepBox()
    v.addLayout(_stepHeader(2, '리그 빌드'))

    body = QtWidgets.QHBoxLayout()
    body.setSpacing(10)

    # 왼쪽: 빌드된 바퀴 목록
    left = QtWidgets.QVBoxLayout()
    left.setSpacing(4)
    wheels = QtWidgets.QLabel('Wheels')
    wheels.setObjectName('rowLabel')
    left.addWidget(wheels)
    win.arrangeWheel_listWidget = QtWidgets.QListWidget()
    win.arrangeWheel_listWidget.setFixedWidth(170)
    left.addWidget(win.arrangeWheel_listWidget, 1)
    list_btns = QtWidgets.QHBoxLayout()
    list_btns.setSpacing(4)
    win.refreshWheel_pushButton = _button(u'↻', H_SMALL, tip='씬 기준으로 목록 새로고침')
    win.deleteWheel_pushButton = _button(u'✕', H_SMALL, tip='선택한 바퀴 빌드 삭제 (Delete 키, 우클릭)')
    list_btns.addWidget(win.refreshWheel_pushButton)
    list_btns.addWidget(win.deleteWheel_pushButton)
    left.addLayout(list_btns)
    body.addLayout(left)

    # 오른쪽: 등록 / 옵션 / Auto Build
    right = QtWidgets.QVBoxLayout()
    right.setSpacing(8)
    right.addLayout(_registerRow(win, 'Root', 'Root', H_ACTION))
    right.addLayout(_registerRow(win, 'Wheel', 'Wheel', 64))

    # 옵션: 글자 옆 동그라미 색으로 켜짐/꺼짐 표시 (QCheckBox 의 indicator 를 QSS 로 동그랗게)
    option_h = QtWidgets.QHBoxLayout()
    option_h.setSpacing(6)
    win.bank_checkBox = QtWidgets.QCheckBox('Bank')
    win.suspension_checkBox = QtWidgets.QCheckBox('Suspension')
    win.handle_checkBox = QtWidgets.QCheckBox('Handle')
    for cb in (win.bank_checkBox, win.suspension_checkBox, win.handle_checkBox):
        cb.setObjectName('optionToggle')
        cb.setChecked(True)
        cb.setFixedHeight(H_SMALL)
        cb.setToolTip('Auto Build 에 포함 (켜짐/꺼짐)')
        cb.setCursor(QtCore.Qt.PointingHandCursor)
        option_h.addWidget(cb, 1)
    right.addLayout(option_h)

    right.addStretch(1)
    win.createBP_pushButton = _button('Auto Build', H_PRIMARY, name='primaryButton')
    right.addWidget(win.createBP_pushButton)
    body.addLayout(right, 1)

    v.addLayout(body)
    return box


def _buildSwitchStep(win):
    '''3단계 한 줄 띠: 번호 / Constraint / [목표 모드·버전 ▾ | 현재 → 목표] 전환 버튼.'''
    strip = QtWidgets.QFrame()
    strip.setObjectName('stepStrip')
    row = QtWidgets.QHBoxLayout(strip)
    row.setContentsMargins(0, 10, 0, 0)
    row.setSpacing(8)
    row.addLayout(_stepHeader(3, ''))

    win.usdConstraint_pushButton = _button('Constraint', H_PRIMARY,
                                           tip='조인트 1개 + 연결할 그룹(부품)을 선택하고 누르기')
    row.addWidget(win.usdConstraint_pushButton, 2)

    # 목표 콤보와 전환 버튼은 붙여서 하나의 컨트롤처럼 보이게 한다
    switch_h = QtWidgets.QHBoxLayout()
    switch_h.setSpacing(0)
    win.usdTarget_comboBox = QtWidgets.QComboBox()
    win.usdTarget_comboBox.setObjectName('targetCombo')
    win.usdTarget_comboBox.setFixedSize(110, H_PRIMARY)
    win.usdTarget_comboBox.setToolTip('전환할 모드와 버전')
    win.usdSwitch_pushButton = _button('전환', H_PRIMARY, name='switchButton')
    switch_h.addWidget(win.usdTarget_comboBox)
    switch_h.addWidget(win.usdSwitch_pushButton, 1)
    row.addLayout(switch_h, 3)
    return strip


def buildUI(win):
    '''BeanPole 메인 윈도우(win)에 위젯/레이아웃을 구성한다.
    (1 모델 불러오기 / 2 리그 빌드 / 3 연결·전환 띠 / 하단 버전 표시 — 위젯은 win 의 어트리뷰트로 추가됨)'''
    win.setWindowTitle('BeanPole')
    win.resize(640, 640)

    central = QtWidgets.QWidget()
    win.setCentralWidget(central)
    root_v = QtWidgets.QVBoxLayout(central)
    root_v.setContentsMargins(12, 12, 12, 8)
    root_v.setSpacing(10)

    root_v.addWidget(_buildLoadStep(win))
    root_v.addWidget(_buildRigStep(win), 1)
    root_v.addWidget(_buildSwitchStep(win))

    # 하단: 버전 표시 (코어가 버전/불일치 문구로 갱신)
    bottom_h = QtWidgets.QHBoxLayout()
    bottom_h.addStretch(1)
    win.version_label = QtWidgets.QLabel('BeanPole ver {0}'.format(VERSION))
    win.version_label.setObjectName('verLabel')
    bottom_h.addWidget(win.version_label)
    root_v.addLayout(bottom_h)

    # QSS 스타일 적용 (buildBeanPoleStyle.qss — buildBeanPole.py 의 _stylesheet 가 읽음)
    win.setStyleSheet(win._stylesheet())
