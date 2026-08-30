"""Image preprocessing utilities for OCR quality improvement."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from ..config import settings


class ImagePreprocessor:
    """Grayscale conversion, denoise, adaptive thresholding and de-skew."""

    def to_grayscale(self, image: Image.Image) -> Image.Image:
        return image.convert("L")

    def denoise(self, image: Image.Image) -> Image.Image:
        return image.filter(ImageFilter.MedianFilter(size=3))

    def otsu_threshold(self, image: Image.Image) -> Image.Image:
        histogram = image.histogram()
        total = sum(histogram) or 1
        sum_total = sum(i * histogram[i] for i in range(256))
        sum_background = 0.0
        weight_background = 0.0
        max_variance = -1.0
        threshold = 127
        for t in range(256):
            weight_background += histogram[t]
            if weight_background == 0:
                continue
            weight_foreground = total - weight_background
            if weight_foreground == 0:
                break
            sum_background += t * histogram[t]
            mean_background = sum_background / weight_background
            mean_foreground = (sum_total - sum_background) / weight_foreground
            between = (
                weight_background
                * weight_foreground
                * (mean_background - mean_foreground) ** 2
            )
            if between > max_variance:
                max_variance = between
                threshold = t
        return image.point(lambda p: 255 if p > threshold else 0)

    def deskew(self, image: Image.Image) -> Image.Image:
        gray = self.to_grayscale(image)
        estimate = self._downscale(gray, max_width=800)
        best_angle = 0.0
        best_score = -1.0
        for angle in range(-6, 7):
            a = float(angle)
            rotated = estimate.rotate(a, expand=True, resample=Image.BICUBIC)
            bw = rotated.point(lambda p: 255 if p > 128 else 0)
            projection = self._row_projection(bw)
            variance = self._variance(projection)
            if variance > best_score:
                best_score = variance
                best_angle = a
        if abs(best_angle) < 0.5:
            return image
        return image.rotate(best_angle, expand=True, resample=Image.BICUBIC)

    @staticmethod
    def _downscale(image: Image.Image, max_width: int = 800) -> Image.Image:
        width, height = image.size
        if width <= max_width:
            return image
        ratio = max_width / width
        return image.resize((max_width, max(1, int(height * ratio))))

    @staticmethod
    def _row_projection(binary: Image.Image) -> list[int]:
        width, height = binary.size
        pixels = binary.load()
        projection = []
        for y in range(height):
            count = 0
            for x in range(width):
                if pixels[x, y] == 0:
                    count += 1
            projection.append(count)
        return projection

    @staticmethod
    def _variance(values: list[int]) -> float:
        n = len(values)
        if n == 0:
            return 0.0
        mean = sum(values) / n
        return sum((v - mean) ** 2 for v in values) / n

    def preprocess(self, image: Image.Image) -> Image.Image:
        image = self.to_grayscale(image)
        image = self.denoise(image)
        image = self.deskew(image)
        image = self.otsu_threshold(image)
        image = ImageOps.expand(image, border=20, fill="white")
        return image

    def preprocess_file(self, path: str | Path) -> Image.Image:
        with Image.open(path) as img:
            return self.preprocess(img.copy())
