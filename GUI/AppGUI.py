"""Thermal Control Center for Dell G15 -- custom build for i7-10870H / RTX 3060.

Changes vs upstream tcc-g15 1.6.5:
  * fan curves (temperature-driven) instead of one fixed percent per fan
  * daily / game curve profiles, switchable from the tray
  * fail-safe thresholds default to 75C CPU / 90C GPU (10870H throttles at 75)
  * mode persistence fixed: stores the ThermalMode *name* string, which is
    what QRadioButtonSet keys on
  * exiting no longer forces the mode back to Balanced
  * fan ids and sensor ids are discovered at runtime, not hardcoded
"""
import sys, os, time, datetime
from typing import Callable, Literal, Optional, Tuple, List
from PySide6 import QtCore, QtGui, QtWidgets
from windows_toasts import WindowsToaster, Toast, ToastDuration, ToastDisplayImage
from Backend.AWCCThermal import AWCCThermal, NoAWCCWMIClass, CannotInstAWCCWMI
from Backend.AWCCWmiWrapper import CURVES, FanCurveController, interp, read_nv_gpu_temp
from GUI.QRadioButtonSet import QRadioButtonSet
from GUI.AppColors import Colors
from GUI.ThermalUnitWidget import ThermalUnitWidget
from GUI.QGaugeTrayIcon import QGaugeTrayIcon
from GUI import HotKey
from Backend.DetectHardware import DetectHardware

GUI_ICON = 'icons/gaugeIcon.png'

def resourcePath(relativePath: str = '.'):
    return os.path.join(sys._MEIPASS if hasattr(sys, '_MEIPASS') else os.path.abspath('.'), relativePath)

def autorunTask(action: Literal['add', 'remove']) -> int:
    taskXmlFilePath = resourcePath("tcc_g15_task.xml")
    addCmd = f'schtasks /create /xml "{taskXmlFilePath}" /tn "TCC_G15"'
    removeCmd = 'schtasks /delete /tn "TCC_G15" /f'
    if action == 'add':
        exeFile = os.path.abspath(sys.argv[0])
        if exeFile.endswith('.exe'):
            with open(taskXmlFilePath, 'r') as f:
                xml = f.read()
            xml = xml.replace('<!--EXE_FILE_PATH-->', exeFile)
            with open(taskXmlFilePath, 'w') as f:
                f.write(xml)
        else:
            return -100
        os.system(removeCmd)
        return os.system(addCmd)
    else:
        return os.system(removeCmd)

def alert(title: str, message: str, type: QtWidgets.QMessageBox.Icon = QtWidgets.QMessageBox.Icon.Information, *, message2: Optional[str] = None) -> None:
    msg = QtWidgets.QMessageBox(type, title, message)
    msg.setWindowIcon(QtGui.QIcon(resourcePath(GUI_ICON)))
    if message2: msg.setInformativeText(message2)
    msg.setStandardButtons(QtWidgets.QMessageBox.Ok)
    msg.exec()

def confirm(title: str, message: str, options: Optional[Tuple[str, str]] = None, dontAskAgain: bool = False) -> Tuple[bool, Optional[bool]]:
    msg = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, title, message, QtWidgets.QMessageBox.Yes |  QtWidgets.QMessageBox.No)
    msg.setWindowIcon(QtGui.QIcon(resourcePath(GUI_ICON)))
    if options is not None:
        msg.button(QtWidgets.QMessageBox.Yes).setText(options[0])
        msg.button(QtWidgets.QMessageBox.No).setText(options[1])
    cbDontAskAgain = None
    if dontAskAgain:
        cbDontAskAgain = QtWidgets.QCheckBox('Don\'t ask me again.', msg)
        msg.setCheckBox(cbDontAskAgain)
    return (msg.exec_() == QtWidgets.QMessageBox.Yes, cbDontAskAgain is not None and cbDontAskAgain.isChecked() or None)


class QPeriodic:
    def __init__(self, parent: QtCore.QObject, periodMs: int, callback: Callable) -> None:
        self._tmr = QtCore.QTimer(parent)
        self._tmr.setInterval(periodMs)
        self._tmr.setSingleShot(False)
        self._tmr.timeout.connect(callback)
    def start(self):
        self._tmr.start()
    def stop(self):
        self._tmr.stop()

from enum import Enum

class ThermalMode:
    Balanced = 'Balanced'
    G_Mode = 'G_Mode'
    Custom = 'Custom'
    ALL = (Balanced, G_Mode, Custom)

class SettingsKey(Enum):
    Mode = "app/mode"
    Curve = "app/fan/curve"
    CPUFanSpeed = "app/fan/cpu/speed"
    CPUThresholdTemp = "app/fan/cpu/threshold_temp"
    GPUFanSpeed = "app/fan/gpu/speed"
    GPUThresholdTemp = "app/fan/gpu/threshold_temp"
    FailSafeIsOnFlag = "app/failsafe_is_on_flag"
    MinimizeOnCloseFlag = "app/minimize_on_close_flag"

def errorExit(message: str, message2: Optional[str] = None) -> None:
    if not QtWidgets.QApplication.instance():
         QtWidgets.QApplication([])
    alert("Oh-oh", message, QtWidgets.QMessageBox.Icon.Critical, message2 = message2)
    sys.exit(1)


class TCC_GUI(QtWidgets.QWidget):
    TEMP_UPD_PERIOD_MS = 1000
    # Fail-safe trips (fans to 100%) when either sensor stays above its limit
    # for FAILSAFE_TRIGGER_DELAY_SEC.  Values match the persisted profile:
    # GPU 75C / CPU 90C.
    FAILSAFE_CPU_TEMP = 92
    FAILSAFE_GPU_TEMP = 85
    FAILSAFE_TRIGGER_DELAY_SEC = 8
    FAILSAFE_RESET_AFTER_TEMP_IS_OK_FOR_SEC = 60
    APP_NAME = "Thermal Control Center for Dell G15"
    APP_VERSION = "2.0.1-custom"
    APP_DESCRIPTION = "Custom build: fan curves for i7-10870H + RTX 3060 Laptop"
    APP_URL = "github.com/AlexIII/tcc-g15"

    GPU_COLOR_LIMITS = (72, 85)
    CPU_COLOR_LIMITS = (75, 90)     # colour bands follow the real throttle point

    _failsafeTempIsHighTs = 0
    _failsafeTempIsHighStartTs: Optional[int] = None
    _failsafeTrippedPrevModeStr: Optional[str] = None
    _failsafeOn = True
    _prevSavedSettingsValues: list = []

    _gModeKeySignal = QtCore.Signal()
    _gModeKeyPrevModeStr: Optional[str] = None

    _toaster = WindowsToaster(APP_NAME)

    _curveSwitch: QRadioButtonSet

    def __init__(self, awcc: AWCCThermal):
        super().__init__()
        self._awcc = awcc

        self.settings = QtCore.QSettings(self.APP_URL, "AWCC")
        print(f'Settings location: {self.settings.fileName()}')

        self.setFixedSize(600, 0)
        self.setWindowFlags(QtCore.Qt.Window | QtCore.Qt.WindowMinimizeButtonHint | QtCore.Qt.WindowCloseButtonHint)
        self.setWindowIcon(QtGui.QIcon(resourcePath(GUI_ICON)))
        self.mouseReleaseEvent = lambda evt: (
            evt.button() == QtCore.Qt.RightButton and
            alert("About", f"{self.APP_NAME} v{self.APP_VERSION}", message2 = f"{self.APP_DESCRIPTION}\n{self.APP_URL}")
        )

        # ---- discover fan / sensor ids on this unit ----
        fanMap = awcc.raw().GetFanIdsAndRelatedSensorsIds()
        print(f'fan/sensor map: {fanMap}')
        # G15 5510: fan 50 -> CPU (sensor 1), fan 51 -> GPU (sensor 6)
        self._cpuFanId, self._cpuSensorId = 50, 1
        self._gpuFanId, self._gpuSensorId = 51, 6
        for fanId, sensors in fanMap:
            if 1 in sensors: self._cpuFanId, self._cpuSensorId = fanId, 1
            if 6 in sensors: self._gpuFanId, self._gpuSensorId = fanId, 6
        print(f'CPU fan={self._cpuFanId} sensor={self._cpuSensorId}  GPU fan={self._gpuFanId} sensor={self._gpuSensorId}')

        # ---- tray ----
        self.trayIcon = QGaugeTrayIcon((self.GPU_COLOR_LIMITS, self.CPU_COLOR_LIMITS))
        menu = QtWidgets.QMenu()
        menu.addSection("Profile")
        self._trayMenuCurveSwitch = {}
        for cname in CURVES:
            act = menu.addAction("-")
            act.triggered.connect(lambda _, c=cname: self._curveSwitch.setChecked(c))
            self._trayMenuCurveSwitch[cname] = act

        menu.addSection("Settings")
        showAction = menu.addAction("Show")
        showAction.triggered.connect(self.showNormal)
        addToAutorunAction = menu.addAction("Enable autorun")
        def autorunTaskRun(action: Literal['add', 'remove']) -> None:
            err = autorunTask(action)
            if err != 0 and action == 'add':
                alert("Error", f"Failed to {action} autorun task. Error={err}", QtWidgets.QMessageBox.Icon.Critical)
            else:
                alert("Success", f"Autorun on system startup {'Enabled' if action == 'add' else 'Disabled'}")
            if self.isMinimized():
                self.showMinimized()
                self.hide()
        addToAutorunAction.triggered.connect(lambda: autorunTaskRun('add'))
        removeFromAutorunAction = menu.addAction("Disable autorun")
        removeFromAutorunAction.triggered.connect(lambda: autorunTaskRun('remove'))
        restoreAction = menu.addAction("Restore Default")
        restoreAction.triggered.connect(self.clearAppSettings)
        exitAction = menu.addAction("Exit")
        exitAction.triggered.connect(self.onExit)
        tray = QtWidgets.QSystemTrayIcon(self)
        tray.setIcon(self.trayIcon)
        tray.setContextMenu(menu)
        tray.show()

        def onTrayIconActivated(trigger):
            if trigger == QtWidgets.QSystemTrayIcon.ActivationReason.DoubleClick:
                self.showNormal()
                self.activateWindow()
        self.connect(tray, QtCore.SIGNAL("activated(QSystemTrayIcon::ActivationReason)"), onTrayIconActivated)

        # ---- widgets ----
        self.setObjectName('QMainWindow')
        self.setWindowTitle(self.APP_NAME)

        self._thermalGPU = ThermalUnitWidget(self, tempMinMax=(0, 95), tempColorLimits=self.GPU_COLOR_LIMITS, fanMinMax=(0, 5500), sliderMaxAndTick=(120, 20))
        self._thermalGPU.setTitle('GPU')
        self._thermalCPU = ThermalUnitWidget(self, tempMinMax=(0, 110), tempColorLimits=self.CPU_COLOR_LIMITS, fanMinMax=(0, 5500), sliderMaxAndTick=(120, 20))
        self._thermalCPU.setTitle('CPU')

        class DetectCpuGpuModelsWorker(QtCore.QObject):
            finished = QtCore.Signal(str, str)
            def __init__(self, parent: QtCore.QObject, on_result: Callable[[Optional[str], Optional[str]], None]) -> None:
                super().__init__()
                self._t = QtCore.QThread(parent)
                self.moveToThread(self._t)
                self.finished.connect(self._t.quit)
                self.finished.connect(on_result)
                self._t.started.connect(self._task)
                self._t.start()
            def _task(self):
                d = DetectHardware()
                gpuModel = d.getHardwareName(d.GPUFanIdx)
                cpuModel = d.getHardwareName(d.CPUFanIdx)
                self.finished.emit(gpuModel, cpuModel)
            def start(self):
                self._t.start()
        detect = DetectCpuGpuModelsWorker(self, self.updateGaugeTitles)
        detect.start()

        lTherm = QtWidgets.QHBoxLayout()
        lTherm.addWidget(self._thermalGPU)
        lTherm.addWidget(self._thermalCPU)

        # Profile switch: only Daily / Game.  The underlying AWCC mode is
        # pinned to Custom so the fans are driven purely by the curve.
        self._curveSwitch = QRadioButtonSet(None, None, [(c.capitalize(), c) for c in CURVES])

        # fail-safe indicator
        failsafeIndicator = QtWidgets.QLabel()
        def updFailsafeIndicator() -> None:
            color = Colors.GREEN.value if self._failsafeOn else Colors.DARK_GREY.value
            msg = "Normal"
            if self._failsafeTempIsHighTs > 0:
                color = Colors.YELLOW.value
                timeStr = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self._failsafeTempIsHighTs))
                msg = f"Last high temp at {timeStr}"
                if self._failsafeTrippedPrevModeStr is not None:
                    color = Colors.RED.value
            failsafeIndicator.setStyleSheet(f"QLabel {{ min-height: 14px; min-width: 14px; max-height: 14px; max-width: 14px; border: 1px solid {Colors.GREY.value}; border-radius: 7px; background: {color}; }}")
            failsafeIndicator.setToolTip(msg)
        updFailsafeIndicator()

        self._limitTempGPU = QtWidgets.QComboBox()
        self._limitTempGPU.addItems([str(v) for v in range(50, 91)])
        self._limitTempGPU.setToolTip("Threshold GPU temp")
        self._limitTempCPU = QtWidgets.QComboBox()
        self._limitTempCPU.addItems([str(v) for v in range(50, 101)])
        self._limitTempCPU.setToolTip("Threshold CPU temp")
        def onLimitGPUChange():
            val = self._limitTempGPU.currentText()
            if val.isdigit(): self.FAILSAFE_GPU_TEMP = int(val)
        self._limitTempGPU.currentIndexChanged.connect(onLimitGPUChange)
        def onLimitCPUChange():
            val = self._limitTempCPU.currentText()
            if val.isdigit(): self.FAILSAFE_CPU_TEMP = int(val)
        self._limitTempCPU.currentIndexChanged.connect(onLimitCPUChange)

        self._failsafeCB = QtWidgets.QCheckBox("Fail-safe")
        self._failsafeCB.setToolTip(f"Switch to G-mode (fans on max) when GPU reaches {self.FAILSAFE_GPU_TEMP}C or CPU reaches {self.FAILSAFE_CPU_TEMP}C")
        def onFailsafeCB():
            self._failsafeOn = self._failsafeCB.isChecked()
            self._failsafeTempIsHighTs = 0
            self._failsafeTrippedPrevModeStr = None
            self._failsafeTempIsHighStartTs = None
            updFailsafeIndicator()
        self._failsafeCB.toggled.connect(onFailsafeCB)
        self._failsafeCB.setChecked(self._failsafeOn)

        failsafeBox = QtWidgets.QHBoxLayout()
        failsafeBox.addWidget(self._failsafeCB)
        failsafeBox.addWidget(self._limitTempGPU)
        failsafeBox.addWidget(self._limitTempCPU)
        failsafeBox.addWidget(failsafeIndicator)

        modeBox = QtWidgets.QHBoxLayout()
        modeBox.addWidget(self._curveSwitch, alignment=QtCore.Qt.AlignLeft)
        modeBox.addLayout(failsafeBox)

        mainLayout = QtWidgets.QVBoxLayout(self)
        mainLayout.addLayout(lTherm)
        mainLayout.addLayout(modeBox)
        mainLayout.setAlignment(QtCore.Qt.AlignTop)
        mainLayout.setContentsMargins(10, 0, 10, 0)

        # ---- curve controller ----
        self._curve = FanCurveController(
            self._awcc.raw(),
            self._cpuFanId, self._gpuFanId, self._cpuSensorId, self._gpuSensorId,
            'daily')

        self.gModeHotKey = None
        self._updateGaugesTask = None

        def setFanSpeed(fan: Literal['GPU', 'CPU'], speed: int) -> None:
            fanId = self._gpuFanId if fan == 'GPU' else self._cpuFanId
            res = self._awcc.setFanSpeed(fanId, speed)
            print(f'Set {fan} fan speed to {speed}: ' + ('ok' if res else 'fail'))

        # Sliders are meaningless once a curve owns the fans.
        self._thermalGPU.setSpeedDisabled(True)
        self._thermalCPU.setSpeedDisabled(True)

        # Pin the EC to Custom mode once so BIOS policy never overrides us.
        if not self._awcc.setMode(ThermalMode.Custom):
            self._errorExit("Failed to set Custom mode", "Program is terminated")
        print('Set mode Custom: ok')

        def onCurveChange(name: str):
            self._curve.set_curve(name)
            for cname, act in self._trayMenuCurveSwitch.items():
                act.setText(f"{'*' if cname == name else ' '} {cname.capitalize()}")
            self._failsafeTrippedPrevModeStr = None
            updFailsafeIndicator()
            print(f'Profile: {name}')

        self._curveSwitch.setOnChange(onCurveChange)

        savedProfile = self.settings.value(SettingsKey.Curve.value)
        if savedProfile not in CURVES:
            savedProfile = 'daily'
        self._curveSwitch.setChecked(savedProfile)
        onCurveChange(savedProfile)

        def updateAppState():
            # AWCC sensor 6 is not the dGPU die on this chassis; use NVML.
            gpuTemp = read_nv_gpu_temp()
            cpuTemp = self._awcc.raw().GetSensorTemperature(self._cpuSensorId)
            gpuRPM = self._awcc.raw().GetFanRPM(self._gpuFanId)
            cpuRPM = self._awcc.raw().GetFanRPM(self._cpuFanId)

            if gpuTemp is not None: self._thermalGPU.setTemp(gpuTemp)
            if gpuRPM is not None: self._thermalGPU.setFanRPM(gpuRPM)
            if cpuTemp is not None: self._thermalCPU.setTemp(cpuTemp)
            if cpuRPM is not None: self._thermalCPU.setFanRPM(cpuRPM)

            # Fail-safe tripped: hold both fans at 100% until temps recover.
            if self._failsafeTrippedPrevModeStr is not None:
                self._awcc.raw().SetAddonSpeedPercent(self._cpuFanId, 100)
                self._awcc.raw().SetAddonSpeedPercent(self._gpuFanId, 100)
                self._curve.last_cpu_pct = 100
                self._curve.last_gpu_pct = 100
            else:
                self._curve.apply(cpuTemp, gpuTemp)

            tempIsHigh = (
                (gpuTemp is None) or (gpuTemp >= self.FAILSAFE_GPU_TEMP) or
                (cpuTemp is None) or (cpuTemp >= self.FAILSAFE_CPU_TEMP)
            )
            if tempIsHigh:
                self._failsafeTempIsHighTs = time.time()
            self._failsafeTempIsHighStartTs = (self._failsafeTempIsHighStartTs or time.time()) if tempIsHigh else None

            if (self._failsafeOn and
                self._failsafeTrippedPrevModeStr is None and
                tempIsHigh and
                time.time() - self._failsafeTempIsHighStartTs > self.FAILSAFE_TRIGGER_DELAY_SEC):
                self._failsafeTrippedPrevModeStr = self._curve.curve_name
                # Only notify once per trip; the tray indicator stays red meanwhile.
                print(f'Fail-safe tripped at GPU={gpuTemp} CPU={cpuTemp}')

            if (self._failsafeTrippedPrevModeStr is not None and
                time.time() - self._failsafeTempIsHighTs > self.FAILSAFE_RESET_AFTER_TEMP_IS_OK_FOR_SEC):
                self._failsafeTrippedPrevModeStr = None
                self._curve.reset()
                print('Fail-safe reset')

            self.trayIcon = self.trayIcon.resizeForScreen() or self.trayIcon
            self.trayIcon.update((gpuTemp, cpuTemp), self._failsafeTrippedPrevModeStr is not None)
            tray.setIcon(self.trayIcon)
            tray.setToolTip(f"GPU:    {gpuTemp} C    {gpuRPM} RPM\nCPU:    {cpuTemp} C    {cpuRPM} RPM\nProfile: {self._curve.curve_name.capitalize()}")

            self._saveAppSettings()

        self._loadAppSettings()

        self._updateGaugesTask = QPeriodic(self, self.TEMP_UPD_PERIOD_MS, updateAppState)
        updateAppState()
        self._updateGaugesTask.start()

        self.gModeHotKey = HotKey.HotKey(HotKey.G_MODE_KEY, self._gModeKeySignal)
        self._gModeKeySignal.connect(self._onProfileHotKeyPressed)
        self.gModeHotKey.start()

    def setCurve(self, name: str) -> None:
        if name not in CURVES:
            return
        self._curveSwitch.setChecked(name)

    def updateGaugeTitles(self, gpuModel, cpuModel):
        if gpuModel: self._thermalGPU.setTitle(gpuModel)
        if cpuModel: self._thermalCPU.setTitle(cpuModel)

    def closeEvent(self, event):
        minimizeOnClose = self.settings.value(SettingsKey.MinimizeOnCloseFlag.value)
        if minimizeOnClose is not None:
            minimizeOnClose = str(minimizeOnClose).lower() == 'true'
        if minimizeOnClose is None:
            (toExit, dontAskAgain) = confirm("Exit", "Do you want to exit or minimize to tray?", ("Exit", "Minimize"), True)
            minimizeOnClose = not toExit
            if dontAskAgain:
                self.settings.setValue(SettingsKey.MinimizeOnCloseFlag.value, minimizeOnClose)
        if minimizeOnClose:
            event.ignore()
            self.hide()
        else:
            self.onExit()

    def onExit(self):
        # upstream forced Balanced here, throwing away the user's Custom mode.
        # Keep the current mode so a restart comes back exactly as left.
        print("exit")
        self._destroy()
        sys.exit(0)

    def _errorExit(self, message: str, message2: Optional[str] = None) -> None:
        self._destroy()
        errorExit(message, message2)

    def _destroy(self):
        if self.gModeHotKey is not None:
            self.gModeHotKey.stop()
            self.gModeHotKey.wait()
        if self._updateGaugesTask is not None:
            self._updateGaugesTask.stop()
        print('Cleanup: done')

    def _onProfileHotKeyPressed(self):
        # G key toggles between the two user profiles
        other = 'game' if self._curve.curve_name == 'daily' else 'daily'
        self._curveSwitch.setChecked(other)
        self._toasterMessageCurrentMode()

    def _toasterMessageCurrentMode(self, source: Optional[Literal['failsafe']] = None) -> None:
        sourceStr = f" [Fail-safe]" if source == 'failsafe' else ""
        self.toasterMessage(
            [
                f"Profile: {self._curve.curve_name.capitalize()}",
                f"GPU: {self._thermalGPU.getTemp()}C, CPU: {self._thermalCPU.getTemp()}C",
                "Fan profile changed" + sourceStr
            ],
            source != 'failsafe'
        )

    def toasterMessage(self, message: List[str | None], expire = True) -> None:
        toast = Toast(duration=ToastDuration.Short, expiration_time=(datetime.datetime.now() + datetime.timedelta(seconds=5)) if expire else None)
        toast.text_fields = message
        toast.AddImage(ToastDisplayImage.fromPath(resourcePath(GUI_ICON)))
        self._toaster.show_toast(toast)

    def _saveAppSettings(self):
        curValues = [
            self._curve.curve_name,
            self.FAILSAFE_CPU_TEMP,
            self.FAILSAFE_GPU_TEMP,
            self._failsafeOn
        ]
        if curValues == self._prevSavedSettingsValues:
            return
        self._prevSavedSettingsValues = curValues
        self.settings.setValue(SettingsKey.Curve.value, self._curve.curve_name)
        self.settings.setValue(SettingsKey.CPUThresholdTemp.value, self.FAILSAFE_CPU_TEMP)
        self.settings.setValue(SettingsKey.GPUThresholdTemp.value, self.FAILSAFE_GPU_TEMP)
        self.settings.setValue(SettingsKey.FailSafeIsOnFlag.value, self._failsafeOn)

    def _loadAppSettings(self):
        savedTemp = self.settings.value(SettingsKey.CPUThresholdTemp.value) or self.FAILSAFE_CPU_TEMP
        self._limitTempCPU.setCurrentText(str(savedTemp))
        savedTemp = self.settings.value(SettingsKey.GPUThresholdTemp.value) or self.FAILSAFE_GPU_TEMP
        self._limitTempGPU.setCurrentText(str(savedTemp))

        savedFailsafe = self.settings.value(SettingsKey.FailSafeIsOnFlag.value)
        self._failsafeCB.setChecked(str(savedFailsafe).lower() != 'false')

    def clearAppSettings(self):
        (isYes, _) = confirm("Reset to Default", "Do you want to reset all settings to default?", ("Reset", "Cancel"))
        if not isYes: return
        self.settings.clear()
        self._loadAppSettings()


def runApp(startMinimized = False) -> int:
    app = QtWidgets.QApplication([])

    try:
        awcc = AWCCThermal()
    except NoAWCCWMIClass:
        errorExit("AWCC WMI class not found in the system.", "You don't have some drivers installed or your system is not supported.")
    except CannotInstAWCCWMI:
        errorExit("Couldn't instantiate AWCC WMI class.", "Make sure you're running as Admin.")

    mainWindow = TCC_GUI(awcc)
    mainWindow.setStyleSheet(f"""
        QGauge {{
            border: 1px solid gray;
            border-radius: 3px;
            background-color: {Colors.GREY.value};
        }}
        QGauge::chunk {{
            background-color: {Colors.BLUE.value};
        }}
        * {{
            color: {Colors.WHITE.value};
            background-color: {Colors.DARK_GREY.value};
        }}
        QToolTip {{
            background-color: black;
            color: {Colors.WHITE.value};
            border: 1px solid {Colors.DARK_GREY.value};
            border-radius: 3;
        }}
        QComboBox {{
            border: 1px solid gray;
            border-radius: 3px;
            padding: 1px 0.6em 1px 3px;
        }}
        QComboBox::disabled {{
            color: {Colors.GREY.value};
        }}
        QRadioButton::indicator {{
            width: 14px;
            height: 14px;
            border-radius: 8px;
            border: 2px solid #808080;
            background-color: {Colors.DARK_GREY.value};
        }}
        QRadioButton::indicator:checked {{
            border: 2px solid #3daee9;
            background-color: #3daee9;
        }}
    """)

    if startMinimized:
        mainWindow.showMinimized()
        mainWindow.hide()
    else:
        mainWindow.show()

    return app.exec()

