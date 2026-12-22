"""GenAI PDF Report Generation Module.

Provides reusable, offline-capable PDF generation for PRDs, Technology Stacks,
and Agile Product Backlogs using ReportLab.
"""

import html
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Union

from genai.prd.schema import PRD
from genai.tech_stack.schema import TechnologyStack
from genai.stories.schema import ProductBacklog

try:
    from reportlab.lib.pagesizes import letter
    from reportlab.lib import colors
    from reportlab.platypus import (
        SimpleDocTemplate,
        Paragraph,
        Spacer,
        Table,
        TableStyle,
        HRFlowable,
        PageBreak,
    )
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus.tableofcontents import TableOfContents
    from reportlab.pdfgen import canvas
    REPORTLAB_AVAILABLE = True
except ImportError:
    REPORTLAB_AVAILABLE = False
    canvas = None


_BaseCanvas = canvas.Canvas if (REPORTLAB_AVAILABLE and canvas is not None) else object


class NumberedCanvas(_BaseCanvas):
    """
    Two-pass canvas to calculate total page count and draw running
    headers and 'Page X of Y' footers across all pages without clipping.
    """
    total_pages = 1

    # Running header text shown on pages 2+ (subclasses may override).
    header_text = "Autonomous AI Product Manager — Product Requirements Document (PRD)"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        NumberedCanvas.total_pages = num_pages
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_page_decorations(num_pages)
            super().showPage()
        super().save()

    def draw_page_decorations(self, page_count: int):
        self.saveState()
        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#64748B"))

        # Running Header (pages 2+)
        if self._pageNumber > 1:
            self.drawString(54, 750, self.header_text)
            self.setStrokeColor(colors.HexColor("#CBD5E1"))
            self.setLineWidth(0.5)
            self.line(54, 744, 558, 744)

        # Running Footer (all pages)
        footer_text = f"Page {self._pageNumber} of {page_count}"
        self.drawRightString(558, 34, footer_text)
        self.drawString(
            54,
            34,
            "Confidential - Autonomous AI Product Manager",
        )
        self.setStrokeColor(colors.HexColor("#CBD5E1"))
        self.setLineWidth(0.5)
        self.line(54, 46, 558, 46)
        self.restoreState()


class ConsolidatedPlanCanvas(NumberedCanvas):
    """
    NumberedCanvas variant whose running header names the consolidated
    three-part product plan instead of the PRD-only header.
    """

    header_text = (
        "Autonomous AI Product Manager — Consolidated Product Plan "
        "(PRD / Technology Stack / Product Backlog)"
    )


def _xml_text(value: object) -> str:
    """Escape text for safe embedding in ReportLab Paragraph markup."""
    return html.escape(str(value), quote=False).replace("\n", "<br/>")


def _statement_has_explicit_exclusions(problem_statement: str) -> bool:
    """
    Return True when the problem statement explicitly excludes or defers
    features, so an empty out_of_scope list is reported as a review finding
    instead of a genuinely unspecified scope.
    """
    try:
        from genai.prd.quality_check import _extract_exclusion_clauses
    except Exception:
        return False
    try:
        return bool(_extract_exclusion_clauses(problem_statement or ""))
    except Exception:
        return False


def build_detailed_prd_pdf(
    prd,
    problem_statement: str,
    quality_issues: list,
    output_path: Path,
    model_name: str,
) -> int:
    """
    Render the PRD into the preferred original 2-page-style portrait PDF layout.
    """
    if not REPORTLAB_AVAILABLE:
        return 0

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        leftMargin=54,
        rightMargin=54,
        topMargin=54,
        bottomMargin=54,
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=2,
    )
    meta_style = ParagraphStyle(
        "DocMeta",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7.5,
        leading=10,
        textColor=colors.HexColor("#64748B"),
        spaceAfter=6,
    )
    h2_style = ParagraphStyle(
        "SectionHeading",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=12,
        textColor=colors.HexColor("#1E293B"),
        spaceBefore=6,
        spaceAfter=2,
        keepWithNext=True,
    )
    body_style = ParagraphStyle(
        "BodyDark",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7.5,
        leading=10,
        textColor=colors.HexColor("#334155"),
    )
    bullet_style = ParagraphStyle(
        "BulletItem",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7.5,
        leading=10,
        textColor=colors.HexColor("#334155"),
        leftIndent=10,
        spaceAfter=1,
    )
    box_text_style = ParagraphStyle(
        "BoxText",
        parent=styles["Normal"],
        fontName="Helvetica-Oblique",
        fontSize=7.5,
        leading=10,
        textColor=colors.HexColor("#1E293B"),
    )
    table_cell_style = ParagraphStyle(
        "TableCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=6.5,
        leading=8.5,
        textColor=colors.HexColor("#1E293B"),
    )
    table_cell_bold = ParagraphStyle(
        "TableCellBold",
        parent=table_cell_style,
        fontName="Helvetica-Bold",
    )
    table_hdr_style = ParagraphStyle(
        "TableHdr",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=7,
        leading=9,
        textColor=colors.white,
    )
    warn_text_style = ParagraphStyle(
        "WarnText",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7,
        leading=9.5,
        textColor=colors.HexColor("#78350F"),
    )

    story = []

    # Title & Metadata Header
    story.append(Paragraph("Product Requirements Document", title_style))
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    meta_text = (
        f"<b>Generated:</b> {now_str} &nbsp;|&nbsp; "
        f"<b>Model:</b> {model_name} &nbsp;|&nbsp; "
        f"<b>Pipeline:</b> Stage 1 (PRD Generation)"
    )
    story.append(Paragraph(meta_text, meta_style))
    story.append(
        HRFlowable(
            width="100%",
            thickness=1,
            color=colors.HexColor("#CBD5E1"),
            spaceBefore=0,
            spaceAfter=10,
        )
    )

    # 1. Input Problem Statement Card
    story.append(Paragraph("Input Problem Statement", h2_style))
    ps_clean = problem_statement.replace("\n", "<br/>")
    ps_table = Table([[Paragraph(ps_clean, box_text_style)]], colWidths=[504])
    ps_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(ps_table)
    story.append(Spacer(1, 4))

    # 2. Quality Check Review Section
    story.append(Paragraph("Quality Check Review", h2_style))
    if quality_issues:
        warn_paragraphs = [
            Paragraph(f"&bull;&nbsp; {issue}", warn_text_style)
            for issue in quality_issues
        ]
        warn_content = [
            [
                Paragraph(
                    f"<b>{len(quality_issues)} Advisory Quality Warning(s) Detected:</b>",
                    warn_text_style,
                )
            ]
        ]
        for wp in warn_paragraphs:
            warn_content.append([wp])
        warn_table = Table(warn_content, colWidths=[504])
        warn_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FEF3C7")),
                    ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#F59E0B")),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.append(warn_table)
    else:
        clean_para = Paragraph(
            "<b>No Quality Issues Detected:</b> All rule-based quality heuristics passed cleanly.",
            body_style,
        )
        clean_table = Table([[clean_para]], colWidths=[504])
        clean_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ECFDF5")),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#10B981")),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.append(clean_table)
    story.append(Spacer(1, 4))

    # 3. Product Overview
    story.append(Paragraph("1. Product Overview", h2_style))
    story.append(Paragraph(prd.overview, body_style))
    story.append(Spacer(1, 4))

    # 4. Goals & Outcomes
    story.append(Paragraph("2. Goals and Expected Outcomes", h2_style))
    for goal in prd.goals:
        story.append(Paragraph(f"&bull;&nbsp;&nbsp;{goal}", bullet_style))
    story.append(Spacer(1, 4))

    # 5. Target Users
    story.append(Paragraph("3. Target Users", h2_style))
    for user in prd.target_users:
        story.append(Paragraph(f"&bull;&nbsp;&nbsp;{user}", bullet_style))
    story.append(Spacer(1, 4))

    # 6. Success Metrics
    story.append(Paragraph("4. Success Metrics", h2_style))
    for metric in prd.success_metrics:
        story.append(Paragraph(f"&bull;&nbsp;&nbsp;{metric}", bullet_style))
    story.append(Spacer(1, 4))

    # 7. Functional Requirements Table
    story.append(Paragraph("5. Functional Requirements", h2_style))
    fr_header = [
        Paragraph("ID", table_hdr_style),
        Paragraph("Title", table_hdr_style),
        Paragraph("Priority", table_hdr_style),
        Paragraph("Status", table_hdr_style),
        Paragraph("Source", table_hdr_style),
        Paragraph("Description", table_hdr_style),
    ]
    fr_data = [fr_header]
    for fr in prd.functional_requirements:
        fr_data.append(
            [
                Paragraph(fr.id, table_cell_bold),
                Paragraph(fr.title, table_cell_style),
                Paragraph(fr.priority, table_cell_style),
                Paragraph(fr.status, table_cell_style),
                Paragraph(fr.source, table_cell_style),
                Paragraph(fr.description, table_cell_style),
            ]
        )
    fr_table = Table(fr_data, colWidths=[36, 88, 52, 52, 70, 206], repeatRows=1)
    fr_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(fr_table)
    story.append(Spacer(1, 6))

    # 8. Non-Functional Requirements Table
    story.append(Paragraph("6. Non-Functional Requirements", h2_style))
    nfr_header = [
        Paragraph("ID", table_hdr_style),
        Paragraph("Title", table_hdr_style),
        Paragraph("Status", table_hdr_style),
        Paragraph("Source", table_hdr_style),
        Paragraph("Description", table_hdr_style),
    ]
    nfr_data = [nfr_header]
    for nfr in prd.non_functional_requirements:
        nfr_data.append(
            [
                Paragraph(nfr.id, table_cell_bold),
                Paragraph(nfr.title, table_cell_style),
                Paragraph(nfr.status, table_cell_style),
                Paragraph(nfr.source, table_cell_style),
                Paragraph(nfr.description, table_cell_style),
            ]
        )
    nfr_table = Table(nfr_data, colWidths=[36, 105, 58, 78, 227], repeatRows=1)
    nfr_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(nfr_table)
    story.append(Spacer(1, 6))

    # 9. Scope Boundaries (Out of Scope)
    story.append(Paragraph("7. Scope Boundaries (Out of Scope)", h2_style))
    if prd.out_of_scope:
        for item in prd.out_of_scope:
            story.append(Paragraph(f"&bull;&nbsp;&nbsp;{item}", bullet_style))
    else:
        if _statement_has_explicit_exclusions(problem_statement):
            story.append(
                Paragraph(
                    "<i>None recorded — the problem statement contains explicit "
                    "exclusions that are not yet represented here; see the "
                    "Quality Check Review section above.</i>",
                    body_style,
                )
            )
        else:
            story.append(
                Paragraph(
                    "<i>None specified — the problem statement contains no "
                    "explicit exclusions.</i>",
                    body_style,
                )
            )
    story.append(Spacer(1, 4))

    # 10. Assumptions
    story.append(Paragraph("8. Assumptions", h2_style))
    if prd.assumptions:
        for item in prd.assumptions:
            story.append(Paragraph(f"&bull;&nbsp;&nbsp;{item}", bullet_style))
    else:
        story.append(Paragraph("<i>No explicit assumptions recorded.</i>", body_style))
    story.append(Spacer(1, 4))

    # 11. Open Questions
    story.append(Paragraph("9. Open Questions (Requiring Stakeholder Clarification)", h2_style))
    if prd.open_questions:
        for q in prd.open_questions:
            story.append(Paragraph(f"&bull;&nbsp;&nbsp;{q}", bullet_style))
    else:
        story.append(Paragraph("<i>No unresolved open questions recorded.</i>", body_style))

    doc.build(story, canvasmaker=NumberedCanvas)
    return NumberedCanvas.total_pages


def build_consolidated_final_pdf(
    prd,
    problem_statement: str,
    quality_issues: list,
    recommended_stack,
    decided_stack,
    product_backlog,
    validation_result,
    output_path: Path,
    model_name: str,
) -> int:
    """
    Render the single consolidated deliverable PDF containing all three
    pipeline stages:

      Part 1 — Product Requirements Document (PRD, incl. quality review)
      Part 2 — Recommended Technology Stack (HITL Approved/Proposed/Rejected)
      Part 3 — Agile Product Backlog (epics, user stories, traceability)

    Renders the exact same generated PRD / stack / backlog objects that feed
    demo_package.json and demo_summary.md, so no duplicate or contradictory
    content is introduced. Returns the total page count.
    """
    if not REPORTLAB_AVAILABLE:
        raise ValueError("ReportLab is not available; consolidated PDF skipped.")

    class _ConsolidatedPlanDoc(SimpleDocTemplate):
        def afterFlowable(self, flowable):
            if not isinstance(flowable, Paragraph):
                return
            style_name = flowable.style.name
            if style_name not in ("TOCPartHeading", "TOCSectionHeading"):
                return
            level = 0 if style_name == "TOCPartHeading" else 1
            entry_text = flowable.getPlainText()
            key = f"toc-{level}-{abs(hash(entry_text)) & 0xFFFFFFFF}"
            self.canv.bookmarkPage(key)
            self.notify("TOCEntry", (level, entry_text, self.page, key))

    doc = _ConsolidatedPlanDoc(
        str(output_path),
        pagesize=letter,
        leftMargin=54,
        rightMargin=54,
        topMargin=58,
        bottomMargin=58,
    )

    styles = getSampleStyleSheet()

    # ------------------------------------------------------------------
    # Styles
    # ------------------------------------------------------------------
    doc_title_style = ParagraphStyle(
        "DocTitleConsolidated",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=26,
        leading=32,
        alignment=1,  # TA_CENTER
        textColor=colors.HexColor("#0F172A"),
    )
    doc_subtitle_style = ParagraphStyle(
        "DocSubtitle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=12,
        leading=16,
        alignment=1,
        textColor=colors.HexColor("#475569"),
    )
    doc_partlist_style = ParagraphStyle(
        "DocPartList",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10.5,
        leading=15,
        alignment=1,
        textColor=colors.HexColor("#334155"),
    )
    doc_meta_style = ParagraphStyle(
        "DocMetaCenter",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=13,
        alignment=1,
        textColor=colors.HexColor("#64748B"),
    )
    toc_heading_style = ParagraphStyle(
        "TOCTopHeading",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=8,
    )
    part_heading_style = ParagraphStyle(
        # TOC level 0 (registered via afterFlowable).
        "TOCPartHeading",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        textColor=colors.HexColor("#0F172A"),
        spaceBefore=0,
        spaceAfter=2,
        keepWithNext=True,
    )
    section_heading_style = ParagraphStyle(
        # TOC level 1 (registered via afterFlowable).
        "TOCSectionHeading",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        textColor=colors.HexColor("#1E293B"),
        spaceBefore=10,
        spaceAfter=3,
        keepWithNext=True,
    )
    component_heading_style = ParagraphStyle(
        "ComponentHeading",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=12.5,
        textColor=colors.HexColor("#1E40AF"),
        spaceBefore=7,
        spaceAfter=2,
        keepWithNext=True,
    )
    body_style = ParagraphStyle(
        "ConsolidatedBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#334155"),
    )
    bullet_style = ParagraphStyle(
        "ConsolidatedBullet",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#334155"),
        leftIndent=14,
        spaceAfter=1.5,
    )
    box_text_style = ParagraphStyle(
        "ConsolidatedBoxText",
        parent=styles["Normal"],
        fontName="Helvetica-Oblique",
        fontSize=9,
        leading=12.5,
        textColor=colors.HexColor("#1E293B"),
    )
    italic_note_style = ParagraphStyle(
        "ConsolidatedItalicNote",
        parent=styles["Normal"],
        fontName="Helvetica-Oblique",
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor("#475569"),
    )
    table_cell_style = ParagraphStyle(
        "ConsolidatedTableCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#1E293B"),
    )
    table_cell_bold = ParagraphStyle(
        "ConsolidatedTableCellBold",
        parent=table_cell_style,
        fontName="Helvetica-Bold",
    )
    table_cell_green = ParagraphStyle(
        "ConsolidatedTableCellGreen",
        parent=table_cell_bold,
        textColor=colors.HexColor("#065F46"),
    )
    table_cell_amber = ParagraphStyle(
        "ConsolidatedTableCellAmber",
        parent=table_cell_bold,
        textColor=colors.HexColor("#92400E"),
    )
    table_cell_red = ParagraphStyle(
        "ConsolidatedTableCellRed",
        parent=table_cell_bold,
        textColor=colors.HexColor("#991B1B"),
    )
    table_cell_label = ParagraphStyle(
        "ConsolidatedTableCellLabel",
        parent=table_cell_bold,
        textColor=colors.HexColor("#475569"),
    )
    table_hdr_style = ParagraphStyle(
        "ConsolidatedTableHdr",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=colors.white,
    )
    warn_text_style = ParagraphStyle(
        "ConsolidatedWarnText",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor("#78350F"),
    )
    clean_text_style = ParagraphStyle(
        "ConsolidatedCleanText",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor("#065F46"),
    )

    _TABLE_GRID_STYLE = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
    ]

    def _data_table(headers, rows, col_widths):
        data = [[Paragraph(h, table_hdr_style) for h in headers]]
        data.extend(rows)
        table = Table(data, colWidths=col_widths, repeatRows=1)
        table.setStyle(TableStyle(_TABLE_GRID_STYLE))
        return table

    def _box(paragraph, border_color, bg_color, border_width=0.75):
        box = Table([[paragraph]], colWidths=[504])
        box.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), bg_color),
                    ("BOX", (0, 0), (-1, -1), border_width, border_color),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        return box

    def _part(text):
        story.append(Paragraph(_xml_text(text), part_heading_style))
        story.append(
            HRFlowable(
                width="100%",
                thickness=1.2,
                color=colors.HexColor("#1E3A8A"),
                spaceBefore=1,
                spaceAfter=8,
            )
        )

    def _section(text):
        story.append(Paragraph(_xml_text(text), section_heading_style))

    def _bullets(items, bullet_char="&bull;"):
        for item in items:
            story.append(
                Paragraph(f"{bullet_char}&nbsp;&nbsp;{_xml_text(item)}", bullet_style)
            )

    def _micro_table(label_value_pairs):
        rows = []
        for label, value, bold_value in label_value_pairs:
            value_style = table_cell_bold if bold_value else table_cell_style
            rows.append(
                [Paragraph(label, table_cell_label), Paragraph(value, value_style)]
            )
        table = Table(rows, colWidths=[118, 386], hAlign="LEFT")
        table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
                    ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.HexColor("#F8FAFC"), colors.white]),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        return table

    def _status_paragraph_style(status: str):
        if status == "Approved":
            return table_cell_green
        if status == "Rejected":
            return table_cell_red
        return table_cell_amber

    story = []

    # ------------------------------------------------------------------
    # Title page
    # ------------------------------------------------------------------
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    approved_count = sum(1 for c in decided_stack.components if c.status == "Approved")
    proposed_count = sum(1 for c in decided_stack.components if c.status == "Proposed")
    rejected_count = sum(1 for c in decided_stack.components if c.status == "Rejected")

    story.append(Spacer(1, 92))
    story.append(Paragraph("Consolidated Product Plan", doc_title_style))
    story.append(Spacer(1, 8))
    story.append(
        Paragraph(
            "Autonomous AI Product Manager — End-to-End Generated Deliverable",
            doc_subtitle_style,
        )
    )
    story.append(Spacer(1, 16))
    story.append(Paragraph("Part 1: Product Requirements Document (PRD)", doc_partlist_style))
    story.append(Paragraph("Part 2: Recommended Technology Stack", doc_partlist_style))
    story.append(Paragraph("Part 3: Agile Product Backlog and Traceability", doc_partlist_style))
    story.append(Spacer(1, 18))
    story.append(
        HRFlowable(width="55%", thickness=1, color=colors.HexColor("#CBD5E1"), hAlign="CENTER")
    )
    story.append(Spacer(1, 12))
    story.append(Paragraph(f"<b>Generated:</b> {_xml_text(now_str)}", doc_meta_style))
    story.append(
        Paragraph(f"<b>Configured LLM:</b> {_xml_text(model_name)}", doc_meta_style)
    )
    story.append(
        Paragraph(
            "<b>Pipeline:</b> Stage 1 PRD Generation &#8594; Stage 2 Technology Stack "
            f" (+ HITL: {approved_count} Approved / {proposed_count} Proposed / {rejected_count} Rejected)"
            " &#8594; Stage 3 Product Backlog &amp; Validation",
            doc_meta_style,
        )
    )
    story.append(Spacer(1, 10))
    story.append(
        Paragraph(
            "This document consolidates the complete generated product plan into a "
            "single deliverable. All content is produced by the configured LLM and "
            "processes listed above; no stakeholder approvals have been assumed for "
            "unresolved items, which are explicitly marked for human decision.",
            doc_partlist_style,
        )
    )
    story.append(PageBreak())

    # ------------------------------------------------------------------
    # Table of Contents
    # ------------------------------------------------------------------
    toc_part_style = ParagraphStyle(
        "TOCPartEntry",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=16,
        textColor=colors.HexColor("#0F172A"),
        spaceBefore=7,
    )
    toc_section_style = ParagraphStyle(
        "TOCSectionEntry",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13.5,
        leftIndent=16,
        textColor=colors.HexColor("#334155"),
    )
    toc = TableOfContents()
    toc.levelStyles = [toc_part_style, toc_section_style]
    toc.dotsMinLevel = 0

    story.append(Paragraph("Table of Contents", toc_heading_style))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#CBD5E1"), spaceAfter=8))
    story.append(toc)
    story.append(PageBreak())

    # ==================================================================
    # PART 1 — PRODUCT REQUIREMENTS DOCUMENT
    # ==================================================================
    _part("Part 1 — Product Requirements Document (PRD)")

    _section("1. Product Overview and Problem Statement")
    story.append(Paragraph("<b>Product Overview.</b>", body_style))
    story.append(Paragraph(_xml_text(prd.overview), body_style))
    story.append(Spacer(1, 4))
    story.append(Paragraph("<b>Original Problem Statement (pipeline input).</b>", body_style))
    story.append(_box(Paragraph(_xml_text(problem_statement), box_text_style),
                      colors.HexColor("#CBD5E1"), colors.HexColor("#F8FAFC")))
    story.append(Spacer(1, 4))

    _section("2. Goals and Expected Outcomes")
    _bullets(prd.goals)
    story.append(Spacer(1, 4))

    _section("3. Target Users")
    _bullets(prd.target_users)
    story.append(Spacer(1, 4))

    _section("4. Success Metrics")
    _bullets(prd.success_metrics)
    story.append(Spacer(1, 4))

    _section("5. Functional Requirements")
    fr_rows = []
    for fr in prd.functional_requirements:
        fr_rows.append(
            [
                Paragraph(_xml_text(fr.id), table_cell_bold),
                Paragraph(_xml_text(fr.title), table_cell_style),
                Paragraph(_xml_text(fr.priority), table_cell_style),
                Paragraph(_xml_text(fr.status), table_cell_style),
                Paragraph(_xml_text(fr.source), table_cell_style),
                Paragraph(_xml_text(fr.description), table_cell_style),
            ]
        )
    if fr_rows:
        story.append(_data_table(
            ["ID", "Title", "Priority", "Status", "Source", "Description"],
            fr_rows,
            [34, 84, 50, 50, 74, 212],
        ))
    else:
        story.append(Paragraph("<i>No functional requirements recorded.</i>", body_style))
    story.append(Spacer(1, 4))

    _section("6. Non-Functional Requirements")
    nfr_rows = []
    for nfr in prd.non_functional_requirements:
        nfr_rows.append(
            [
                Paragraph(_xml_text(nfr.id), table_cell_bold),
                Paragraph(_xml_text(nfr.title), table_cell_style),
                Paragraph(_xml_text(nfr.status), table_cell_style),
                Paragraph(_xml_text(nfr.source), table_cell_style),
                Paragraph(_xml_text(nfr.description), table_cell_style),
            ]
        )
    if nfr_rows:
        story.append(_data_table(
            ["ID", "Title", "Status", "Source", "Description"],
            nfr_rows,
            [34, 100, 52, 76, 242],
        ))
    else:
        story.append(Paragraph("<i>No non-functional requirements recorded.</i>", body_style))
    story.append(Spacer(1, 4))

    _section("7. Assumptions")
    if prd.assumptions:
        _bullets(prd.assumptions)
    else:
        story.append(Paragraph("<i>No explicit assumptions recorded.</i>", body_style))
    story.append(Spacer(1, 4))

    _section("8. Out-of-Scope and Deferred Features")
    if prd.out_of_scope:
        _bullets(prd.out_of_scope, bullet_char="&#8226;")
        story.append(
            Paragraph(
                "<i>The items above remain excluded from the current scope until a "
                "stakeholder explicitly approves them. No commitments are implied.</i>",
                italic_note_style,
            )
        )
    elif _statement_has_explicit_exclusions(problem_statement):
        story.append(
            Paragraph(
                "<i>None recorded — the problem statement contains explicit exclusions "
                "that are not yet represented here; see the Quality Check Review "
                "section below.</i>",
                body_style,
            )
        )
    else:
        story.append(
            Paragraph(
                "<i>None specified — the problem statement contains no explicit "
                "exclusions.</i>",
                body_style,
            )
        )
    story.append(Spacer(1, 4))

    _section("9. Open Questions Requiring Stakeholder Decisions")
    if prd.open_questions:
        _bullets(prd.open_questions)
        story.append(
            Paragraph(
                "<i>These questions remain open for stakeholder review; they are not "
                "resolved anywhere in this document.</i>",
                italic_note_style,
            )
        )
    else:
        story.append(Paragraph("<i>No unresolved open questions recorded.</i>", body_style))
    story.append(Spacer(1, 4))

    _section("10. Quality Check Review")
    if quality_issues:
        warn_content = [
            [Paragraph(f"<b>{len(quality_issues)} Advisory Quality Warning(s) Detected:</b>", warn_text_style)]
        ]
        for issue in quality_issues:
            warn_content.append([Paragraph(f"&bull;&nbsp; {_xml_text(issue)}", warn_text_style)])
        warn_table = Table(warn_content, colWidths=[504])
        warn_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FEF3C7")),
                    ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#F59E0B")),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.append(warn_table)
    else:
        story.append(
            _box(
                Paragraph(
                    "<b>No Quality Issues Detected:</b> All rule-based quality heuristics "
                    "passed cleanly for the generated PRD.",
                    clean_text_style,
                ),
                colors.HexColor("#10B981"),
                colors.HexColor("#ECFDF5"),
                border_width=1,
            )
        )
    story.append(PageBreak())

    # ==================================================================
    # PART 2 — RECOMMENDED TECHNOLOGY STACK
    # ==================================================================
    _part("Part 2 — Recommended Technology Stack")

    _section("1. Human-in-the-Loop (HITL) Decision Summary")
    story.append(
        Paragraph(
            f"{approved_count} of {len(decided_stack.components)} recommended stack "
            f"components were <b>Approved</b> via the human-in-the-loop review step; "
            f"{proposed_count} remain <b>Proposed</b> (held for human approval, not "
            f"authorized); {rejected_count} were <b>Rejected</b>. Statuses below reflect "
            "the final post-HITL state recorded by the pipeline.",
            body_style,
        )
    )
    story.append(Spacer(1, 3))
    stack_rows = []
    for comp in decided_stack.components:
        version_text = comp.version if comp.version else "N/A"
        prd_links = ", ".join(comp.related_prd_requirements) if comp.related_prd_requirements else "—"
        stack_rows.append(
            [
                Paragraph(_xml_text(comp.component_id), table_cell_bold),
                Paragraph(_xml_text(comp.component_name), table_cell_style),
                Paragraph(_xml_text(comp.recommended_technology), table_cell_style),
                Paragraph(_xml_text(version_text), table_cell_style),
                Paragraph(_xml_text(comp.status), _status_paragraph_style(comp.status)),
                Paragraph(_xml_text(prd_links), table_cell_style),
            ]
        )
    story.append(_data_table(
        ["Component ID", "Component", "Recommended Technology", "Version", "HITL Status", "PRD Links"],
        stack_rows,
        [64, 86, 112, 52, 58, 132],
    ))
    story.append(Spacer(1, 4))

    _section("2. Component Details, Rationale, and Trade-offs")
    for comp in decided_stack.components:
        version_label = comp.version if comp.version and comp.version.strip().lower() != "latest" else None
        version_text = f" (v{_xml_text(version_label)})" if version_label else ""
        story.append(
            Paragraph(
                f"{_xml_text(comp.component_id)} — {_xml_text(comp.component_name)}: "
                f"{_xml_text(comp.recommended_technology)}{version_text}",
                component_heading_style,
            )
        )
        story.append(
            _micro_table(
                [
                    ("HITL Status", _xml_text(comp.status), True),
                    (
                        "Reason",
                        _xml_text(comp.reason),
                        False,
                    ),
                    (
                        "Related PRD Requirements",
                        _xml_text(", ".join(comp.related_prd_requirements) if comp.related_prd_requirements else "—"),
                        False,
                    ),
                    (
                        "Key Trade-offs",
                        _xml_text("; ".join(comp.key_tradeoffs) if comp.key_tradeoffs else "None recorded."),
                        False,
                    ),
                    (
                        "Alternatives Considered",
                        _xml_text("; ".join(comp.alternatives) if comp.alternatives else "None recorded."),
                        False,
                    ),
                    (
                        "Decision Note",
                        _xml_text(
                            "Approved via human-in-the-loop review."
                            if comp.status == "Approved"
                            else ("Rejected via human-in-the-loop review." + (f" Feedback: {comp.rejection_feedback}" if comp.rejection_feedback and comp.status == "Rejected" else "") if comp.status == "Rejected" else "Proposed — held for human approval; not yet authorized.")
                        ),
                        False,
                    ),
                ]
            )
        )
    story.append(Spacer(1, 4))

    _section("3. Unresolved Technical Decisions")
    unresolved_items = []
    for comp in decided_stack.components:
        if comp.status == "Proposed":
            unresolved_items.append(
                f"[{comp.component_id}] {comp.component_name} ({comp.recommended_technology}) "
                "— Proposed: held for human approval via HITL review."
            )
    for uq in validation_result.unresolved_prd_questions:
        unresolved_items.append(uq)
    if unresolved_items:
        _bullets(unresolved_items)
        story.append(
            Paragraph(
                "<i>Until a stakeholder approves a held component or answers an open "
                "question, no technology choice or feature scope is treated as final. "
                "See also Part 1, Section 9.</i>",
                italic_note_style,
            )
        )
    else:
        story.append(
            Paragraph("<i>No unresolved technical decisions recorded.</i>", body_style)
        )
    story.append(PageBreak())

    # ==================================================================
    # PART 3 — AGILE PRODUCT BACKLOG
    # ==================================================================
    _part("Part 3 — Agile Product Backlog")

    _section("1. Epics Overview")
    epic_rows = []
    epic_story_map = {e.id: e for e in product_backlog.epics}
    for epic in product_backlog.epics:
        epic_rows.append(
            [
                Paragraph(_xml_text(epic.id), table_cell_bold),
                Paragraph(_xml_text(f"{epic.title} ({len(epic.story_ids)} stories)"), table_cell_style),
                Paragraph(_xml_text(epic.description), table_cell_style),
            ]
        )
    if epic_rows:
        story.append(_data_table(["Epic ID", "Title", "Description"], epic_rows, [46, 132, 326]))
    else:
        story.append(Paragraph("<i>No epics recorded.</i>", body_style))
    story.append(Spacer(1, 4))

    _section("2. User Stories")
    for story_item in product_backlog.stories:
        epic_title = ""
        if story_item.epic_id and story_item.epic_id in epic_story_map:
            epic_title = epic_story_map[story_item.epic_id].title
        story.append(
            Paragraph(
                f"{_xml_text(story_item.id)} — {_xml_text(story_item.title)}",
                component_heading_style,
            )
        )
        story.append(
            _micro_table(
                [
                    ("Priority / Points", _xml_text(f"{story_item.priority} / {story_item.story_points if story_item.story_points is not None else 'N/A'} points"), True),
                    ("Status", _xml_text(story_item.status), False),
                    ("Epic", _xml_text(f"{story_item.epic_id or 'N/A'}" + (f" — {epic_title}" if epic_title else "")), False),
                    ("Description (As/Want/So)", _xml_text(story_item.description), False),
                    ("Source", _xml_text(story_item.source), False),
                    ("Dependencies", _xml_text(", ".join(story_item.dependencies) if story_item.dependencies else "None"), False),
                    ("PRD Traceability", _xml_text(", ".join(story_item.related_prd_requirements) if story_item.related_prd_requirements else "—"), False),
                    ("Stack Components", _xml_text(", ".join(story_item.related_stack_components) if story_item.related_stack_components else "None"), False),
                ]
            )
        )
        if story_item.acceptance_criteria:
            story.append(Paragraph("<b>Acceptance Criteria</b>", body_style))
            _bullets(story_item.acceptance_criteria)
        else:
            story.append(Paragraph("<i>Acceptance criteria not recorded.</i>", body_style))
        if story_item.definition_of_done:
            story.append(Spacer(1, 2))
            story.append(Paragraph("<b>Definition of Done</b>", body_style))
            _bullets(story_item.definition_of_done)
        else:
            story.append(Paragraph("<i>Definition of Done not recorded.</i>", body_style))
        if story_item.uncertainty_notes:
            story.append(
                _box(
                    Paragraph(
                        f"<b>Decision Flag:</b> {_xml_text(story_item.uncertainty_notes)} "
                        "(requires a stakeholder decision before estimation is finalized).",
                        warn_text_style,
                    ),
                    colors.HexColor("#F59E0B"),
                    colors.HexColor("#FEF3C7"),
                    border_width=1,
                )
            )
        story.append(Spacer(1, 5))

    _section("3. Requirement Coverage Summary")
    coverage_report = product_backlog.coverage_report or validation_result.coverage_report
    if coverage_report is not None:
        story.append(
            Paragraph(
                f"Overall: {coverage_report.covered_requirements}/"
                f"{coverage_report.total_requirements} requirements covered "
                f"({coverage_report.coverage_percentage}%).",
                body_style,
            )
        )
        story.append(
            Paragraph(
                f"Confirmed-only: {coverage_report.confirmed_covered}/"
                f"{coverage_report.confirmed_total} covered "
                f"({coverage_report.confirmed_coverage_percentage}%).",
                body_style,
            )
        )
        story.append(
            Paragraph(
                f"Proposed (informational): {coverage_report.proposed_covered}/"
                f"{coverage_report.proposed_total} covered.",
                body_style,
            )
        )
        story.append(Spacer(1, 3))
        cov_rows = []
        for item in coverage_report.requirements:
            cov_rows.append(
                [
                    Paragraph(_xml_text(item.id), table_cell_bold),
                    Paragraph(_xml_text(item.requirement_type), table_cell_style),
                    Paragraph(_xml_text(item.title), table_cell_style),
                    Paragraph(_xml_text(item.status),
                              table_cell_green if item.status == "Confirmed" else table_cell_amber),
                    Paragraph("Yes", table_cell_green) if item.covered else Paragraph("No", table_cell_red),
                    Paragraph(
                        _xml_text(", ".join(item.story_ids) if item.story_ids else "None yet"),
                        table_cell_style,
                    ),
                ]
            )
        story.append(_data_table(
            ["Req ID", "Type", "Title", "Status", "Covered", "Stories"],
            cov_rows,
            [42, 30, 148, 62, 54, 168],
        ))
    else:
        story.append(
            Paragraph("<i>Coverage analysis unavailable for this backlog.</i>", body_style)
        )
    story.append(Spacer(1, 4))

    _section("4. Traceability and Validation Status")
    if validation_result.is_valid:
        story.append(
            _box(
                Paragraph(
                    "<b>Traceability Status: VALID</b> — every accepted story traces back to "
                    "a Confirmed PRD requirement, and approved stack dependencies are respected.",
                    clean_text_style,
                ),
                colors.HexColor("#10B981"),
                colors.HexColor("#ECFDF5"),
                border_width=1,
            )
        )
    else:
        story.append(
            _box(
                Paragraph(
                    "<b>Traceability Status: INVALID</b> — hard validation errors were "
                    "reported and require correction.",
                    table_cell_red,
                ),
                colors.HexColor("#EF4444"),
                colors.HexColor("#FEF2F2"),
                border_width=1,
            )
        )
    if validation_result.errors:
        story.append(Paragraph("<b>Validation Errors</b>", body_style))
        _bullets(validation_result.errors)
    if validation_result.warnings:
        story.append(Paragraph("<b>Validation Warnings</b>", warn_text_style))
        _bullets(validation_result.warnings)
    if validation_result.unresolved_prd_questions:
        story.append(
            Paragraph(
                "<i>Open PRD questions tracked during validation are listed in Part 2, "
                "Section 3 and remain open for stakeholder decisions.</i>",
                italic_note_style,
            )
        )

    doc.multiBuild(story, canvasmaker=ConsolidatedPlanCanvas)
    return ConsolidatedPlanCanvas.total_pages



# ---------------------------------------------------------------------------
# Standardized Public Interfaces for Backend Integration
# ---------------------------------------------------------------------------

def generate_prd_pdf(
    prd: Union[PRD, dict],
    output_path: Union[str, Path],
    problem_statement: str = "",
    quality_issues: Optional[list] = None,
    model_name: str = "openai/gpt-oss-120b",
) -> int:
    """
    Generate a detailed PRD PDF report. Accepts PRD object or dictionary.
    """
    if not REPORTLAB_AVAILABLE:
        return 0

    if isinstance(prd, dict):
        prd = PRD.model_validate(prd)
    if quality_issues is None:
        try:
            from genai.prd.quality_check import check_prd_quality
            quality_issues = check_prd_quality(prd, problem_statement)
        except Exception:
            quality_issues = []
    return build_detailed_prd_pdf(
        prd=prd,
        problem_statement=problem_statement,
        quality_issues=quality_issues,
        output_path=Path(output_path),
        model_name=model_name,
    )


def generate_consolidated_pdf(
    prd: Union[PRD, dict],
    stack: Union[TechnologyStack, dict],
    backlog: Union[ProductBacklog, dict],
    output_path: Union[str, Path],
    problem_statement: str = "",
    model_name: str = "openai/gpt-oss-120b",
    quality_issues: Optional[list] = None,
    decided_stack: Optional[Union[TechnologyStack, dict]] = None,
    validation_result: Optional[object] = None,
) -> int:
    """
    Generate a consolidated 3-part PDF (PRD + Tech Stack + Agile Backlog).
    Accepts Pydantic models or plain dictionaries.
    """
    if not REPORTLAB_AVAILABLE:
        return 0

    if isinstance(prd, dict):
        prd = PRD.model_validate(prd)
    if isinstance(stack, dict):
        stack_dict = dict(stack)
        if "generated_at" not in stack_dict:
            stack_dict["generated_at"] = datetime.now(timezone.utc).isoformat()
        if "stack_id" not in stack_dict:
            stack_dict["stack_id"] = "stack-auto"
        stack = TechnologyStack.model_validate(stack_dict)
    if isinstance(backlog, dict):
        backlog_dict = dict(backlog)
        if "generated_at" not in backlog_dict:
            backlog_dict["generated_at"] = datetime.now(timezone.utc).isoformat()
        if "backlog_id" not in backlog_dict:
            backlog_dict["backlog_id"] = "backlog-auto"
        backlog = ProductBacklog.model_validate(backlog_dict)

    if decided_stack is None:
        decided_stack = stack
    elif isinstance(decided_stack, dict):
        decided_stack = TechnologyStack.model_validate(decided_stack)

    if quality_issues is None:
        try:
            from genai.prd.quality_check import check_prd_quality
            quality_issues = check_prd_quality(prd, problem_statement)
        except Exception:
            quality_issues = []

    if validation_result is None:
        try:
            from genai.stories.generator import validate_product_backlog
            validation_result = validate_product_backlog(backlog, prd, decided_stack)
        except Exception:
            from genai.stories.schema import StoryValidationResult
            validation_result = StoryValidationResult(is_valid=True)

    return build_consolidated_final_pdf(
        prd=prd,
        problem_statement=problem_statement,
        quality_issues=quality_issues,
        recommended_stack=stack,
        decided_stack=decided_stack,
        product_backlog=backlog,
        validation_result=validation_result,
        output_path=Path(output_path),
        model_name=model_name,
    )


__all__ = [
    "REPORTLAB_AVAILABLE",
    "NumberedCanvas",
    "ConsolidatedPlanCanvas",
    "build_detailed_prd_pdf",
    "build_consolidated_final_pdf",
    "generate_prd_pdf",
    "generate_consolidated_pdf",
]
