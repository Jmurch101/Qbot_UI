"""Decode raw probe payloads and copy them into Qt-owned images."""

from __future__ import annotations

import cv2
import numpy as np
from PySide6.QtGui import QImage

from qbotui.contract import ProbeContract, ProbeStream
from qbotui.depth_shade import DepthShade


def _brighten_dark_gray(plane: np.ndarray) -> tuple[np.ndarray, str]:
    """Lift a nearly black camera frame so the picture is visible.

    A flat or already bright frame is left unchanged. Lidar rasters do not
    come through here.
    """
    peak = int(plane.max())
    if peak == 0:
        return plane, ""
    low = int(np.percentile(plane, 2))
    high = int(np.percentile(plane, 98))
    # A dim camera with some range (a floor, a line) is stretched so the
    # shapes fill the tile. A flat frame is left alone.
    if high - low >= 12 and high < 200:
        scaled = (plane.astype(np.float32) - low) * (255.0 / (high - low))
        scaled = np.clip(scaled, 0, 255).astype(np.uint8)
        return np.ascontiguousarray(scaled), f"display stretched from {low}–{high}"
    if peak < 48:
        lifted = np.clip(plane.astype(np.float32) * (200.0 / peak), 0, 255).astype(np.uint8)
        return np.ascontiguousarray(lifted), f"display brightened from peak {peak}"
    return plane, ""


class PresentedFrame:
    """One Qt image and an optional caption for the feed that produced it."""

    def __init__(self, image: QImage, detail: str = "") -> None:
        self.image = image
        self.detail = detail


_SCOPE_WINDOW_S = 10.0
_SCOPE_COLORS_BGR = (
    (255, 210, 70),
    (50, 150, 255),
    (110, 220, 90),
    (160, 90, 255),
)


class FrameCodec:
    """Image, lidar, scope, and binary decoding for the probe contract."""

    CANVAS = 400
    PIXELS_PER_METER = 50
    OFFSET = 200
    LIDAR_ROWS = 210
    LIDAR_BYTES = 1680

    def __init__(self, depth_shade: DepthShade | None = None) -> None:
        self._depth_shade = depth_shade if depth_shade is not None else DepthShade()
        self._scope_history: dict[str, list[tuple[float, np.ndarray]]] = {}

    def reset(self) -> None:
        """Drop rolling scope traces when the lab changes."""
        self._scope_history.clear()

    def decode_image(
        self,
        payload: bytes,
        height: int,
        width: int,
        channels: int,
    ) -> np.ndarray:
        expected = height * width * channels
        if channels not in (1, 3) or len(payload) != expected:
            raise ValueError("image payload is not the contracted byte count")
        image = np.frombuffer(payload, dtype=np.uint8).reshape((height, width, channels)).copy()
        if channels == 3:
            return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        return image

    def decode_lidar(self, payload: bytes, rows: int | None = None) -> np.ndarray:
        expected_rows = rows if rows is not None else self.LIDAR_ROWS
        expected_bytes = expected_rows * 2 * 4
        if len(payload) != expected_bytes:
            raise ValueError(f"lidar payload is not {expected_bytes} bytes")
        points = np.frombuffer(payload, dtype=np.dtype("<f4")).reshape((expected_rows, 2))
        if not points.flags["C_CONTIGUOUS"]:
            points = np.ascontiguousarray(points)
        return points.copy()

    def raster_lidar(self, points: np.ndarray) -> np.ndarray:
        cloud = np.asarray(points, dtype=np.float64)
        if cloud.ndim != 2 or cloud.shape[1] != 2:
            raise ValueError("lidar points must be (N, 2)")
        canvas = np.zeros((self.CANVAS, self.CANVAS), dtype=np.uint8)
        distance = cloud[:, 0]
        angle = cloud[:, 1]
        row = np.clip(
            self.OFFSET - self.PIXELS_PER_METER * distance * np.cos(angle),
            0,
            self.CANVAS - 1,
        ).astype(np.int32)
        col = np.clip(
            self.OFFSET - self.PIXELS_PER_METER * distance * np.sin(angle),
            0,
            self.CANVAS - 1,
        ).astype(np.int32)
        canvas[row, col] = 255
        return canvas

    def raster_polar(self, points: np.ndarray, color_rgb: tuple[int, int, int]) -> np.ndarray:
        """Top-down polar plot: 400 px frame, 50 px per meter, forward is up.

        Matches the object-detection observer (frameSize 400, pixelsPerMeter 50).
        Returns RGB. Zero-length returns stay off the chart so the rings remain visible.
        """
        cloud = self._as_cloud(points)
        canvas = self._polar_canvas()
        self._stamp_points(canvas, cloud[:, 0], cloud[:, 1], color_rgb)
        return cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)

    def lidar_plausible(self, points: np.ndarray) -> bool:
        """True when a plotting packet looks like ranges and angles, not a torn frame."""
        cloud = np.asarray(points, dtype=np.float64)
        if cloud.ndim != 2 or cloud.shape[1] != 2 or cloud.shape[0] < 20:
            return False
        distance = cloud[:, 0]
        angle = cloud[:, 1]
        finite = np.isfinite(distance) & np.isfinite(angle)
        usable = finite & (distance > 0.05) & (distance < 12.0) & (np.abs(angle) < 7.0)
        if int(usable.sum()) < 20 or float(usable.mean()) < 0.45:
            return False
        median = float(np.median(distance[usable]))
        return 0.05 <= median <= 8.0

    def present_obstacle_plot(self, points: np.ndarray) -> PresentedFrame:
        """Focus sector plus the 1 m safety arc from QBPRanging.detect_obstacle.

        The lab script leaves rangesP and anglesP empty, so the Plotting
        window is drawn from the raw scan that does arrive. The first 205
        samples are the front half, and the first 102 of those are the
        focus region the template plots.
        """
        cloud = self._as_cloud(points)
        front = cloud[: min(205, cloud.shape[0])]
        count = min(102, front.shape[0])
        measured = front[:count]
        safety_range = np.full(count, 1.0, dtype=np.float64)
        safety_angle = measured[:, 1]
        canvas = self._polar_canvas()
        self._stamp_arc(canvas, safety_range, safety_angle, (80, 220, 255))
        self._stamp_points(canvas, measured[:, 0], measured[:, 1], (255, 176, 48))
        detail = f"focus {count} pts · safety arc 1.0 m"
        return PresentedFrame(self.qimage_from_rgb(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)), detail)

    def _as_cloud(self, points: np.ndarray) -> np.ndarray:
        cloud = np.asarray(points, dtype=np.float64)
        if cloud.ndim != 2 or cloud.shape[1] != 2:
            raise ValueError("lidar points must be (N, 2)")
        return cloud

    def _polar_canvas(self) -> np.ndarray:
        """BGR chart with range rings. Forward is up. 50 px per meter."""
        canvas = np.zeros((self.CANVAS, self.CANVAS, 3), dtype=np.uint8)
        canvas[:] = (28, 16, 6)
        center = (self.OFFSET, self.OFFSET)
        ring = (90, 70, 40)
        for meters in (1, 2, 3, 4):
            radius = self.PIXELS_PER_METER * meters
            if radius < self.CANVAS:
                cv2.circle(canvas, center, radius, ring, 1, lineType=cv2.LINE_AA)
        cv2.line(canvas, center, (self.OFFSET, 16), ring, 1, lineType=cv2.LINE_AA)
        cv2.circle(canvas, center, 4, (255, 180, 80), -1, lineType=cv2.LINE_AA)
        return canvas

    def _polar_pixels(self, distance: np.ndarray, angle: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        valid = np.isfinite(distance) & np.isfinite(angle) & (distance > 0.05)
        row = np.clip(
            self.OFFSET - self.PIXELS_PER_METER * distance * np.cos(angle),
            0,
            self.CANVAS - 1,
        ).astype(np.int32)
        col = np.clip(
            self.OFFSET - self.PIXELS_PER_METER * distance * np.sin(angle),
            0,
            self.CANVAS - 1,
        ).astype(np.int32)
        return col, row, valid

    def _stamp_points(
        self,
        canvas: np.ndarray,
        distance: np.ndarray,
        angle: np.ndarray,
        color_rgb: tuple[int, int, int],
    ) -> None:
        col, row, valid = self._polar_pixels(distance, angle)
        bgr = (int(color_rgb[2]), int(color_rgb[1]), int(color_rgb[0]))
        for y, x in zip(row[valid], col[valid]):
            cv2.circle(canvas, (int(x), int(y)), 3, bgr, -1, lineType=cv2.LINE_AA)

    def _stamp_arc(
        self,
        canvas: np.ndarray,
        distance: np.ndarray,
        angle: np.ndarray,
        color_rgb: tuple[int, int, int],
    ) -> None:
        col, row, valid = self._polar_pixels(distance, angle)
        if int(valid.sum()) < 2:
            return
        order = np.argsort(np.asarray(angle, dtype=np.float64)[valid])
        pts = np.column_stack((col[valid][order], row[valid][order])).astype(np.int32)
        bgr = (int(color_rgb[2]), int(color_rgb[1]), int(color_rgb[0]))
        cv2.polylines(canvas, [pts], False, bgr, 2, cv2.LINE_AA)

    def qimage_from_gray(self, image: np.ndarray) -> QImage:
        plane = np.ascontiguousarray(image, dtype=np.uint8)
        if plane.ndim == 3 and plane.shape[2] == 1:
            plane = plane.reshape(plane.shape[0], plane.shape[1])
        if plane.ndim != 2:
            raise ValueError("grayscale image must have one channel")
        return self._owned_qimage(plane, QImage.Format.Format_Grayscale8, channels=1)

    def qimage_from_rgb(self, image: np.ndarray) -> QImage:
        plane = np.ascontiguousarray(image, dtype=np.uint8)
        if plane.ndim != 3 or plane.shape[2] != 3:
            raise ValueError("RGB image must have three channels")
        return self._owned_qimage(plane, QImage.Format.Format_RGB888, channels=3)

    def present(self, stream: ProbeStream, payload: bytes) -> PresentedFrame:
        if len(payload) != stream.byte_count:
            raise ValueError("payload is not one full frame")
        if stream.kind == "lidar":
            rows = stream.shape[0]
            points = self.decode_lidar(payload, rows=rows)
            color = (255, 176, 48) if stream.label == "Plotting" else (190, 230, 255)
            raster = self.raster_polar(points, color)
            returns = int(np.count_nonzero(points[:, 0] > 0.05))
            detail = f"{returns} returns" if returns else "no lidar returns yet"
            return PresentedFrame(self.qimage_from_rgb(raster), detail)
        if stream.kind == "scope":
            return self._present_scope(stream, payload)
        height, width, channels = stream.shape
        decoded = self.decode_image(payload, height, width, channels)
        if stream.kind == "binary":
            return self._present_binary(decoded)
        if channels == 3:
            detail = ""
            if int(decoded.max()) == 0:
                detail = "frame is empty, camera still starting"
            return PresentedFrame(self.qimage_from_rgb(decoded), detail)
        if stream.kind == "depth" or stream.port == ProbeContract.DEPTH.port:
            shaded = self._depth_shade.shade(decoded)
            detail = shaded.detail
            if "every pixel is 0" in detail:
                detail = f"{detail}. Camera still starting"
            return PresentedFrame(self.qimage_from_rgb(shaded.image), detail)
        plane = decoded.reshape(decoded.shape[0], decoded.shape[1])
        plane, detail = _brighten_dark_gray(plane)
        if not detail and int(plane.max()) == 0:
            detail = "frame is empty, camera still starting"
        return PresentedFrame(self.qimage_from_gray(plane), detail)

    def binary_plausible(self, plane: np.ndarray) -> bool:
        """A line mask is a few levels, not a grayscale camera frame."""
        flat = np.asarray(plane).reshape(-1)
        if flat.size == 0 or int(flat.max()) == 0:
            return False
        return int(np.unique(flat).size) <= 8

    def present_line_binary(self, raw: np.ndarray) -> PresentedFrame:
        """White-on-black line from the downward raw frame.

        line_following.py leaves ``binary = None``, so the binary display
        is never sent. The dark tape is the line; pixels well below the
        bright floor are marked white.
        """
        plane = np.asarray(raw, dtype=np.uint8)
        if plane.ndim == 3 and plane.shape[2] == 1:
            plane = plane.reshape(plane.shape[0], plane.shape[1])
        if plane.ndim != 2:
            raise ValueError("downward image must be grayscale")
        if int(plane.max()) == 0:
            return PresentedFrame(self.qimage_from_gray(plane), "binary frame is empty")
        floor = float(np.percentile(plane, 75))
        cutoff = floor * 0.55
        mask = np.where(plane.astype(np.float32) <= cutoff, 255, 0).astype(np.uint8)
        return PresentedFrame(
            self.qimage_from_gray(np.ascontiguousarray(mask)),
            "binary from raw · white is the line",
        )

    def _present_binary(self, decoded: np.ndarray) -> PresentedFrame:
        """Downward binary is a short 50×320 mask, often 0/1. Stretch it to a visible strip."""
        plane = decoded.reshape(decoded.shape[0], decoded.shape[1])
        if int(plane.max()) == 0:
            return PresentedFrame(
                self.qimage_from_gray(plane),
                "binary frame is empty",
            )
        mask = np.where(plane > 0, 255, 0).astype(np.uint8)
        if mask.shape[0] < 160:
            factor = int(np.ceil(200 / mask.shape[0]))
            mask = np.repeat(mask, factor, axis=0)
        return PresentedFrame(
            self.qimage_from_gray(np.ascontiguousarray(mask)),
            "binary line · white is the line",
        )

    def _present_scope(self, stream: ProbeStream, payload: bytes) -> PresentedFrame:
        count = stream.shape[0]
        values = np.frombuffer(payload, dtype="<f8")
        if values.size != count:
            raise ValueError("scope payload is not timestamp plus signals")
        time_s = float(values[0])
        signals = np.array(values[1:], dtype=np.float64, copy=True)
        history = self._push_scope(stream.label, time_s, signals)
        names = stream.signals or tuple(f"signal {index + 1}" for index in range(signals.size))
        chart = self._draw_scope(names, history)
        latest = "  ".join(
            f"{name} {signals[index]:.2f}" for index, name in enumerate(names) if index < signals.size
        )
        return PresentedFrame(self.qimage_from_rgb(chart), f"t {time_s:.2f}s  {latest}")

    def _push_scope(
        self,
        key: str,
        time_s: float,
        signals: np.ndarray,
    ) -> list[tuple[float, np.ndarray]]:
        history = self._scope_history.setdefault(key, [])
        if history and time_s + 0.05 < history[-1][0]:
            history.clear()
        history.append((time_s, signals))
        newest = history[-1][0]
        cutoff = newest - _SCOPE_WINDOW_S
        while len(history) > 1 and history[0][0] < cutoff:
            history.pop(0)
        if len(history) > 900:
            del history[: len(history) - 900]
        return history

    def _draw_scope(
        self,
        names: tuple[str, ...],
        history: list[tuple[float, np.ndarray]],
    ) -> np.ndarray:
        width, height = 720, 360
        image = np.zeros((height, width, 3), dtype=np.uint8)
        image[:] = (26, 14, 6)
        left, top, right, bottom = 58, 36, width - 16, height - 28
        plot_w = right - left
        plot_h = bottom - top
        stacked = np.vstack([sample for _, sample in history])
        low = float(np.min(stacked))
        high = float(np.max(stacked))
        if high - low < 1e-6:
            low -= 1.0
            high += 1.0
        else:
            pad = (high - low) * 0.12
            low -= pad
            high += pad
        span = high - low
        newest = history[-1][0]
        start = newest - _SCOPE_WINDOW_S
        cv2.rectangle(image, (left, top), (right, bottom), (70, 55, 30), 1)
        for tick in range(5):
            y = top + int(plot_h * tick / 4)
            cv2.line(image, (left, y), (right, y), (48, 36, 22), 1)
            value = high - span * tick / 4
            cv2.putText(
                image,
                f"{value:.1f}",
                (4, y + 4),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.38,
                (180, 170, 150),
                1,
                cv2.LINE_AA,
            )
        if low < 0 < high:
            zero_y = top + int((high - 0.0) / span * plot_h)
            cv2.line(image, (left, zero_y), (right, zero_y), (90, 80, 50), 1)
        channels = stacked.shape[1]
        for index in range(channels):
            color = _SCOPE_COLORS_BGR[index % len(_SCOPE_COLORS_BGR)]
            points: list[list[int]] = []
            for time_s, sample in history:
                x = left + int((time_s - start) / _SCOPE_WINDOW_S * plot_w)
                x = min(max(x, left), right)
                y = top + int((high - float(sample[index])) / span * plot_h)
                y = min(max(y, top), bottom)
                points.append([x, y])
            if len(points) == 1:
                cv2.circle(image, (points[0][0], points[0][1]), 4, color, -1, lineType=cv2.LINE_AA)
            else:
                cv2.polylines(
                    image,
                    [np.asarray(points, dtype=np.int32)],
                    False,
                    color,
                    2,
                    cv2.LINE_AA,
                )
            legend_x = left + index * 150
            cv2.rectangle(image, (legend_x, 12), (legend_x + 14, 24), color, -1)
            label = names[index] if index < len(names) else f"signal {index + 1}"
            cv2.putText(
                image,
                label,
                (legend_x + 18, 23),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.42,
                (220, 220, 220),
                1,
                cv2.LINE_AA,
            )
        return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)

    def frame_to_qimage(self, stream: ProbeStream, payload: bytes) -> QImage:
        return self.present(stream, payload).image

    def _owned_qimage(self, plane: np.ndarray, fmt: QImage.Format, channels: int) -> QImage:
        contiguous = np.ascontiguousarray(plane, dtype=np.uint8)
        if channels == 1:
            height, width = contiguous.shape[:2]
        else:
            height, width = contiguous.shape[:2]
        qimage = QImage(width, height, fmt)
        if qimage.isNull():
            raise ValueError("Qt did not allocate the image")
        source = np.ascontiguousarray(contiguous, dtype=np.uint8)
        raw = source.reshape(height, width * channels).tobytes()
        target = qimage.bits()
        row_bytes = width * channels
        stride = qimage.bytesPerLine()
        if stride == row_bytes:
            target[: height * row_bytes] = raw
        else:
            for row in range(height):
                dest = row * stride
                src = row * row_bytes
                target[dest : dest + row_bytes] = raw[src : src + row_bytes]
        del target
        return qimage
