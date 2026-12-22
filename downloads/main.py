"""색각 접근성 비교 스튜디오 — Python-02~11 중심의 객체지향 실습."""

from pathlib import Path
from io import BytesIO
import json
import tkinter as tk
from tkinter import filedialog, messagebox

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageOps, ImageTk, ImageCms
    from colorspacious.cvd import machado_et_al_2009_matrix
    import reportlab
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
except ImportError as error:
    raise SystemExit("라이브러리 설치 필요: python -m pip install -r requirements.txt\n" + str(error))

BASE_DIR = Path(__file__).resolve().parent
MAX_EDGE = 1600
MAX_PIXELS = 40000000
LABELS = {"original": "원본", "protan": "적색 계열", "deutan": "녹색 계열", "tritan": "청색 계열"}
ENGLISH = {"original": "Original", "protan": "Protan", "deutan": "Deutan", "tritan": "Tritan"}
MODEL_NOTE = "Machado et al. (2009); linear sRGB; model approximation, not diagnosis."
NOTICE = "색각 화면은 모델의 근사 결과입니다. 명암비 판정은 선택한 두 색상에만 해당합니다."


def parse_hex(text):
    value = text.strip().lstrip("#")
    if len(value) != 6 or any(c not in "0123456789abcdefABCDEF" for c in value):
        raise ValueError("색상은 #RRGGBB 형식으로 입력하세요. 예: #336699")
    if text.strip().count("#") > 1:
        raise ValueError("# 기호는 앞에 한 번만 사용할 수 있습니다.")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def color_hex(rgb):
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def linear_rgb(values):
    # sRGB 감마를 제거한 뒤 색각 행렬과 상대 휘도 계산에 사용한다.
    return np.where(values <= 0.04045, values / 12.92, ((values + 0.055) / 1.055) ** 2.4)


def luminance(color):
    rgb = linear_rgb(np.array(parse_hex(color), dtype=float) / 255.0)
    return float(np.dot(rgb, [0.2126, 0.7152, 0.0722]))


def contrast_ratio(first, second):
    a, b = luminance(first), luminance(second)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def contrast_status(ratio):
    # 표시값을 반올림하기 전에 실제 값으로 판정한다.
    return {"aa_normal": ratio >= 4.5, "aa_large": ratio >= 3,
            "aaa_normal": ratio >= 7, "aaa_large": ratio >= 4.5}


def recommend_text(foreground, background, target=4.5):
    if not 1 <= target <= 21:
        raise ValueError("목표 명암비는 1~21 사이여야 합니다.")
    source = np.array(parse_hex(foreground), dtype=float)
    parse_hex(background)
    if contrast_ratio(foreground, background) >= target:
        return color_hex(tuple(int(c) for c in source))
    candidates = []
    for end in (0, 255):
        for step in range(1, 101):
            candidate = tuple(int(round(c)) for c in source + (end - source) * step / 100)
            text = color_hex(candidate)
            if contrast_ratio(text, background) >= target:
                distance = sum((candidate[i] - source[i]) ** 2 for i in range(3))
                candidates.append((distance, text))
                break
    if not candidates:
        raise ValueError("이 배경에서는 목표 명암비를 만족할 수 없습니다. 배경색도 바꿔 보세요.")
    return min(candidates)[1]


class VisionSimulator:
    """공통 처리 과정을 정의하고 행렬 선택은 자식 클래스에 맡긴다."""

    def matrix(self, severity):
        return np.eye(3)

    def simulate(self, image, severity):
        if not 0 <= severity <= 100:
            raise ValueError("변환 강도는 0~100 사이여야 합니다.")
        if severity == 0:
            return image.convert("RGB").copy()
        rgb = np.asarray(image.convert("RGB"), dtype=np.float64) / 255.0
        result = np.dot(linear_rgb(rgb), self.matrix(severity).T)
        result = np.clip(result, 0, 1)
        encoded = np.where(result <= 0.0031308, result * 12.92,
                           1.055 * result ** (1 / 2.4) - 0.055)
        return Image.fromarray(np.rint(encoded * 255).astype(np.uint8))


class ProtanSimulator(VisionSimulator):
    def matrix(self, severity):
        return machado_et_al_2009_matrix("protanomaly", severity)


class DeutanSimulator(VisionSimulator):
    def matrix(self, severity):
        return machado_et_al_2009_matrix("deuteranomaly", severity)


class TritanSimulator(VisionSimulator):
    def matrix(self, severity):
        return machado_et_al_2009_matrix("tritanomaly", severity)


class StudioProject:
    """원본 사본, 분석 결과와 저장을 하나의 객체에서 관리한다."""

    def __init__(self):
        self._source = None
        self.source_path = None
        self.name = ""
        self.original_size = (0, 0)
        self.color_note = "sRGB assumed; transparency composited on white."
        self.palette = []
        self.images = {}
        self.severity = 100
        self.simulators = {"protan": ProtanSimulator(), "deutan": DeutanSimulator(),
                           "tritan": TritanSimulator()}

    def set_image(self, image, name="sample"):
        if image.width * image.height > MAX_PIXELS:
            raise ValueError("4,000만 픽셀 이하의 이미지를 선택하세요.")
        oriented = ImageOps.exif_transpose(image)
        self.original_size = oriented.size
        rgba = oriented.convert("RGBA")
        white = Image.new("RGBA", rgba.size, "white")
        white.alpha_composite(rgba)
        self._source = white.convert("RGB")
        self._source.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
        self.source_path = None
        self.name = name
        self.images = {}
        self.palette = []
        self.color_note = "sRGB assumed; transparency composited on white."

    def load(self, path):
        path = Path(path).resolve()
        with Image.open(path) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise ValueError("4,000만 픽셀 이하의 이미지를 선택하세요.")
            image = ImageOps.exif_transpose(opened)
            profile = opened.info.get("icc_profile")
            if profile:
                # 프로필이 있으면 sRGB로 색상 관리한다. 알파 채널은 별도로 보존한다.
                alpha = image.convert("RGBA").getchannel("A")
                input_profile = ImageCms.ImageCmsProfile(BytesIO(profile))
                if image.mode not in ("RGB", "CMYK", "LAB", "L"):
                    image = image.convert("RGB")
                image = ImageCms.profileToProfile(image, input_profile,
                                                  ImageCms.createProfile("sRGB"), outputMode="RGB")
                image.putalpha(alpha)
            self.set_image(image, path.name)
            if profile:
                self.color_note = "Embedded ICC converted to sRGB; transparency on white."
        self.source_path = path

    def get_image(self):
        if self._source is None:
            raise ValueError("먼저 이미지나 샘플을 여세요.")
        return self._source.copy()

    def extract_palette(self):
        sample = self.get_image()
        sample.thumbnail((220, 220), Image.Resampling.NEAREST)
        reduced = sample.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
        colors = reduced.getpalette()
        counts = sorted(reduced.getcolors(), reverse=True)
        total = sample.width * sample.height
        self.palette = []
        for count, index in counts:
            rgb = tuple(colors[index * 3:index * 3 + 3])
            self.palette.append({"hex": color_hex(rgb), "share": count * 100 / total})
        return self.palette

    def analyze(self, severity):
        original = self.get_image()
        converted = {"original": original}
        for key, simulator in self.simulators.items():
            converted[key] = simulator.simulate(original, severity)
        self.images = converted
        self.severity = severity
        self.extract_palette()
        return self.images

    def similar_pairs(self):
        # RGB 거리 감소는 살펴볼 색쌍을 고르는 참고값이며 접근성 판정식이 아니다.
        pairs = []
        for i in range(len(self.palette)):
            for j in range(i + 1, len(self.palette)):
                a, b = self.palette[i]["hex"], self.palette[j]["hex"]
                rgb_a, rgb_b = np.array(parse_hex(a)), np.array(parse_hex(b))
                before = float(np.linalg.norm(rgb_a - rgb_b))
                if before < 40:
                    continue
                strip = Image.new("RGB", (2, 1))
                strip.putdata([tuple(rgb_a), tuple(rgb_b)])
                for key, simulator in self.simulators.items():
                    pixels = np.array(simulator.simulate(strip, self.severity), dtype=float)[0]
                    after = float(np.linalg.norm(pixels[0] - pixels[1]))
                    if after < before * 0.55:
                        simulated = [color_hex(tuple(int(c) for c in pixel)) for pixel in pixels]
                        pairs.append({"first": a, "second": b, "mode": key,
                                      "simulated_first": simulated[0], "simulated_second": simulated[1],
                                      "before": round(before, 2), "after": round(after, 2)})
        return sorted(pairs, key=lambda pair: pair["after"])[:6]

    def comparison(self, vertical=False):
        if not self.images:
            raise ValueError("먼저 이미지를 분석하세요.")
        cols = 1 if vertical else 2
        rows = 4 if vertical else 2
        tile_w, tile_h = 500, 340
        sheet = Image.new("RGB", (cols * tile_w, rows * tile_h + 100), "#F0F4F7")
        draw = ImageDraw.Draw(sheet)
        for index, key in enumerate(LABELS):
            x, y = index % cols * tile_w, index // cols * tile_h
            tile = self.images[key].copy()
            tile.thumbnail((480, 290), Image.Resampling.LANCZOS)
            draw.text((x + 14, y + 8), ENGLISH[key] + f" | strength {self.severity}%", fill="#142B3B")
            sheet.paste(tile, (x + (tile_w - tile.width) // 2, y + 36 + (290 - tile.height) // 2))
        y = rows * tile_h
        for index, item in enumerate(self.palette):
            x = 12 + index * (cols * tile_w // 6)
            draw.rectangle((x, y + 5, x + 52, y + 27), fill=item["hex"])
            draw.text((x, y + 32), item["hex"], fill="#142B3B")
        draw.text((12, y + 57), "Approximate model. White alpha background. Palette is sampled.", fill="#142B3B")
        draw.text((12, y + 77), f"Working image <= {MAX_EDGE}px. Color-pair contrast is evaluated separately.", fill="#142B3B")
        return sheet

    def report_data(self, foreground, background):
        ratio = contrast_ratio(foreground, background)
        modes = {}
        strip = Image.new("RGB", (2, 1))
        strip.putdata([parse_hex(foreground), parse_hex(background)])
        for key, simulator in self.simulators.items():
            converted = simulator.simulate(strip, self.severity)
            pixels = [converted.getpixel((0, 0)), converted.getpixel((1, 0))]
            modes[key] = contrast_ratio(color_hex(pixels[0]), color_hex(pixels[1]))
        return {"name": self.name, "source_size": self.original_size,
                "working_size": self.get_image().size, "severity": self.severity,
                "model": MODEL_NOTE, "color_handling": self.color_note, "palette": self.palette,
                "similarity_candidates": self.similar_pairs(),
                "contrast": {"foreground": color_hex(parse_hex(foreground)),
                             "background": color_hex(parse_hex(background)), "ratio": ratio,
                             "wcag": contrast_status(ratio), "simulated_reference": modes},
                "limitations": "No OCR or image-wide certification. RGB distances are heuristic."}

    def export(self, path, kind, foreground="#000000", background="#FFFFFF", vertical=False):
        path = Path(path).resolve()
        if self.source_path is not None and path == self.source_path:
            raise ValueError("원본 파일 위에는 저장할 수 없습니다. 다른 이름을 선택하세요.")
        if not self.images:
            raise ValueError("먼저 이미지를 분석하세요.")
        if kind in self.images:
            self.images[kind].save(path, format="PNG")
        elif kind == "png":
            self.comparison(vertical).save(path, format="PNG")
        elif kind == "json":
            with path.open("w", encoding="utf-8") as file:
                json.dump(self.report_data(foreground, background), file, ensure_ascii=False, indent=2)
        elif kind == "pdf":
            self.export_pdf(path, foreground, background, vertical)
        else:
            raise ValueError("지원하지 않는 저장 형식입니다.")

    def export_pdf(self, path, foreground, background, vertical):
        data = self.report_data(foreground, background)
        font_dir = Path(reportlab.__file__).resolve().parent / "fonts"
        pdfmetrics.registerFont(TTFont("StudioSans", str(font_dir / "Vera.ttf")))
        pdfmetrics.registerFont(TTFont("StudioBold", str(font_dir / "VeraBd.ttf")))
        pdf = canvas.Canvas(str(path), pagesize=(595, 842))
        pdf.setTitle("Color Accessibility Studio - Analysis")
        pdf.setFont("StudioBold", 18)
        pdf.drawString(32, 805, "Color Accessibility Studio")
        pdf.setFont("StudioSans", 10)
        pdf.drawString(32, 784, f"Strength: {self.severity}% | Working size: {self.get_image().size}")
        sheet = self.comparison(vertical)
        scale = min(531 / sheet.width, 600 / sheet.height)
        w, h = sheet.width * scale, sheet.height * scale
        pdf.drawImage(ImageReader(sheet), (595 - w) / 2, 168 + (600 - h) / 2, w, h)
        pdf.setFont("StudioSans", 9)
        pdf.drawString(32, 144, MODEL_NOTE)
        pdf.drawString(32, 129, self.color_note)
        pdf.drawString(32, 114, "A simulation is not a diagnosis or an accessibility certificate.")
        pdf.drawString(32, 99, "Export captions use English to avoid system font dependencies.")
        pdf.showPage()
        pdf.setFont("StudioBold", 16)
        pdf.drawString(32, 800, "Selected color pair - WCAG 2.x contrast")
        pdf.setFont("StudioSans", 11)
        ratio = data["contrast"]["ratio"]
        pdf.drawString(32, 772, f"Text: {foreground} | Background: {background} | Ratio: {ratio:.4f}:1")
        pdf.setFillColor(background)
        pdf.rect(32, 690, 531, 60, fill=1, stroke=0)
        pdf.setFillColor(foreground)
        pdf.setFont("StudioBold", 18)
        pdf.drawString(48, 713, "Sample text - ABC 123")
        pdf.setFillColor("#142B3B")
        pdf.setFont("StudioSans", 11)
        y = 658
        for key, passed in data["contrast"]["wcag"].items():
            pdf.drawString(32, y, key + ": " + ("PASS" if passed else "FAIL"))
            y -= 20
        pdf.drawString(32, y - 5, "Normal text: AA >= 4.5, AAA >= 7. Large text: AA >= 3, AAA >= 4.5.")
        pdf.drawString(32, y - 25, "Large text: at least 18pt regular or 14pt bold.")
        pdf.drawString(32, y - 45, "Only this opaque text/background pair is evaluated; not the whole image.")
        y -= 92
        pdf.setFont("StudioBold", 12)
        pdf.drawString(32, y, "Palette pairs worth checking (RGB-distance heuristic)")
        pdf.setFont("StudioSans", 10)
        y -= 24
        pairs = data["similarity_candidates"]
        if not pairs:
            pdf.drawString(32, y, "No candidates at the current threshold. This does not imply accessibility.")
        for pair in pairs:
            text = f"{pair['first']} / {pair['second']} | {pair['mode']}: {pair['before']} -> {pair['after']}"
            pdf.drawString(32, y, text)
            y -= 20
        pdf.setFont("StudioSans", 9)
        pdf.drawString(32, 80, "Model: Machado, Oliveira & Fernandes (2009), DOI: 10.1109/TVCG.2009.113")
        pdf.drawString(32, 64, "WCAG: https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html")
        pdf.save()


def make_demo():
    image = Image.new("RGB", (960, 600), "#F4F6F8")
    draw = ImageDraw.Draw(image)
    draw.text((35, 24), "COLOR ACCESSIBILITY | sample dashboard", fill="#153045", font_size=26)
    colors = ["#D65050", "#56A26B", "#3676BC", "#D9AC39", "#946DC5", "#57B6BF"]
    for i, color in enumerate(colors):
        x = 35 + i * 150
        draw.rectangle((x, 90, x + 130, 220), fill=color)
        draw.text((x + 12, 235), color, fill="#153045", font_size=20)
        draw.rectangle((60, 300 + i * 40, 60 + (i + 2) * 100, 324 + i * 40), fill=color)
    draw.text((590, 350), "Same meaning?\nTry labels + patterns.", fill="#153045", font_size=22)
    draw.text((590, 470), "Low contrast example", fill="#BAC0C7", font_size=22)
    return image


class ColorStudio(tk.Tk):
    """위젯, 상태 변수와 콜백을 객체로 묶는 강의의 GUI 구조."""

    def __init__(self):
        super().__init__()
        self.title("색각 접근성 비교 스튜디오")
        width = min(1100, max(320, self.winfo_screenwidth() - 80))
        height = min(800, max(240, self.winfo_screenheight() - 100))
        self.geometry(f"{width}x{height}")
        self.configure(bg="#EDF2F5")
        self.option_add("*Font", ("TkDefaultFont", 9))
        self.project = StudioProject()
        self.strength = tk.IntVar(value=100)
        self.pick_target = tk.StringVar(value="foreground")
        self.vertical = tk.IntVar(value=0)
        self.photos = {}
        self.previews = {}
        self.pair_candidates = []
        self.pair_index = 0
        self.pick_geometry = None
        self.build_ui()
        self.open_demo()

    def button(self, parent, text, command):
        widget = tk.Button(parent, text=text, command=command, relief="flat",
                           bg="#E0EBF0", fg="#153045", padx=9, pady=2, cursor="hand2")
        return widget

    def make_scrollable_page(self):
        frame = tk.Frame(self)
        frame.pack(fill="both", expand=True)
        self.viewport = tk.Canvas(frame, bg="#EDF2F5", highlightthickness=0,
                                  xscrollincrement=24, yscrollincrement=24)
        horizontal = tk.Scrollbar(frame, orient="horizontal", command=self.viewport.xview)
        vertical = tk.Scrollbar(frame, orient="vertical", command=self.viewport.yview)
        horizontal.pack(side="bottom", fill="x")
        vertical.pack(side="right", fill="y")
        self.viewport.pack(side="left", fill="both", expand=True)
        self.viewport.config(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)
        self.page = tk.Frame(self.viewport, bg="#EDF2F5")
        self.page_id = self.viewport.create_window((0, 0), window=self.page, anchor="nw")
        self.page.bind("<Configure>", self.resize_scrollregion)
        self.viewport.bind("<Configure>", self.resize_scrollregion)
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind(event, self.scroll_wheel)
        return self.page

    def resize_scrollregion(self, event=None):
        self.viewport.itemconfigure(self.page_id, width=max(self.page.winfo_reqwidth(), self.viewport.winfo_width()),
                                     height=max(self.page.winfo_reqheight(), self.viewport.winfo_height()))
        self.viewport.config(scrollregion=self.viewport.bbox("all"))

    def scroll_wheel(self, event):
        delta = getattr(event, "delta", 0)
        if getattr(event, "num", None) in (4, 5):
            delta = 120 if event.num == 4 else -120
        if delta:
            steps = -int(delta / 120) if abs(delta) >= 120 else (-1 if delta > 0 else 1)
            scroll = self.viewport.xview_scroll if event.state & 1 else self.viewport.yview_scroll
            scroll(steps, "units")
        return "break"

    def build_ui(self):
        page = self.make_scrollable_page()
        tk.Label(page, text="색을 다르게 보아도, 정보는 같게", font=("TkDefaultFont", 17, "bold"),
                 bg="#153045", fg="white", pady=9).pack(fill="x")
        self.status = tk.Label(page, text="", anchor="w", bg="#EDF2F5", fg="#153045", padx=12, pady=4)
        self.status.pack(fill="x")
        body = tk.Frame(page, bg="#EDF2F5")
        body.pack(fill="both", expand=True, padx=10)
        controls = tk.Frame(body, bg="white", padx=14, pady=6)
        controls.pack(side="left", fill="y", padx=(0, 10))
        tk.Label(controls, text="1. 이미지 선택", bg="white", font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
        files = tk.Frame(controls, bg="white")
        files.pack(fill="x", pady=4)
        self.button(files, "이미지 열기", self.open_file).pack(side="left", padx=(0, 5))
        self.button(files, "샘플 보기", self.open_demo).pack(side="left")
        tk.Label(controls, text="2. 변환 강도", bg="white", font=("TkDefaultFont", 11, "bold")).pack(anchor="w", pady=(9, 0))
        strengths = tk.Frame(controls, bg="white")
        strengths.pack(anchor="w")
        for value in (0, 25, 50, 75, 100):
            tk.Radiobutton(strengths, text=str(value), variable=self.strength, value=value,
                           command=self.render, bg="white").pack(side="left")
        tk.Label(controls, text="0: 원본 · 100: 최대 (진단 수치 아님)",
                 bg="white", fg="#435B6A", justify="left").pack(anchor="w", pady=(2, 5))
        tk.Label(controls, text="3. 대표 색상 → 글자 / 배경", bg="white",
                 font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
        targets = tk.Frame(controls, bg="white")
        targets.pack(anchor="w")
        for title, value in (("글자색 선택", "foreground"), ("배경색 선택", "background")):
            tk.Radiobutton(targets, text=title, variable=self.pick_target, value=value, bg="white").pack(side="left")
        tk.Label(controls, text="원본 이미지를 클릭해 색을 선택할 수도 있습니다.", bg="white", fg="#435B6A").pack(anchor="w")
        self.swatches = tk.Frame(controls, bg="white")
        self.swatches.pack(fill="x", pady=3)
        fields = tk.Frame(controls, bg="white")
        fields.pack(fill="x")
        self.entries = {}
        for row, (key, title, default) in enumerate((("foreground", "글자색", "#BAC0C7"),
                                                     ("background", "배경색", "#F4F6F8"))):
            tk.Label(fields, text=title, bg="white").grid(row=row, column=0, padx=3, pady=3)
            entry = tk.Entry(fields, width=15)
            entry.insert(0, default)
            entry.grid(row=row, column=1, padx=3, pady=3)
            self.entries[key] = entry
        actions = tk.Frame(controls, bg="white")
        actions.pack(fill="x", pady=5)
        self.button(actions, "명암비 확인", self.update_contrast).pack(side="left", padx=(0, 4))
        self.button(actions, "AA 글자색 추천", self.suggest).pack(side="left")
        self.text_sample = tk.Label(controls, text="가나다 ABC 123", font=("TkDefaultFont", 15, "bold"), pady=6)
        self.text_sample.pack(fill="x", pady=4)
        self.contrast_label = tk.Label(controls, bg="white", justify="left", anchor="w")
        self.contrast_label.pack(fill="x")
        tk.Label(controls, text="큰 글자: 보통 18pt / 굵게 14pt 이상",
                 bg="white", fg="#435B6A", justify="left").pack(anchor="w", pady=3)
        tk.Label(controls, text="4. 결과 저장", bg="white", font=("TkDefaultFont", 11, "bold")).pack(anchor="w", pady=(6, 3))
        tk.Checkbutton(controls, text="비교표를 세로로 배치", variable=self.vertical, bg="white").pack(anchor="w")
        saves = tk.Frame(controls, bg="white")
        saves.pack(fill="x", pady=4)
        for kind, title in (("png", "비교 PNG"), ("pdf", "PDF 보고서"), ("json", "JSON")):
            self.button(saves, title, lambda k=kind: self.save_result(k)).pack(side="left", padx=(0, 4))
        tk.Label(controls, text="최대 1600px · 흰색 배경 · PDF 영어", bg="white",
                 fg="#435B6A", justify="left").pack(anchor="w", pady=4)
        viewer = tk.Frame(body, bg="#EDF2F5")
        viewer.pack(side="left", fill="both", expand=True)
        for index, (key, title) in enumerate(LABELS.items()):
            panel = tk.Frame(viewer, bg="white", padx=6, pady=5)
            panel.grid(row=index // 2, column=index % 2, padx=3, pady=3)
            header = tk.Frame(panel, bg="white")
            header.pack(fill="x")
            tk.Label(header, text=title, bg="white", fg="#153045",
                     font=("TkDefaultFont", 11, "bold")).pack(side="left")
            self.button(header, "PNG", lambda k=key: self.save_result(k)).pack(side="right")
            label = tk.Label(panel, bg="#F0F4F7", bd=0)
            label.pack(pady=(5, 0))
            self.previews[key] = label
        self.previews["original"].config(cursor="crosshair")
        self.previews["original"].bind("<Button-1>", self.pick_from_image)
        self.selected_pair_frame = tk.Frame(viewer, bg="white", padx=7, pady=4)
        self.selected_pair_frame.grid(row=2, column=0, columnspan=2, padx=3, pady=6, sticky="ew")
        self.selected_pair_info = tk.Label(self.selected_pair_frame, bg="white", fg="#153045", anchor="w")
        self.selected_pair_info.pack(fill="x")
        selected_colors = tk.Frame(self.selected_pair_frame, bg="white")
        selected_colors.pack(fill="x")
        self.selected_pair_swatches = {}
        for column, (key, title) in enumerate(LABELS.items()):
            tk.Label(selected_colors, text=title, bg="white", fg="#153045").grid(row=0, column=column)
            self.selected_pair_swatches[key] = []
            for row in range(2):
                swatch = tk.Label(selected_colors, width=17, height=2, relief="solid", bd=1, font=("TkDefaultFont", 9))
                swatch.grid(row=row + 1, column=column, padx=2, pady=2, sticky="ew")
                self.selected_pair_swatches[key].append(swatch)
            selected_colors.columnconfigure(column, weight=1)
        self.pair_frame = tk.Frame(viewer, bg="white", padx=7, pady=4)
        self.pair_frame.grid(row=3, column=0, columnspan=2, padx=3, pady=6, sticky="ew")
        heading = tk.Frame(self.pair_frame, bg="white")
        heading.pack(fill="x")
        self.pair_info = tk.Label(heading, bg="white", fg="#153045", anchor="w")
        self.pair_info.pack(side="left")
        self.pair_next = self.button(heading, "다음", lambda: self.select_pair(1))
        self.pair_next.pack(side="right", padx=2)
        self.pair_previous = self.button(heading, "이전", lambda: self.select_pair(-1))
        self.pair_previous.pack(side="right", padx=2)
        colors = tk.Frame(self.pair_frame, bg="white")
        colors.pack(fill="x")
        self.pair_before = tk.Label(colors, text="변환 전 · 원본", bg="white", fg="#153045")
        self.pair_before.grid(row=0, column=0, columnspan=2, pady=2)
        self.pair_after = tk.Label(colors, text="변환 후", bg="white", fg="#153045")
        self.pair_after.grid(row=0, column=2, columnspan=2, pady=2)
        self.pair_swatches = []
        for index in range(4):
            swatch = tk.Label(colors, width=17, height=2, relief="solid", bd=1, font=("TkDefaultFont", 9))
            swatch.grid(row=1, column=index, padx=(2, 12 if index == 1 else 2), pady=2, sticky="ew")
            colors.columnconfigure(index, weight=1)
            self.pair_swatches.append(swatch)
        self.pair_hint = tk.Label(self.pair_frame, text="같은 A·B 색을 좌우로 비교하세요. RGB 거리는 참고 지표입니다.",
                                  bg="white", fg="#435B6A", anchor="w")
        self.pair_hint.pack(fill="x", pady=(2, 0))
        tk.Label(page, text=NOTICE, bg="#EDF2F5", fg="#435B6A", pady=5).pack(fill="x")

    def open_demo(self):
        self.project.set_image(make_demo(), "내장 샘플")
        self.render()

    def open_file(self):
        path = filedialog.askopenfilename(parent=self, initialdir=str(BASE_DIR), title="이미지 선택",
                                          filetypes=[("이미지", "*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff"),
                                                     ("모든 파일", "*.*")])
        if not path:
            return
        try:
            # 실패한 입력이 기존 프로젝트의 분석 상태를 바꾸지 않도록 임시 객체를 사용한다.
            candidate = StudioProject()
            candidate.load(path)
            candidate.analyze(self.strength.get())
            self.project = candidate
            self.render()
        except (OSError, ValueError, MemoryError, Image.DecompressionBombError, ImageCms.PyCMSError) as error:
            messagebox.showerror("열기 실패", "이미지를 열 수 없습니다.\n" + str(error), parent=self)

    def render(self):
        try:
            self.project.analyze(self.strength.get())
            self.pair_index = 0
            for key, image in self.project.images.items():
                thumb = image.copy()
                thumb.thumbnail((342, 214), Image.Resampling.LANCZOS)
                frame = Image.new("RGB", (342, 214), "#F0F4F7")
                frame.paste(thumb, ((342 - thumb.width) // 2, (214 - thumb.height) // 2))
                if key == "original":
                    self.pick_geometry = ((342 - thumb.width) // 2, (214 - thumb.height) // 2,
                                          thumb.width, thumb.height, image.width, image.height)
                self.photos[key] = ImageTk.PhotoImage(frame, master=self)
                self.previews[key].config(image=self.photos[key])
            for widget in self.swatches.winfo_children():
                widget.destroy()
            for index, item in enumerate(self.project.palette):
                color = item["hex"]
                ink = "#000000" if luminance(color) > 0.179 else "#FFFFFF"
                swatch = self.button(self.swatches, color + f"\n{item['share']:.1f}%",
                                     lambda c=color: self.pick_color(c))
                swatch.config(bg=color, fg=ink, font=("TkDefaultFont", 9), padx=5, pady=5)
                swatch.grid(row=index // 3, column=index % 3, padx=2, pady=2, sticky="ew")
            size = self.project.get_image().size
            self.status.config(text=f"{self.project.name}  |  원본 크기 {self.project.original_size} → 작업 {size}  |  강도 {self.project.severity}%")
            self.update_contrast(False)
            self.update_notes()
        except (ValueError, MemoryError) as error:
            messagebox.showerror("분석 실패", str(error), parent=self)

    def pick_color(self, color):
        entry = self.entries[self.pick_target.get()]
        entry.delete(0, tk.END)
        entry.insert(0, color)
        self.update_contrast()

    def selected_colors(self):
        first = color_hex(parse_hex(self.entries["foreground"].get()))
        second = color_hex(parse_hex(self.entries["background"].get()))
        return first, second

    def pick_from_image(self, event):
        if self.pick_geometry is None or event.widget is not self.previews["original"]:
            return
        ox, oy, tw, th, sw, sh = self.pick_geometry
        x = event.x - (event.widget.winfo_width() - 342) // 2 - ox
        y = event.y - (event.widget.winfo_height() - 214) // 2 - oy
        if not (0 <= x < tw and 0 <= y < th):
            self.status.config(text="현재 클릭한 곳은 이미지 여백입니다. 원본 그림 안쪽을 클릭하세요.")
            return
        sx, sy = min(sw - 1, int(x * sw / tw)), min(sh - 1, int(y * sh / th))
        color = color_hex(self.project.images["original"].getpixel((sx, sy)))
        self.pick_color(color)
        target = "글자색 A" if self.pick_target.get() == "foreground" else "배경색 B"
        self.status.config(text=f"{target}: {color} · 작업 이미지 좌표 ({sx}, {sy}) · 아래 선택 색상 비교에 반영됨")

    def update_selected_pair(self, foreground=None, background=None):
        if foreground is None or background is None:
            self.selected_pair_info.config(text="선택한 두 색 비교 · 올바른 HEX 색상을 입력한 뒤 명암비 확인을 누르세요.")
            for group in self.selected_pair_swatches.values():
                for swatch in group:
                    swatch.config(text="입력 확인", bg="#EEF2F5", fg="#435B6A")
            return
        strip = Image.new("RGB", (2, 1))
        strip.putdata([parse_hex(foreground), parse_hex(background)])
        views = {"original": strip}
        for key, simulator in self.project.simulators.items():
            views[key] = simulator.simulate(strip, self.project.severity)
        for key, image in views.items():
            for index in range(2):
                color = color_hex(image.getpixel((index, 0)))
                ink = "#000000" if luminance(color) > 0.179 else "#FFFFFF"
                self.selected_pair_swatches[key][index].config(text=f"{'A' if index == 0 else 'B'} · {color}", bg=color, fg=ink)
        self.selected_pair_info.config(text=f"선택한 두 색 비교 · A: 글자색 / B: 배경색 · 강도 {self.project.severity}%")

    def update_contrast(self, notify=True):
        try:
            foreground, background = self.selected_colors()
            ratio = contrast_ratio(foreground, background)
            states = contrast_status(ratio)
            self.update_selected_pair(foreground, background)
            self.text_sample.config(fg=foreground, bg=background)
            normal = "통과" if states["aa_normal"] else "미달"
            large = "통과" if states["aa_large"] else "미달"
            aaa = "통과" if states["aaa_normal"] else "미달"
            self.contrast_label.config(text=f"명암비 {ratio:.4f}:1\nAA 일반 {normal} · AA 큰 글자 {large}\nAAA 일반 {aaa} (판정은 반올림 전 값)")
            if notify:
                self.update_notes()
            return True
        except ValueError as error:
            self.update_selected_pair()
            self.contrast_label.config(text="색상 입력을 확인하세요.")
            if notify:
                messagebox.showerror("색상 확인", str(error), parent=self)
            return False

    def suggest(self):
        try:
            foreground, background = self.selected_colors()
            suggestion = recommend_text(foreground, background)
            self.entries["foreground"].delete(0, tk.END)
            self.entries["foreground"].insert(0, suggestion)
            self.update_contrast()
            self.status.config(text=f"AA 일반 글자 기준(4.5:1)을 만족하는 글자색: {suggestion} · 배경은 {background}")
        except ValueError as error:
            messagebox.showerror("추천 실패", str(error), parent=self)

    def update_notes(self):
        self.pair_candidates = self.project.similar_pairs()
        self.pair_index = min(self.pair_index, max(0, len(self.pair_candidates) - 1))
        self.show_pair()

    def select_pair(self, step):
        if self.pair_candidates:
            self.pair_index = (self.pair_index + step) % len(self.pair_candidates)
            self.show_pair()

    def show_pair(self):
        count = len(self.pair_candidates)
        state = "normal" if count > 1 else "disabled"
        self.pair_previous.config(state=state)
        self.pair_next.config(state=state)
        if not count:
            self.pair_info.config(text="색상 쌍 0/0 · 현재 조건에 해당하는 후보 없음")
            self.pair_after.config(text="변환 후")
            self.pair_hint.config(text="후보 없음은 접근성 보장이 아닙니다. 다른 강도나 이미지도 확인하세요.")
            for swatch in self.pair_swatches:
                swatch.config(text="후보 없음", bg="#EEF2F5", fg="#435B6A")
            return
        pair = self.pair_candidates[self.pair_index]
        title = LABELS[pair["mode"]]
        self.pair_info.config(text=f"색상 쌍 {self.pair_index + 1}/{count} · {title} · RGB {pair['before']} → {pair['after']}")
        self.pair_after.config(text=f"변환 후 · {title} ({self.project.severity}%)")
        self.pair_hint.config(text="같은 A·B 색을 좌우로 비교하세요. RGB 거리는 참고 지표입니다.")
        values = [pair["first"], pair["second"], pair["simulated_first"], pair["simulated_second"]]
        for index, color in enumerate(values):
            ink = "#000000" if luminance(color) > 0.179 else "#FFFFFF"
            self.pair_swatches[index].config(text=f"{'A' if index % 2 == 0 else 'B'}\n{color}", bg=color, fg=ink)

    def save_result(self, kind):
        if not self.update_contrast():
            return
        extension = ".png" if kind in self.project.images else "." + kind
        path = filedialog.asksaveasfilename(parent=self, initialdir=str(BASE_DIR), title="결과 저장",
                                          initialfile="color_" + kind + extension, defaultextension=extension,
                                          filetypes=[(kind.upper(), "*" + extension)], confirmoverwrite=True)
        if not path:
            return
        try:
            foreground, background = self.selected_colors()
            self.project.export(path, kind, foreground, background, bool(self.vertical.get()))
            self.status.config(text="저장 완료: " + path)
        except (OSError, ValueError, MemoryError) as error:
            messagebox.showerror("저장 실패", str(error), parent=self)


if __name__ == "__main__":
    app = ColorStudio()
    app.mainloop()
