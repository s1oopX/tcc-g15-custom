from typing import Optional, NewType, Union
from Backend.AWCCWmiWrapper import AWCCWmiWrapper
from wmi import WMI # type: ignore

class NoAWCCWMIClass(Exception):
    def __init__(self) -> None:
        super().__init__("AWCC WMI class not found in the system")

class CannotInstAWCCWMI(Exception):
    def __init__(self) -> None:
        super().__init__("Couldn't instantiate AWCC WMI class")


# mode name -> wire value (from WMI-AWCC-doc.md, verified on G15 5510)
MODE_BY_NAME = {
    'Custom':    AWCCWmiWrapper.ThermalMode.Custom,
    'Quiet':     AWCCWmiWrapper.ThermalMode.Quiet,
    'Balanced':  AWCCWmiWrapper.ThermalMode.Balanced,
    'Performance': AWCCWmiWrapper.ThermalMode.Performance,
    'FullSpeed': AWCCWmiWrapper.ThermalMode.FullSpeed,
    'G_Mode':    AWCCWmiWrapper.ThermalMode.G_Mode,
}


class AWCCThermal:
    Mode = MODE_BY_NAME
    CPUFanIdx = 0
    GPUFanIdx = 1

    def __init__(self, awcc: Optional[AWCCWmiWrapper] = None) -> None:
        if awcc is None:
            try:
                awccClass = WMI(namespace="root\\WMI").AWCCWmiMethodFunction
            except Exception as ex:
                print(ex)
                raise NoAWCCWMIClass()
            try:
                awcc = AWCCWmiWrapper(awccClass()[0])
            except Exception as ex:
                print(ex)
                raise CannotInstAWCCWMI()
        self._awcc = awcc
        self._fanIdsAndRelatedSensorsIds = self._awcc.GetFanIdsAndRelatedSensorsIds()
        self._fanIds = [id for id, _ in self._fanIdsAndRelatedSensorsIds]
        self._sensorIds = [id for _, ids in self._fanIdsAndRelatedSensorsIds for id in ids]

    # ---- raw access (used by the curve controller) ----
    def raw(self) -> AWCCWmiWrapper:
        return self._awcc

    def getAllTemp(self) -> list[Optional[int]]:
        return [self._awcc.GetSensorTemperature(sensorId) for sensorId in self._sensorIds]

    def getAllFanRPM(self) -> list[Optional[int]]:
        return [self._awcc.GetFanRPM(fanId) for fanId in self._fanIds]

    def setAllFanSpeed(self, speed: int) -> bool:
        res = True
        for fanId in self._fanIds:
            if not self._awcc.SetAddonSpeedPercent(fanId, speed):
                res = False
        return res

    def getFanRelatedTemp(self, fanIdx: int) -> Optional[int]:
        if fanIdx >= len(self._fanIdsAndRelatedSensorsIds):
            return None
        return self._awcc.GetSensorTemperature(self._fanIdsAndRelatedSensorsIds[fanIdx][1][0])

    def getFanRPM(self, fanIdx: int) -> Optional[int]:
        if fanIdx >= len(self._fanIdsAndRelatedSensorsIds):
            return None
        return self._awcc.GetFanRPM(self._fanIdsAndRelatedSensorsIds[fanIdx][0])

    def setFanSpeed(self, fanIdOrIdx: Union[int, str], speed: int) -> bool:
        """Accepts either a list index (upstream) or a raw fan id (custom)."""
        if isinstance(fanIdOrIdx, int) and fanIdOrIdx in self._fanIds:
            return self._awcc.SetAddonSpeedPercent(fanIdOrIdx, speed)
        if fanIdOrIdx >= len(self._fanIdsAndRelatedSensorsIds):
            return False
        return self._awcc.SetAddonSpeedPercent(self._fanIdsAndRelatedSensorsIds[fanIdOrIdx][0], speed)

    def setMode(self, mode) -> bool:
        """Accepts a mode name string ('Balanced', 'G_Mode', 'Custom') or int."""
        if isinstance(mode, str):
            mode = MODE_BY_NAME.get(mode)
            if mode is None:
                return False
        return self._awcc.ApplyThermalMode(mode)
