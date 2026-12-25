"""Обработка сигнала сонара. Ни звука, ни сети: на входе отсчёты микрофона, на выходе «что и на каком расстоянии движется».

Тон это повторяющийся линейный свип 17-20,5 кГц длиной 32 мс, сложенный из гармоник 31,25 Гц: на стыках нет щелчков,
вне полосы нет энергии. Один период на приёме делится на тот же период на передаче, получается отклик комнаты по расстоянию.
Неподвижная комната каждый раз одинаковая, поэтому из отклика вычитается его медленное среднее, остаётся только движение.
"""
import numpy as np

RATE, N, SOUND = 48000, 1536, 343.0
LOW, HIGH = 17000, 20500
CELLS = 512                                   # точек по расстоянию на один период
STEP = SOUND * N / RATE / 2 / CELLS           # метров на точку, около 1 см
FPS = RATE / N                                # 31,25 замера в секунду
NEAR, FAR = 0.25, 4.5                         # ближе мешает сам динамик, дальше эхо комнаты от прошлого свипа
WARMUP = int(2 * FPS)
THRESHOLD = 13.0                              # дБ над обычным шумом этой же точки


def band(low=LOW, high=HIGH):
    return np.arange(int(np.ceil(low * N / RATE)), int(high * N / RATE) + 1)


def chirp(level, low=LOW, high=HIGH):
    """Один период, int16. level: доля полной шкалы, пик."""
    k = band(low, high)
    i = np.arange(len(k))
    spec = np.zeros(N // 2 + 1, complex)
    spec[k] = np.exp(-1j * np.pi * i * i / len(k))
    x = np.fft.irfft(spec)
    return np.round(x / np.abs(x).max() * level * 32767).astype(np.int16)


class Sonar:
    def __init__(self, low=LOW, high=HIGH):
        self.k = band(low, high)
        ref = np.fft.rfft(chirp(1.0, low, high) / 32768.0)[self.k]
        self.filter = np.hanning(len(self.k) + 2)[1:-1] / ref
        self.lo, self.hi = int(NEAR / STEP), int(FAR / STEP)
        self.reset()

    def reset(self):
        self.count, self.early = 0, []
        self.zero = self.back = self.floor = self.smooth = None
        self.seen = 0

    def profile(self, frame):
        spec = np.zeros(CELLS, complex)
        spec[:len(self.k)] = np.fft.rfft(frame)[self.k] * self.filter
        return np.fft.ifft(spec)

    def push(self, frame):
        """frame: N отсчётов float -1..1. Возвращает None во время настройки, иначе словарь."""
        p = self.profile(frame)
        self.count += 1
        if self.zero is None:
            self.early.append(p)
            if len(self.early) == WARMUP:
                self._calibrate()
            return None
        p = np.roll(p, -self.zero)
        diff = np.abs(p - self.back) ** 2 + 1e-20
        self.back += (p - self.back) / FPS                     # среднее примерно за секунду
        self.smooth += (diff - self.smooth) * 0.4
        db = 10 * np.log10(self.smooth)
        # Порог у каждой точки свой: медленно следим за нижней десятой частью её значений.
        self.floor += np.where(db > self.floor, 0.002, -0.018)
        snr = db - self.floor - self.margin
        direct = int(np.argmax(np.abs(self.back)))
        if min(direct, CELLS - direct) > 4:                    # звуковая карта сбилась, ноль уехал
            self.reset()
            return None
        zone = snr[self.lo:self.hi]
        top = float(zone.max())
        hit = None
        if top > THRESHOLD:
            # Тело отражает и напрямую, и через стены. Прямой путь самый короткий, поэтому берём ближний сильный пик.
            ok = zone > max(THRESHOLD, top - 8)
            first = int(np.argmax(ok))
            stop = first + int(np.argmin(ok[first:])) if not ok[first:].all() else len(ok)
            hit = (self.lo + first + int(np.argmax(zone[first:max(stop, first + 1)]))) * STEP
        self.seen = self.seen + 1 if hit is not None else 0
        return {"snr": zone, "top": top, "range": hit if self.seen >= 3 else None}

    def _calibrate(self):
        a = np.array(self.early)
        mean = a.mean(0)
        self.zero = int(np.argmax(np.abs(mean)))
        a = np.roll(a, -self.zero, axis=1)
        self.back = a.mean(0)
        self.contrast = 20 * np.log10(np.abs(self.back[0]) / (np.median(np.abs(a - self.back)) + 1e-12))
        # Тот же расчёт, что и в работе, чтобы шум считался одинаково.
        back, smooth, seen = a[0].copy(), np.full(CELLS, 1e-20), []
        for p in a:
            d = np.abs(p - back) ** 2 + 1e-20
            back += (p - back) / FPS
            smooth += (d - smooth) * 0.4
            seen.append(10 * np.log10(smooth))
        seen = np.array(seen[len(seen) // 3:])
        self.floor = np.quantile(seen, 0.1, axis=0)
        self.margin = float(np.median(np.median(seen, axis=0) - self.floor))
        self.smooth, self.early = smooth, []


def frames(raw, channels, pick):
    """Байты s16le в один канал float."""
    return np.frombuffer(raw, "<i2").reshape(-1, channels)[:, pick] / 32768.0
