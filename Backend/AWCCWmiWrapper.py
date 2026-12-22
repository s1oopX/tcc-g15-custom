"""AWCC thermal backend with fan-curve support for Dell G15 5510 (i7-10870H).

Extends the upstream tcc-g15 wrapper with:
  * correct mode encoding  ((mode & 0xFF) << 8) | 1   -- verified on this unit
  * fan curves (upstream only supports fixed percent)
  * per-unit fan ids discovered at runtime instead of hardcoded 50/51

Fan IDs on this machine (scanned via GetFanSensors): CPU fan = 50, GPU fan = 51
Sensor IDs: CPU = 1, GPU = 6
"""
import os
import time
import subprocess
from typing import Optional, Sequence, Tuple
from wmi import _wmi_object  # type: ignore


_DEBUG_LOG = os.environ.get('TCC_DEBUG_LOG')


def _dbg(msg: str) -> None:
    """Append a controller decision to TCC_DEBUG_LOG when that env var is set."""
    if not _DEBUG_LOG:
        return
    try:
        with open(_DEBUG_LOG, 'a', encoding='utf-8') as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    except Exception:
        pass


def read_nv_gpu_temp() -> Optional[int]:
    """Real GPU core temperature via nvidia-smi.

    The AWCC EC on the G15 5510 does not expose the dGPU die (sensor 6 reads
    ~20C regardless of load), so the GPU loop must come from NVML instead.
    """
    try:
        out = subprocess.run(
            ['nvidia-smi', '--query-gpu=temperature.gpu', '--format=csv,noheader,nounits'],
            capture_output=True, text=True, timeout=2, creationflags=0x08000000,
        ).stdout.strip().splitlines()
        return int(out[0])
    except Exception:
        return None


class AWCCWmiWrapper:
    SENSOR_ID_FIRST = 0x01
    SENSOR_ID_LAST = 0x30
    FAN_ID_FIRST = 0x31
    FAN_ID_LAST = 0x63

    class ThermalMode:
        Custom = 0
        Quiet = 150
        Balanced = 151
        Performance = 152
        FullSpeed = 153
        USTT_Balanced = 160
        G_Mode = 171

    _balancedModePatch = None
    _USTT_Balanced = 0xA0

    def __init__(self, awcc: _wmi_object) -> None:
        self._awcc = awcc

    # ---------- reads ----------
    def GetSensorTemperature(self, sensorId: int) -> Optional[int]:
        if not (self.SENSOR_ID_FIRST <= sensorId <= self.SENSOR_ID_LAST):
            return None
        return self._call('Thermal_Information', ((sensorId & 0xFF) << 8) | 4)

    def GetFanRPM(self, fanId: int) -> Optional[int]:
        if not (self.FAN_ID_FIRST <= fanId <= self.FAN_ID_LAST):
            return None
        return self._call('Thermal_Information', ((fanId & 0xFF) << 8) | 5)

    def GetFanRPMPercent(self, fanId: int) -> Optional[int]:
        if not (self.FAN_ID_FIRST <= fanId <= self.FAN_ID_LAST):
            return None
        return self._call('Thermal_Information', ((fanId & 0xFF) << 8) | 6)

    def GetFanRelatedSensorsCountById(self, fanId: int) -> Optional[int]:
        if not (self.FAN_ID_FIRST <= fanId <= self.FAN_ID_LAST):
            return None
        return self._call('GetFanSensors', ((fanId & 0xFF) << 8) | 1)

    def GetFanRelatdSensorsById(self, fanId: int, sensorIndex: int) -> Optional[int]:
        if not (self.FAN_ID_FIRST <= fanId <= self.FAN_ID_LAST):
            return None
        return self._call('GetFanSensors', ((sensorIndex & 0xFF) << 16) | ((fanId & 0xFF) << 8) | 2)

    def GetFanIdsAndRelatedSensorsCount(self) -> list[Tuple[int, int]]:
        res: list[Tuple[int, int]] = []
        for idx in range(self.FAN_ID_FIRST, self.FAN_ID_LAST + 1):
            count = self.GetFanRelatedSensorsCountById(idx)
            if count is not None and count > 0:
                res.append((idx, count))
        return res

    def GetFanIdsAndRelatedSensorsIds(self) -> list[Tuple[int, Tuple[int, ...]]]:
        return [
            (
                fanId,
                tuple(
                    sid for sid in (
                        self.GetFanRelatdSensorsById(fanId, i) for i in range(sensorCount)
                    ) if sid is not None
                ),
            )
            for fanId, sensorCount in self.GetFanIdsAndRelatedSensorsCount()
        ]

    # ---------- writes ----------
    def ApplyThermalMode(self, mode: int) -> bool:
        """mode: int ThermalMode value.  Correct encoding: (mode << 8) | 1"""
        value = mode
        if mode == self.ThermalMode.Balanced:
            if self._balancedModePatch is None:
                self._balancedModePatch = self._USTT_Balanced if self._Thermal_Control(self._USTT_Balanced) else False
            if isinstance(self._balancedModePatch, int):
                value = self._balancedModePatch
        return self._Thermal_Control(value)

    def SetAddonSpeedPercent(self, fanId: int, speed: int) -> bool:
        if not (self.FAN_ID_FIRST <= fanId <= self.FAN_ID_LAST):
            return False
        if speed > 0xFF:
            speed = 0xFF
        return self._call('Thermal_Control', ((speed & 0xFF) << 16) | ((fanId & 0xFF) << 8) | 2) == 0

    def _Thermal_Control(self, arg: int) -> bool:
        # upstream: ((arg & 0xFF) << 8) | 1  -- this is the correct wire encoding
        return self._call('Thermal_Control', ((arg & 0xFF) << 8) | 1) == 0

    def _call(self, method: str, arg: int) -> Optional[int]:
        if not hasattr(self._awcc, method) or not callable(getattr(self._awcc, method)):
            return None
        val: int = getattr(self._awcc, method)(arg)[0]
        if not isinstance(val, int) or val == -1 or val == 0xFFFFFFFF:
            return None
        return val


def interp(temp: int, points: Sequence[Tuple[int, int]]) -> int:
    """Piecewise-linear fan curve.  points must be sorted ascending by temp."""
    if temp <= points[0][0]:
        return points[0][1]
    for i in range(1, len(points)):
        if temp <= points[i][0]:
            (t0, p0), (t1, p1) = points[i - 1], points[i]
            if t1 == t0:
                return p1
            return int(round(p0 + (p1 - p0) * (temp - t0) / (t1 - t0)))
    return points[-1][1]


# ------------------------------------------------------------------
# Curves tuned for i7-10870H in a Dell G15 5510.
# The 10870H starts power-limiting around 75C on this chassis, so the
# curve ramps early to keep the package below that line.
# ------------------------------------------------------------------
CURVES = {
    # quiet: fan stays off below 55C, gentle ramp, 100% only at 95C
    'daily': {
        'cpu': [(50, 0), (58, 15), (65, 25), (72, 40), (80, 60), (90, 100)],
        'gpu': [(45, 0), (55, 20), (65, 35), (75, 55), (85, 100)],
    },
    # game: preload 30% so the first frames don't start on a hot chip
    'game': {
        'cpu': [(50, 30), (60, 45), (70, 55), (80, 75), (88, 100)],
        'gpu': [(50, 30), (60, 45), (70, 60), (80, 80), (88, 100)],
    },
}

DEFAULT_THRESHOLD_CPU = 75   # 10870H begins to throttle here, not 95
DEFAULT_THRESHOLD_GPU = 90


class FanCurveController:
    """Drives both fans from live temperatures using a named curve.

    The EC temperature readings on this unit are noisy at idle (they can jump
    15-20C between one-second polls).  Feeding those straight into the curve
    makes the fans surge and stop.  Temperatures are therefore smoothed with
    an asymmetric EMA (fast to react to heat, slow to spin down), and the fan
    duty is only rewritten when the target moves by at least MIN_WRITE_DELTA.
    """

    ALPHA_UP = 0.45      # quick response when the chip gets hotter
    ALPHA_DOWN = 0.12    # slow release when it cools, avoids audible pulsing
    MIN_WRITE_DELTA = 7  # percentage points; suppresses 19<->25 ping-pong at idle

    def __init__(self, awcc: AWCCWmiWrapper, cpu_fan: int, gpu_fan: int,
                 cpu_sensor: int, gpu_sensor: int, curve_name: str = 'daily') -> None:
        self.awcc = awcc
        self.cpu_fan = cpu_fan
        self.gpu_fan = gpu_fan
        self.cpu_sensor = cpu_sensor
        self.gpu_sensor = gpu_sensor
        self.curve_name = curve_name
        self.last_cpu_pct = -1
        self.last_gpu_pct = -1
        self._cpu_smoothed: Optional[float] = None
        self._gpu_smoothed: Optional[float] = None

    def set_curve(self, name: str) -> None:
        if name in CURVES and name != self.curve_name:
            self.curve_name = name
            self.reset()

    def reset(self) -> None:
        """Forget smoothed values and force the next apply() to write both fans."""
        self.last_cpu_pct = -1
        self.last_gpu_pct = -1
        self._cpu_smoothed = None
        self._gpu_smoothed = None

    def read_cpu_temp(self) -> Optional[int]:
        return self.awcc.GetSensorTemperature(self.cpu_sensor)

    def read_gpu_temp(self) -> Optional[int]:
        return self.awcc.GetSensorTemperature(self.gpu_sensor)

    def _smooth(self, prev: Optional[float], raw: int) -> float:
        if prev is None:
            return float(raw)
        alpha = self.ALPHA_UP if raw > prev else self.ALPHA_DOWN
        return prev + alpha * (raw - prev)

    def _should_write(self, target: int, last: int) -> bool:
        if last < 0:
            return True
        if target == 0 and last != 0:
            return True
        if target == 100 and last != 100:
            return True
        return abs(target - last) >= self.MIN_WRITE_DELTA

    def apply(self, cpu_temp: Optional[int], gpu_temp: Optional[int],
              min_delta: Optional[int] = None) -> Tuple[Optional[int], Optional[int]]:
        """Apply curve to both fans using smoothed temperatures."""
        curve = CURVES[self.curve_name]
        if cpu_temp is not None:
            self._cpu_smoothed = self._smooth(self._cpu_smoothed, cpu_temp)
            target = interp(int(round(self._cpu_smoothed)), curve['cpu'])
            _dbg(f"CPU raw={cpu_temp} smooth={self._cpu_smoothed:.1f} target={target} last={self.last_cpu_pct}")
            if self._should_write(target, self.last_cpu_pct):
                ok = self.awcc.SetAddonSpeedPercent(self.cpu_fan, target)
                _dbg(f"  CPU write fan{self.cpu_fan}={target} -> {'ok' if ok else 'FAIL'}")
                if ok:
                    self.last_cpu_pct = target
        if gpu_temp is not None:
            self._gpu_smoothed = self._smooth(self._gpu_smoothed, gpu_temp)
            target = interp(int(round(self._gpu_smoothed)), curve['gpu'])
            _dbg(f"GPU raw={gpu_temp} smooth={self._gpu_smoothed:.1f} target={target} last={self.last_gpu_pct}")
            if self._should_write(target, self.last_gpu_pct):
                ok = self.awcc.SetAddonSpeedPercent(self.gpu_fan, target)
                _dbg(f"  GPU write fan{self.gpu_fan}={target} -> {'ok' if ok else 'FAIL'}")
                if ok:
                    self.last_gpu_pct = target
        return self.last_cpu_pct, self.last_gpu_pct
