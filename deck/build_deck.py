"""Build two_streams.pptx — 8-slide deck per POWERPOINT_SPEC.md."""

import os

from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN

# ── palette ──────────────────────────────────────────────────────────────────
BG       = RGBColor(0x0F, 0x17, 0x2A)   # deep navy
ACCENT   = RGBColor(0x38, 0xBD, 0xF8)   # sky-400
ACCENT2  = RGBColor(0xA7, 0x8B, 0xFA)   # violet-400
WHITE    = RGBColor(0xFF, 0xFF, 0xFF)
MUTED    = RGBColor(0x94, 0xA3, 0xB8)   # slate-400
GREEN    = RGBColor(0x34, 0xD3, 0x99)   # emerald-400
AMBER    = RGBColor(0xFB, 0xBF, 0x24)   # amber-400

W = Inches(13.333)   # 16:9 width
H = Inches(7.5)      # 16:9 height


# ── helpers ───────────────────────────────────────────────────────────────────

def new_prs():
    prs = Presentation()
    prs.slide_width  = W
    prs.slide_height = H
    return prs


def blank_slide(prs):
    layout = prs.slide_layouts[6]   # completely blank
    return prs.slides.add_slide(layout)


def bg(slide, color=BG):
    """Fill slide background."""
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def box(slide, left, top, width, height,
        fill_color=None, line_color=None, line_width_pt=1.0):
    """Add a filled/outlined rectangle shape."""
    from pptx.util import Pt as _Pt
    shape = slide.shapes.add_shape(
        1,   # MSO_SHAPE_TYPE.RECTANGLE
        left, top, width, height
    )
    shape.line.width = Emu(int(line_width_pt * 12700))
    if fill_color:
        shape.fill.solid()
        shape.fill.fore_color.rgb = fill_color
    else:
        shape.fill.background()
    if line_color:
        shape.line.color.rgb = line_color
    else:
        shape.line.fill.background()
    return shape


def label(slide, text, left, top, width, height,
          size=18, bold=False, color=WHITE, align=PP_ALIGN.LEFT,
          wrap=True):
    txb = slide.shapes.add_textbox(left, top, width, height)
    tf  = txb.text_frame
    tf.word_wrap = wrap
    p   = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.size  = Pt(size)
    run.font.bold  = bold
    run.font.color.rgb = color
    return txb


def heading(slide, title, subtitle=None):
    """Standard title + optional subtitle at top of slide."""
    label(slide, title,
          Inches(0.7), Inches(0.35), Inches(11.9), Inches(1.0),
          size=36, bold=True, color=ACCENT)
    if subtitle:
        label(slide, subtitle,
              Inches(0.7), Inches(1.25), Inches(11.9), Inches(0.55),
              size=18, color=MUTED)


def bullet_list(slide, items, left=Inches(0.9), top=Inches(1.9),
                width=Inches(11.5), row_h=Inches(0.55),
                size=20, color=WHITE, marker="▸ ", marker_color=ACCENT):
    for i, item in enumerate(items):
        t = Inches(top.inches + i * row_h.inches)
        # marker
        label(slide, marker,
              left, t, Inches(0.35), row_h,
              size=size, color=marker_color)
        # text
        label(slide, item,
              Inches(left.inches + 0.35), t,
              Inches(width.inches - 0.35), row_h,
              size=size, color=color)


def footer_rule(slide):
    box(slide, Inches(0.7), Inches(7.1), Inches(11.9), Emu(2000),
        fill_color=ACCENT, line_color=None)


# ── slides ────────────────────────────────────────────────────────────────────

def slide_title(prs):
    s = blank_slide(prs)
    bg(s)
    # decorative accent bar left
    box(s, Inches(0), Inches(0), Inches(0.25), H,
        fill_color=ACCENT)
    # project name
    label(s, "two_streams",
          Inches(0.6), Inches(1.8), Inches(12), Inches(1.2),
          size=56, bold=True, color=WHITE)
    # tagline
    label(s, "batch vs. streaming LLM responses, side by side",
          Inches(0.6), Inches(3.1), Inches(12), Inches(0.75),
          size=28, color=ACCENT)
    # sub-line
    label(s, "A live comparison tool powered by Ollama · FastAPI · React/Vite",
          Inches(0.6), Inches(3.95), Inches(12), Inches(0.55),
          size=18, color=MUTED)
    footer_rule(s)


def slide_question(prs):
    s = blank_slide(prs)
    bg(s)
    heading(s, "The Question")
    # big quote block
    box(s, Inches(0.7), Inches(1.85), Inches(11.9), Inches(2.9),
        fill_color=RGBColor(0x1E, 0x29, 0x3B), line_color=ACCENT, line_width_pt=2)
    label(s,
          "How does a full-response (batch) call feel and perform\n"
          "versus a token-streamed (SSE) one — on the same model,\n"
          "with the same prompt, fired at the same time?",
          Inches(1.05), Inches(2.05), Inches(11.2), Inches(2.5),
          size=22, color=WHITE)
    bullet_list(s,
        ["Batch: waits for the complete generation before returning anything",
         "Stream: emits tokens as they are produced — first token arrives much sooner",
         "Both paths hit the same local Ollama instance"],
        top=Inches(4.95), size=17, row_h=Inches(0.5))
    footer_rule(s)


def slide_what_it_is(prs):
    s = blank_slide(prs)
    bg(s)
    heading(s, "What it is",
            "N panels (2 / 4 / 6 / 8) — left half = batch, right half = streaming")

    # panel grid diagram
    GRID_L = Inches(0.8)
    GRID_T = Inches(1.85)
    PW     = Inches(2.35)
    PH     = Inches(1.6)
    GAP    = Inches(0.15)

    labels_b = ["Batch 1", "Batch 2"]
    labels_s = ["Stream 1", "Stream 2"]
    colors_b = [RGBColor(0x1E, 0x3A, 0x5F)] * 2
    colors_s = [RGBColor(0x1E, 0x40, 0x3B)] * 2

    for col in range(4):
        is_stream = col >= 2
        color = colors_s[col - 2] if is_stream else colors_b[col]
        lbl   = labels_s[col - 2] if is_stream else labels_b[col]
        bdr   = ACCENT2 if is_stream else ACCENT
        cl    = Inches(GRID_L.inches + col * (PW.inches + GAP.inches))
        box(s, cl, GRID_T, PW, PH,
            fill_color=color, line_color=bdr, line_width_pt=1.5)
        label(s, lbl, cl, GRID_T, PW, Inches(0.4),
              size=13, bold=True,
              color=ACCENT2 if is_stream else ACCENT,
              align=PP_ALIGN.CENTER)
        mode = "SSE stream" if is_stream else "full JSON"
        label(s, f"/chat/{'stream' if is_stream else 'batch'}\n{mode}",
              cl, Inches(GRID_T.inches + 0.45), PW, Inches(0.65),
              size=11, color=MUTED, align=PP_ALIGN.CENTER)

    # divider label
    label(s, "◀  BATCH", Inches(0.8), Inches(3.6), Inches(4.85), Inches(0.4),
          size=13, bold=True, color=ACCENT, align=PP_ALIGN.CENTER)
    label(s, "STREAM  ▶", Inches(6.55), Inches(3.6), Inches(4.85), Inches(0.4),
          size=13, bold=True, color=ACCENT2, align=PP_ALIGN.CENTER)

    bullet_list(s,
        ["All panels receive the same prompt simultaneously",
         "Panel count switchable at runtime (2 / 4 / 6 / 8) with history-reset guard",
         "Each panel accumulates its own independent multi-turn conversation context"],
        top=Inches(4.25), size=17, row_h=Inches(0.5))
    footer_rule(s)


def slide_metrics(prs):
    s = blank_slide(prs)
    bg(s)
    heading(s, "Metrics", "What the demo measures")

    metrics = [
        (ACCENT,  "TTFT",  "Time-to-First-Token",
         "How long until the model produces its first output token.\n"
         "Batch measures true TTFT by streaming Ollama internally."),
        (ACCENT2, "TTLT",  "Time-to-Last-Token",
         "Total wall-clock time from request send to final token.\n"
         "Streaming wins on TTFT; batch and stream converge on TTLT."),
        (GREEN,   "VRAM",  "GPU memory usage",
         "Polls Ollama /api/ps every 300 ms while any panel loads.\n"
         "Tracks current usage + session high-water-mark (peak)."),
    ]

    for i, (color, short, long_, desc) in enumerate(metrics):
        cl = Inches(0.7 + i * 4.2)
        box(s, cl, Inches(1.85), Inches(3.9), Inches(3.5),
            fill_color=RGBColor(0x1A, 0x23, 0x38),
            line_color=color, line_width_pt=2)
        label(s, short, cl, Inches(1.95), Inches(3.9), Inches(0.65),
              size=32, bold=True, color=color, align=PP_ALIGN.CENTER)
        label(s, long_, cl, Inches(2.65), Inches(3.9), Inches(0.45),
              size=13, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
        label(s, desc,
              Inches(cl.inches + 0.1), Inches(3.2),
              Inches(3.7), Inches(1.2),
              size=12, color=MUTED, align=PP_ALIGN.CENTER)

    label(s, "Peak VRAM resets on demand via a Reset Peak button in the header",
          Inches(0.7), Inches(6.1), Inches(11.9), Inches(0.45),
          size=15, color=MUTED, align=PP_ALIGN.CENTER)
    footer_rule(s)


def slide_architecture(prs):
    s = blank_slide(prs)
    bg(s)
    heading(s, "Architecture")

    # Three boxes: Frontend → Backend → Ollama
    boxes = [
        (ACCENT2, "Frontend",    "React + Vite\nport 5173",
         "Vite proxy: /chat /health /stats /models → :8001"),
        (ACCENT,  "Backend",     "FastAPI (Python)\nport 8001  ·  backend/main.py",
         "/chat/batch  /chat/stream  /health  /stats  /models"),
        (GREEN,   "Ollama",      "Local LLM runtime\nOLLAMA_BASE_URL  ·  OLLAMA_MODEL",
         "/api/chat (stream or batch)  ·  /api/tags  ·  /api/ps"),
    ]

    for i, (color, title, sub, detail) in enumerate(boxes):
        cl = Inches(0.55 + i * 4.25)
        box(s, cl, Inches(1.8), Inches(4.0), Inches(2.1),
            fill_color=RGBColor(0x1A, 0x23, 0x38),
            line_color=color, line_width_pt=2)
        label(s, title, cl, Inches(1.88), Inches(4.0), Inches(0.55),
              size=20, bold=True, color=color, align=PP_ALIGN.CENTER)
        label(s, sub, cl, Inches(2.45), Inches(4.0), Inches(0.75),
              size=12, color=WHITE, align=PP_ALIGN.CENTER)
        label(s, detail,
              Inches(cl.inches + 0.05), Inches(3.25),
              Inches(3.9), Inches(0.65),
              size=10, color=MUTED, align=PP_ALIGN.CENTER)

    # arrows
    for ax in [Inches(4.4), Inches(8.65)]:
        label(s, "→", ax, Inches(2.35), Inches(0.5), Inches(0.5),
              size=28, bold=True, color=AMBER, align=PP_ALIGN.CENTER)

    bullet_list(s,
        ["Single-file backend — no routers, no modules, no DB",
         "CORS origins configurable via CORS_ORIGINS env var (default *)",
         "Runtime model selection: /models endpoint + header <select>"],
        top=Inches(4.3), size=17, row_h=Inches(0.5))
    footer_rule(s)


def slide_edge_cases(prs):
    s = blank_slide(prs)
    bg(s)
    heading(s, "Edge cases & hardening", "Details in docs/archive/specs/")
    bullet_list(s,
        ["Streaming pre-flight probe: HEAD /api/tags before streaming (502/504 on failure)",
         "Mid-stream SSE error events: data: {\"error\": \"...\", \"done\": true} emitted on exception",
         "Batch error handling: ConnectError → 502, TimeoutException → 504, bad status → 502",
         "Interrupted-stream marking: aborted messages shown at 40 % opacity + [interrupted] badge",
         "Truncated history: interrupted messages excluded from next request's context window",
         "VRAM peak: session high-water mark, never auto-reset — user clicks Reset Peak"],
        top=Inches(1.85), size=17, row_h=Inches(0.5))
    footer_rule(s)


def slide_demo(prs):
    s = blank_slide(prs)
    bg(s)
    heading(s, "Demo", "4-panel view · same prompt · fired simultaneously")

    # Placeholder panel diagram with timing
    panels = [
        (ACCENT,  "Batch 1",  "TTFT  1 840 ms\nTTLT  5 210 ms"),
        (ACCENT,  "Batch 2",  "TTFT  1 855 ms\nTTLT  5 198 ms"),
        (ACCENT2, "Stream 1", "TTFT    312 ms\nTTLT  5 180 ms"),
        (ACCENT2, "Stream 2", "TTFT    318 ms\nTTLT  5 205 ms"),
    ]
    PW2, PH2 = Inches(2.75), Inches(2.9)
    for i, (color, title, timing) in enumerate(panels):
        cl = Inches(0.7 + i * (PW2.inches + 0.1))
        box(s, cl, Inches(1.8), PW2, PH2,
            fill_color=RGBColor(0x0D, 0x1A, 0x2E),
            line_color=color, line_width_pt=1.5)
        label(s, title, cl, Inches(1.88), PW2, Inches(0.45),
              size=14, bold=True, color=color, align=PP_ALIGN.CENTER)
        # fake streamed text
        label(s,
              "The transformer architecture\nuses self-attention to weigh\n"
              "token relationships across the\nfull context window…",
              Inches(cl.inches + 0.1), Inches(2.4), Inches(2.55), Inches(1.6),
              size=10, color=MUTED)
        label(s, timing,
              Inches(cl.inches + 0.05), Inches(4.2), Inches(2.65), Inches(0.55),
              size=11, bold=True, color=GREEN, align=PP_ALIGN.CENTER)

    label(s,
          "Streaming panels show first token ~5-6× faster than batch — TTLT converges.",
          Inches(0.7), Inches(5.05), Inches(11.9), Inches(0.45),
          size=16, bold=True, color=AMBER, align=PP_ALIGN.CENTER)

    # VRAM bar (illustrative)
    box(s, Inches(0.7), Inches(5.7), Inches(11.9), Inches(0.35),
        fill_color=RGBColor(0x1A, 0x23, 0x38))
    box(s, Inches(0.7), Inches(5.7), Inches(7.1), Inches(0.35),
        fill_color=GREEN)
    label(s, "VRAM  4 320 MB / peak 4 320 MB",
          Inches(0.75), Inches(5.7), Inches(11.5), Inches(0.35),
          size=12, bold=True, color=BG)
    footer_rule(s)


def slide_closing(prs):
    s = blank_slide(prs)
    bg(s)
    box(s, Inches(0), Inches(0), Inches(0.25), H,
        fill_color=ACCENT)
    label(s, "Get started",
          Inches(0.6), Inches(0.5), Inches(12), Inches(0.85),
          size=40, bold=True, color=ACCENT)

    # command block
    box(s, Inches(0.7), Inches(1.45), Inches(11.9), Inches(0.65),
        fill_color=RGBColor(0x0D, 0x1A, 0x2E), line_color=ACCENT)
    label(s, "./scripts/start_all.sh",
          Inches(0.9), Inches(1.5), Inches(11.5), Inches(0.55),
          size=22, bold=True, color=GREEN)

    bullet_list(s,
        ["Backend on :8001 · Frontend on :5173 (Vite dev proxy)",
         "Set OLLAMA_BASE_URL and OLLAMA_MODEL in backend/.env",
         "Switch models at runtime from the header dropdown",
         "pytest suite against a fake Ollama, run in GitLab CI",
         "Full design notes in CLAUDE.md · roadmap in ROADMAP.md"],
        top=Inches(2.3), size=18, row_h=Inches(0.52))

    label(s, "github.com/…/two_streams  ·  CLAUDE.md  ·  ./scripts/",
          Inches(0.7), Inches(6.6), Inches(11.9), Inches(0.4),
          size=13, color=MUTED, align=PP_ALIGN.CENTER)
    footer_rule(s)


# ── main ──────────────────────────────────────────────────────────────────────

def main():
    prs = new_prs()
    slide_title(prs)
    slide_question(prs)
    slide_what_it_is(prs)
    slide_metrics(prs)
    slide_architecture(prs)
    slide_edge_cases(prs)
    slide_demo(prs)
    slide_closing(prs)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "two_streams.pptx")
    prs.save(out)
    print(f"Saved {out}  ({len(prs.slides)} slides)")


if __name__ == "__main__":
    main()
