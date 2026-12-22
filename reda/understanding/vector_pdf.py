"""在限时子进程中从内存读取 PDF。使用 requirements-datasheet.txt 已引入的 pdfminer.six。

使用绘制时的变换矩阵和文字基线，保留旋转、颜色和线宽。图像不解码，不执行动作，
不读取附件。子进程只从标准输入接收 PDF 字节，不接收文件路径。
"""
import io
import json
import math
import os
import subprocess
import sys

if __name__ == "__main__":
    import vector_geometry as geo
else:
    from . import vector_geometry as geo


MAX_BYTES = 12 * 1024**2
MAX_OUTPUT = 24 * 1024**2
MAX_SECONDS = 15


def parse(data: bytes) -> list[dict]:
    if getattr(sys, "frozen", False) or not sys.executable:
        raise ValueError("缺少隔离解释器")
    proc = subprocess.run([sys.executable, "-B", "-E", os.path.abspath(__file__)],
                          input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=MAX_SECONDS, check=False,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode == 2:
        raise ImportError("pdfminer.six")
    if proc.returncode == 3:
        raise geo.LimitError("PDF 超出预算或无法启用限额")
    if proc.returncode or not 0 < len(proc.stdout) <= MAX_OUTPUT:
        raise ValueError("PDF 解析失败")
    return json.loads(proc.stdout)


def _limit_memory():
    # 在解析任何文件内容前启用硬限制。Windows 的 Job 只约束当前工作进程。
    size = 512 * 1024**2
    if os.name != "nt":
        import resource
        limit = resource.getrlimit(resource.RLIMIT_AS)[1]
        if limit != resource.RLIM_INFINITY:
            size = min(size, limit)
        resource.setrlimit(resource.RLIMIT_AS, (size, size))
        return
    import ctypes as c
    from ctypes import wintypes as w

    class Basic(c.Structure):
        _fields_ = [("per_process", c.c_int64), ("per_job", c.c_int64), ("flags", w.DWORD),
                    ("minimum", c.c_size_t), ("maximum", c.c_size_t), ("active", w.DWORD),
                    ("affinity", c.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD)]

    class Extended(c.Structure):
        _fields_ = [("basic", Basic), ("counters", c.c_uint64 * 6),
                    ("memory", c.c_size_t), ("remaining", c.c_size_t * 3)]

    kernel = c.WinDLL("kernel32")
    kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = w.HANDLE
    job = w.HANDLE(kernel.CreateJobObjectW(None, None))
    info = Extended()
    info.basic.flags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    info.memory = size
    if not (job and kernel.SetInformationJobObject(job, 9, c.byref(info), c.sizeof(info))
            and kernel.AssignProcessToJobObject(job, w.HANDLE(kernel.GetCurrentProcess()))):
        raise geo.LimitError("无法限制 PDF 进程内存")
    # 保持句柄至短生命周期的工作进程退出。


def _color(value):
    values = value if isinstance(value, (tuple, list)) else (value,)
    if len(values) > 4 or not all(isinstance(x, (int, float)) for x in values):
        return "unknown"
    return ",".join(f"{geo.number(x):g}" for x in values)


def _extract(data):
    from pdfminer.pdfdevice import PDFTextDevice
    from pdfminer.pdffont import PDFUnicodeNotDefined
    from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
    from pdfminer.pdfpage import PDFPage
    from pdfminer.utils import apply_matrix_pt

    class Device(PDFTextDevice):
        def begin_page(self, page, ctm):
            x, y, u, v = page.mediabox
            width, height = u - x, v - y
            if page.rotate in (90, 270):
                width, height = height, width
            if min(width, height) <= 0 or page.rotate not in (0, 90, 180, 270):
                raise ValueError("页坐标异常")
            self.page = geo.new_page(len(pages) + 1, width, height, page.rotate)
            if page.cropbox != page.mediabox or page.attrs.get("UserUnit", 1) != 1:
                geo.issue(self.page, "坐标按 MediaBox 记录，裁切或用户单位需复核")
            self.stack = []
            self.last = None
            self.chars = 0

        def begin_figure(self, *args):
            if len(self.stack) >= 24:
                raise geo.LimitError("表单嵌套过深")
            self.stack.append(self.ctm)

        def end_figure(self, *args):
            self.ctm = self.stack.pop()

        def render_image(self, *args):
            geo.issue(self.page, "含未解析的栅格图像")

        def xy(self, xy):
            return geo.point(xy[0], self.page["height"] - xy[1])

        def render_string(self, textstate, *args):
            self.hidden = textstate.render in (3, 7)
            if self.hidden:
                geo.issue(self.page, "已跳过不可见文字")
            super().render_string(textstate, *args)

        def render_char(self, matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate):
            self.chars += 1
            if self.chars > 120000:
                raise geo.LimitError("字符过多")
            advance = font.char_width(cid) * fontsize * scaling
            if self.hidden or font.is_vertical():
                if font.is_vertical():
                    geo.issue(self.page, "竖排字体待复核")
                self.last = None
                return advance
            try:
                char = font.to_unichr(cid)
            except PDFUnicodeNotDefined:
                char = "\ufffd"
                geo.issue(self.page, "文字缺少 Unicode 映射")
            a, b, c, d, _, _ = matrix
            pos = self.xy(apply_matrix_pt(matrix, (0, rise)))
            end = self.xy(apply_matrix_pt(matrix, (advance, rise)))
            size = geo.number(abs(fontsize) * math.hypot(c, d))
            angle = geo.number(math.degrees(math.atan2(-b, a)))
            color = _color(graphicstate.ncolor)
            key = (font, color, size, angle)
            if not self.last or self.last != key or math.dist(self.run["end"], pos) > .16 * size:
                geo.add(self.page, "text", text="", point=pos, size=size, angle=angle, color=color)
                self.run = self.page["texts"][-1]
            self.run["text"] += char
            if len(self.run["text"]) > geo.MAX_TEXT:
                raise geo.LimitError("文字行过长")
            self.run["end"] = end
            self.last = key
            return advance

        def paint_path(self, gstate, stroke, fill, evenodd, path):
            self.last = None
            if len(path) > geo.MAX_POINTS:
                raise geo.LimitError("路径过长")
            a, b, c, d = self.ctm[:4]
            width = geo.number(abs(gstate.linewidth) * math.sqrt(abs(a * d - b * c)))
            style = dict(width=width, stroke=_color(gstate.scolor) if stroke else "",
                         fill=_color(gstate.ncolor) if fill else "",
                         dashed=bool(gstate.dash and gstate.dash[0]))
            pts, commands = [], []

            def emit():
                geo.path_shape(self.page, pts, style, closed="h" in commands or fill,
                               curve=any(k in commands for k in "cvy"), commands="".join(commands))

            for cmd, *args in path:
                if cmd == "m" and pts:
                    emit()
                    pts, commands = [], []
                commands.append(cmd)
                for pair in zip(args[::2], args[1::2]):
                    pts.append(self.xy(apply_matrix_pt(self.ctm, pair)))
            emit()

    pages = []
    resources = PDFResourceManager(caching=False)
    device = Device(resources)
    interpreter = PDFPageInterpreter(resources, device)
    total = 0
    for page in PDFPage.get_pages(io.BytesIO(data), caching=False, check_extractable=True):
        if len(pages) >= 32:
            raise geo.LimitError("页数超限")
        interpreter.process_page(page)
        item = device.page
        for t in item["texts"]:
            t["text"] = geo.clean(t["text"])
        total += item["points"]
        if total > geo.MAX_POINTS:
            raise geo.LimitError("图元总量超限")
        pages.append(item)
    if not pages:
        raise ValueError("无页面")
    return pages


def _main():
    try:
        _limit_memory()
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or not data.startswith(b"%PDF-"):
            return 1
        raw = json.dumps(_extract(data), allow_nan=False, separators=(",", ":")).encode("ascii")
        if len(raw) > MAX_OUTPUT:
            return 3
        sys.stdout.buffer.write(raw)
        return 0
    except ImportError:
        return 2
    except (geo.LimitError, MemoryError):
        return 3
    except Exception:
        return 1


if __name__ == "__main__":
    sys.exit(_main())
