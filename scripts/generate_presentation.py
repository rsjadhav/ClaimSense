from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.dml.color import RGBColor


OUT = "ClaimSense_Project_Presentation.pptx"

NAVY = RGBColor(23, 58, 58)
TEAL = RGBColor(123, 203, 185)
PALE = RGBColor(243, 245, 242)
WHITE = RGBColor(255, 255, 255)
INK = RGBColor(29, 42, 47)
MUTED = RGBColor(113, 128, 134)
LINE = RGBColor(221, 228, 226)
AMBER = RGBColor(197, 139, 44)
RED = RGBColor(168, 77, 71)

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)


def rect(slide, x, y, w, h, fill, radius=True, line=None):
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE,
                                   Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    shape.line.color.rgb = line or fill
    return shape


def text(slide, value, x, y, w, h, size=20, color=INK, bold=False,
         align=PP_ALIGN.LEFT, font="Aptos", anchor=MSO_ANCHOR.TOP):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = box.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.vertical_anchor = anchor
    p = frame.paragraphs[0]
    p.text = value
    p.alignment = align
    r = p.runs[0]
    r.font.name = font
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.color.rgb = color
    return box


def title(slide, kicker, heading, subtitle=None):
    text(slide, kicker.upper(), 0.65, 0.38, 12.0, 0.28, 9, TEAL, True)
    text(slide, heading, 0.65, 0.72, 12.0, 0.65, 28, NAVY, True)
    if subtitle:
        text(slide, subtitle, 0.65, 1.34, 12.0, 0.45, 11, MUTED)


def footer(slide, number):
    text(slide, "CLAIMSENSE", 0.65, 7.12, 2.0, 0.18, 8, MUTED, True)
    text(slide, str(number).zfill(2), 12.05, 7.12, 0.55, 0.18, 8, MUTED, True, PP_ALIGN.RIGHT)


def bullets(slide, items, x, y, w, h, size=16, color=INK):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = box.text_frame
    frame.clear()
    frame.word_wrap = True
    for i, item in enumerate(items):
        p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        p.text = item
        p.level = 0
        p.font.name = "Aptos"
        p.font.size = Pt(size)
        p.font.color.rgb = color
        p.space_after = Pt(11)
        p._p.get_or_add_pPr().insert(0, p._p._new_buChar()) if False else None
    return box


def base_slide(kicker, heading, subtitle=None):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = PALE
    title(slide, kicker, heading, subtitle)
    return slide


# 1. Title
slide = prs.slides.add_slide(prs.slide_layouts[6])
slide.background.fill.solid()
slide.background.fill.fore_color.rgb = NAVY
rect(slide, 0, 0, 13.333, 7.5, NAVY, False)
text(slide, "CAPSTONE PROJECT", 0.75, 0.55, 4.0, 0.35, 10, TEAL, True)
text(slide, "ClaimSense", 0.75, 1.65, 9.5, 1.0, 42, WHITE, True)
text(slide, "AI-Assisted Insurance Claims Triage Copilot", 0.75, 2.72, 10.8, 0.65, 22, WHITE)
text(slide, "React  |  FastAPI  |  MCP  |  PostgreSQL  |  Docker", 0.75, 5.85, 9.8, 0.35, 12, TEAL, True)
text(slide, "Aster General Insurance Operations", 0.75, 6.42, 8.0, 0.30, 12, RGBColor(220, 235, 231))

# 2. Problem and objective
slide = base_slide("01 / Context", "From claim queue to governed decision", "High-volume claims require speed, consistency, policy evidence and licensed human oversight.")
cols = [("Operational challenge", ["Large document and claim volumes", "Manual policy and exclusion review", "Inconsistent payout calculations", "Audit and SIU traceability"]),
        ("Business objective", ["Accelerate initial triage", "Apply deterministic rules", "Reduce avoidable omissions", "Keep a human in the approval loop"]),
        ("Success measures", ["Lower handling time", "Clear P50/P95 latency", "Complete action audit", "Controlled LLM cost and usage"])]
for i, (head, items) in enumerate(cols):
    x = 0.65 + i * 4.12
    rect(slide, x, 2.05, 3.72, 4.35, WHITE, True, LINE)
    text(slide, head, x + 0.25, 2.35, 3.22, 0.45, 15, NAVY, True)
    bullets(slide, items, x + 0.25, 3.05, 3.22, 2.85, 14)
footer(slide, 2)

# 3. Architecture
slide = base_slide("02 / Solution", "End-to-end system architecture", "A browser-first workbench with a governed API and isolated tool services.")
layers = [
    ("USER", "React / Nginx", 0.7, TEAL),
    ("GATEWAY", "JWT + rate limit", 3.2, AMBER),
    ("APPLICATION", "FastAPI triage", 5.7, NAVY),
    ("DATA", "PostgreSQL / SQLite", 8.2, RGBColor(87, 132, 147)),
    ("TOOLS", "MCP + Redis", 10.7, RGBColor(112, 109, 157)),
]
for i, (head, body, x, color) in enumerate(layers):
    rect(slide, x, 2.35, 2.0, 1.25, color, True)
    text(slide, head, x + 0.12, 2.55, 1.76, 0.25, 9, WHITE, True, PP_ALIGN.CENTER)
    text(slide, body, x + 0.12, 2.93, 1.76, 0.40, 12, WHITE, True, PP_ALIGN.CENTER)
    if i < len(layers) - 1:
        text(slide, "→", x + 2.05, 2.68, 0.45, 0.35, 24, MUTED, True, PP_ALIGN.CENTER)
rect(slide, 1.25, 4.25, 10.85, 1.45, WHITE, True, LINE)
text(slide, "AI-assisted policy chat  +  hybrid retrieval  +  deterministic policy engine  +  audit and approval services", 1.55, 4.67, 10.25, 0.55, 16, NAVY, True, PP_ALIGN.CENTER)
footer(slide, 3)

# 4. Technology stack
slide = base_slide("03 / Technology", "Modern, modular implementation", "Each layer has a clear responsibility and can be operated independently.")
stacks = [
    ("Frontend", "React 19\nReact Router\nTypeScript\nVite"),
    ("API", "FastAPI\nPydantic\nServer-Sent Events\nJWT authentication"),
    ("AI and retrieval", "OpenAI-compatible API\nBM25 + pgvector\nReciprocal Rank Fusion\nLangSmith"),
    ("Data", "PostgreSQL / pgvector\nSQLite usage and audit\nJSONL outbox\nRedis"),
    ("Operations", "Docker Compose\nNginx\nARQ worker\nHealth and metrics"),
]
for i, (head, body) in enumerate(stacks):
    x = 0.65 + i * 2.48
    rect(slide, x, 2.10, 2.22, 4.55, WHITE, True, LINE)
    rect(slide, x, 2.10, 2.22, 0.72, NAVY, True)
    text(slide, head, x + 0.12, 2.31, 1.98, 0.28, 12, WHITE, True, PP_ALIGN.CENTER)
    text(slide, body, x + 0.18, 3.20, 1.86, 2.80, 14, INK)
footer(slide, 4)

# 5. Authentication
slide = base_slide("04 / Security", "Authentication and access control", "Every browser action is tied to an authenticated role and bearer token.")
steps = ["User enters credentials", "Password verified by scrypt", "JWT issued for 8-hour session", "Bearer token sent with API calls", "Admin-only usage route enforced"]
for i, step in enumerate(steps):
    y = 2.05 + i * 0.78
    rect(slide, 0.75, y, 5.30, 0.58, WHITE, True, LINE)
    rect(slide, 0.75, y, 0.58, 0.58, TEAL if i < 4 else NAVY, True)
    text(slide, str(i + 1), 0.75, y + 0.12, 0.58, 0.25, 12, WHITE, True, PP_ALIGN.CENTER)
    text(slide, step, 1.52, y + 0.14, 4.25, 0.30, 13, INK, True)
rect(slide, 7.05, 2.05, 5.55, 3.90, NAVY, True)
text(slide, "AUTHORIZATION RULE", 7.35, 2.38, 4.95, 0.30, 10, TEAL, True)
text(slide, "Admin", 7.35, 3.05, 1.25, 0.55, 24, WHITE, True)
text(slide, "Claims + Operations + LLM Usage", 7.35, 3.65, 4.55, 0.55, 16, WHITE)
text(slide, "Handler", 7.35, 4.52, 1.45, 0.55, 24, WHITE, True)
text(slide, "Claims + Operations", 7.35, 5.10, 4.55, 0.40, 16, WHITE)
footer(slide, 5)

# 6. Claims workflow
slide = base_slide("05 / Core journey", "The claims handling workflow", "Each claim moves through machine screening, evidence retrieval and licensed human review.")
workflow = ["Open claim", "Screen input", "Retrieve policy", "Assess rules", "Stream decision", "Human action"]
for i, step in enumerate(workflow):
    x = 0.55 + i * 2.12
    rect(slide, x, 2.50, 1.65, 1.15, WHITE, True, LINE)
    rect(slide, x, 2.50, 1.65, 0.20, TEAL if i < 4 else NAVY, False)
    text(slide, str(i + 1), x + 0.12, 2.79, 0.30, 0.30, 12, NAVY, True)
    text(slide, step, x + 0.42, 2.75, 1.12, 0.50, 12, INK, True)
    if i < 5:
        text(slide, "→", x + 1.70, 2.86, 0.35, 0.30, 18, MUTED, True)
rect(slide, 1.20, 4.35, 11.0, 1.60, WHITE, True, LINE)
text(slide, "Possible outcomes", 1.48, 4.65, 2.0, 0.30, 12, NAVY, True)
outcomes = [("COVERED", TEAL), ("NOT COVERED", RED), ("NEEDS INFO", AMBER), ("REFER SIU", NAVY)]
for i, (label, color) in enumerate(outcomes):
    x = 3.35 + i * 2.15
    rect(slide, x, 4.57, 1.90, 0.70, color, True)
    text(slide, label, x + 0.10, 4.82, 1.70, 0.22, 10, WHITE, True, PP_ALIGN.CENTER)
footer(slide, 6)

# 7. Policy and decision engine
slide = base_slide("06 / Decision design", "Policy evidence plus deterministic settlement", "The model assists with language and retrieval; Python controls eligibility and arithmetic.")
rect(slide, 0.65, 2.10, 3.55, 4.45, WHITE, True, LINE)
text(slide, "EVIDENCE PIPELINE", 0.95, 2.42, 2.95, 0.30, 11, NAVY, True)
bullets(slide, ["PII and injection screening", "BM25 keyword retrieval", "Optional pgvector search", "Query decomposition", "Reciprocal Rank Fusion", "Clause reranking"], 0.95, 2.95, 2.95, 3.10, 13)
text(slide, "→", 4.30, 3.85, 0.55, 0.55, 30, MUTED, True, PP_ALIGN.CENTER)
rect(slide, 4.95, 2.10, 3.55, 4.45, NAVY, True)
text(slide, "RULE ENGINE", 5.25, 2.42, 2.95, 0.30, 11, TEAL, True)
bullets(slide, ["Policy period check", "Fraud thresholds", "Exclusion detection", "Required-document check", "Motor/Home/Travel payout rules"], 5.25, 2.95, 2.95, 3.10, 13, WHITE)
text(slide, "→", 8.62, 3.85, 0.55, 0.55, 30, MUTED, True, PP_ALIGN.CENTER)
rect(slide, 9.25, 2.10, 3.42, 4.45, WHITE, True, LINE)
text(slide, "CONTROLLED OUTCOME", 9.55, 2.42, 2.82, 0.30, 11, NAVY, True)
bullets(slide, ["Decision", "Payout breakdown", "Missing documents", "Fraud indicators", "Policy citations", "Handler approval"], 9.55, 2.95, 2.82, 3.10, 13)
footer(slide, 7)

# 8. MCP and audit
slide = base_slide("07 / Governance", "Least-privilege tools and durable audit", "Write actions require scoped MCP credentials and use idempotency keys.")
rect(slide, 0.75, 2.15, 3.35, 4.25, WHITE, True, LINE)
text(slide, "READ TOOLS", 1.05, 2.50, 2.75, 0.30, 12, NAVY, True)
bullets(slide, ["List open claims", "Get one claim", "Get policy", "Get claim history"], 1.05, 3.05, 2.65, 2.50, 14)
rect(slide, 4.58, 2.15, 3.35, 4.25, WHITE, True, LINE)
text(slide, "DECIDE TOOLS", 4.88, 2.50, 2.75, 0.30, 12, NAVY, True)
bullets(slide, ["Record decision", "Issue payout"], 4.88, 3.05, 2.65, 1.20, 14)
rect(slide, 8.41, 2.15, 4.20, 4.25, NAVY, True)
text(slide, "AUDIT RECORD", 8.72, 2.50, 3.58, 0.30, 12, TEAL, True)
bullets(slide, ["Thread and claim ID", "Reviewer identity", "Approval or rejection", "Payout override", "Timestamp", "Idempotency key"], 8.72, 3.05, 3.35, 3.0, 14, WHITE)
footer(slide, 8)

# 9. Policy assistant and OpenAI usage
slide = base_slide("08 / AI usage", "Policy assistant and token observability", "OpenAI usage is limited to response-generating chat and embedding operations.")
rect(slide, 0.70, 2.10, 5.35, 4.45, WHITE, True, LINE)
text(slide, "POLICY CHAT", 1.02, 2.42, 4.70, 0.30, 12, NAVY, True)
chat_steps = ["Handler submits question", "Claim context is attached", "Relevant clauses are retrieved", "Prompt sent to OpenAI", "Usage metadata is recorded"]
for i, step in enumerate(chat_steps):
    y = 2.98 + i * 0.66
    rect(slide, 1.02, y, 4.70, 0.48, PALE, True)
    text(slide, f"{i+1}. {step}", 1.20, y + 0.11, 4.35, 0.24, 13, INK)
rect(slide, 7.05, 2.10, 5.55, 4.45, NAVY, True)
text(slide, "USAGE METRICS", 7.38, 2.42, 4.90, 0.30, 12, TEAL, True)
metrics = ["Request / prompt tokens", "Response / completion tokens", "Request cost", "Response cost", "Model and timestamp"]
for i, metric in enumerate(metrics):
    y = 3.05 + i * 0.60
    rect(slide, 7.38, y, 4.85, 0.42, RGBColor(35, 79, 77), True)
    text(slide, metric, 7.62, y + 0.09, 4.38, 0.22, 13, WHITE)
footer(slide, 9)

# 10. Dashboards
slide = base_slide("09 / Management", "Operations and LLM administration", "The system exposes runtime health and financially relevant usage in two views.")
rect(slide, 0.65, 2.05, 5.85, 4.55, WHITE, True, LINE)
text(slide, "OPERATIONS", 0.95, 2.36, 5.25, 0.30, 12, NAVY, True)
ops = [("Runs", "Total executions"), ("P50", "Median latency"), ("P95", "Slow tail latency"), ("Guard hits", "PII / injection detections"), ("Errors", "Failed executions")]
for i, (head, body) in enumerate(ops):
    y = 2.95 + i * 0.62
    text(slide, head, 0.95, y, 1.25, 0.28, 13, NAVY, True)
    text(slide, body, 2.30, y, 3.75, 0.28, 13, MUTED)
rect(slide, 6.83, 2.05, 5.85, 4.55, NAVY, True)
text(slide, "ADMIN DASHBOARD", 7.13, 2.36, 5.25, 0.30, 12, TEAL, True)
admin = ["Monthly request tokens", "Monthly response tokens", "Request cost", "Response cost", "Model breakdown", "12-month cost trend"]
for i, item in enumerate(admin):
    y = 2.95 + i * 0.54
    rect(slide, 7.13, y, 4.97, 0.36, RGBColor(35, 79, 77), True)
    text(slide, item, 7.35, y + 0.08, 4.52, 0.20, 12, WHITE)
footer(slide, 10)

# 11. Deployment and demonstration
slide = base_slide("10 / Delivery", "Deployment, demo and enhancement roadmap", "Docker Compose provides a repeatable local deployment for the complete solution.")
rect(slide, 0.65, 2.05, 7.10, 4.45, WHITE, True, LINE)
text(slide, "DEMO SEQUENCE", 0.95, 2.38, 6.50, 0.30, 12, NAVY, True)
demo = ["Login as PolicyHandler", "Filter claims by product", "Open a claim containing PII or injection text", "Watch live triage workflow", "Approve, reject, request documents or refer SIU", "Review Operations and Admin usage dashboards"]
for i, item in enumerate(demo):
    y = 2.90 + i * 0.56
    rect(slide, 0.95, y, 0.38, 0.38, TEAL, True)
    text(slide, str(i + 1), 0.95, y + 0.07, 0.38, 0.20, 10, NAVY, True, PP_ALIGN.CENTER)
    text(slide, item, 1.50, y + 0.05, 5.75, 0.28, 13, INK)
rect(slide, 8.05, 2.05, 4.62, 4.45, NAVY, True)
text(slide, "NEXT ENHANCEMENTS", 8.35, 2.38, 4.02, 0.30, 12, TEAL, True)
next_items = ["Identity provider / MFA", "Document upload and OCR", "Claim assignment and SLA", "Producer / consumer queue", "Fraud risk scoring", "Cloud deployment and CI/CD"]
for i, item in enumerate(next_items):
    y = 2.95 + i * 0.52
    text(slide, "• " + item, 8.35, y, 3.95, 0.30, 13, WHITE)
footer(slide, 11)

prs.save(OUT)
print(OUT)
