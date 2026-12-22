from typing import Optional

try:
    import tkinter as tk
    from tkinter import font as tkfont
except Exception:
    tk = None
    tkfont = None


if tk is None or tkfont is None:

    class ShimmerStatus:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("Tkinter is not available in this runtime.")

else:

    class ShimmerStatus(tk.Canvas):
        def __init__(
            self,
            master,
            *,
            text: str = "",
            background: Optional[str] = None,
            foreground: Optional[str] = None,
            shimmer_foreground: Optional[str] = None,
            speed_px: int = 6,
            interval_ms: int = 20,
            glow_width_px: int = 180,
            padding_x: int = 6,
            padding_y: int = 4,
            **kwargs,
        ):
            bg = background if background is not None else kwargs.pop("bg", kwargs.pop("background", None))
            super().__init__(
                master,
                highlightthickness=0,
                borderwidth=0,
                relief="flat",
                bg=bg,
                **kwargs,
            )

            self._normal_color = foreground if foreground is not None else self._resolve_color("foreground", "#787878")
            self._shimmer_color = shimmer_foreground if shimmer_foreground is not None else "#FFFFFF"

            self._text = str(text)
            self._busy = False
            self._after_id = None
            self.speed_px = max(1, int(speed_px))
            self.interval_ms = max(10, int(interval_ms))
            self.glow_width_px = max(20, int(glow_width_px))
            self.padding_x = max(0, int(padding_x))
            self.padding_y = max(0, int(padding_y))

            self._font = tkfont.Font(font=("TkDefaultFont", 9))
            self._char_items: list[int] = []
            self._char_centers: list[float] = []

            self._text_left = 0.0
            self._text_right = 0.0
            self._shimmer_x = 0.0

            self.bind("<Configure>", self._on_configure)
            self._build_text_items()
            self._ensure_contrast()

        def _resolve_color(self, option_name: str, fallback: str) -> str:
            try:
                value = str(self.cget(option_name))
                if value:
                    return value
            except Exception:
                pass
            return fallback

        def _on_configure(self, event=None):
            self._build_text_items()

        def set_text(self, text: str) -> None:
            self._text = str(text)
            self._build_text_items()
            self._shimmer_x = self._text_left - self.glow_width_px

        def set_colors(
            self,
            *,
            foreground: Optional[str] = None,
            shimmer_foreground: Optional[str] = None,
            background: Optional[str] = None,
        ) -> None:
            if background is not None:
                self.configure(bg=background)
            if foreground is not None:
                self._normal_color = foreground
            if shimmer_foreground is not None:
                self._shimmer_color = shimmer_foreground

            self._ensure_contrast()
            for item in self._char_items:
                self.itemconfig(item, fill=self._normal_color)

            if not self._busy:
                for item in self._char_items:
                    self.itemconfig(item, fill=self._normal_color)

        def set_busy(self, busy: bool) -> None:
            if busy:
                self.start()
            else:
                self.stop()

        def start(self) -> None:
            if self._busy:
                return
            self._busy = True
            self._shimmer_x = self._text_left - self.glow_width_px
            self._animate()

        def stop(self) -> None:
            self._busy = False
            if self._after_id is not None:
                try:
                    self.after_cancel(self._after_id)
                except Exception:
                    pass
                self._after_id = None
            for item in self._char_items:
                self.itemconfig(item, fill=self._normal_color)

        def _blend_colors(self, c1: str, c2: str, ratio: float) -> str:
            ratio = max(0.0, min(1.0, ratio))
            try:
                r1, g1, b1 = self.winfo_rgb(c1)
                r2, g2, b2 = self.winfo_rgb(c2)
                r = int((r1 + (r2 - r1) * ratio) / 256)
                g = int((g1 + (g2 - g1) * ratio) / 256)
                b = int((b1 + (b2 - b1) * ratio) / 256)
                return f"#{r:02x}{g:02x}{b:02x}"
            except Exception:
                return c1 if ratio < 0.5 else c2

        @staticmethod
        def _hex_to_rgb(color: str):
            c = (color or "").lstrip("#")
            if len(c) != 6:
                return 255, 255, 255
            return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)

        def _ensure_contrast(self):
            try:
                br, bg, bb = self._hex_to_rgb(self._normal_color)
                hr, hg, hb = self._hex_to_rgb(self._shimmer_color)
                base_luma = (0.299 * br) + (0.587 * bg) + (0.114 * bb)
                high_luma = (0.299 * hr) + (0.587 * hg) + (0.114 * hb)
                if high_luma <= (base_luma + 25):
                    self._shimmer_color = "#FFFFFF"
            except Exception:
                self._shimmer_color = "#FFFFFF"

        def _build_text_items(self):
            self.delete("all")
            self._char_items.clear()
            self._char_centers.clear()

            text_height = self._font.metrics("linespace")
            lines = self._text.splitlines() or [""]
            if not lines:
                lines = [""]

            y = self.padding_y + (text_height / 2)
            max_line_width = 0

            for line in lines:
                x = self.padding_x
                line_width = self._font.measure(line)
                max_line_width = max(max_line_width, line_width)
                for ch in line:
                    ch_width = max(1, self._font.measure(ch))
                    item = self.create_text(
                        x,
                        y,
                        text=ch,
                        anchor="w",
                        font=self._font,
                        fill=self._normal_color,
                    )
                    self._char_items.append(item)
                    self._char_centers.append(x + (ch_width / 2.0))
                    x += ch_width
                y += text_height

            self._text_left = float(self.padding_x)
            self._text_right = float(self.padding_x + max_line_width)
            self._shimmer_x = self._text_left - self.glow_width_px

        def _animate(self) -> None:
            if not self._busy:
                return

            half = self.glow_width_px / 2.0
            for item, center_x in zip(self._char_items, self._char_centers):
                dist = abs(center_x - self._shimmer_x)
                if dist > half:
                    intensity = 0.0
                else:
                    # Sharper falloff for more concentrated visible band
                    intensity = 1.0 - (dist / half)
                    intensity = intensity * intensity * intensity
                    intensity *= 1.0

                color = self._blend_colors(self._normal_color, self._shimmer_color, intensity)
                self.itemconfig(item, fill=color)

            self._shimmer_x += self.speed_px
            if self._shimmer_x > self._text_right + self.glow_width_px:
                self._shimmer_x = self._text_left - self.glow_width_px

            self._after_id = self.after(self.interval_ms, self._animate)
