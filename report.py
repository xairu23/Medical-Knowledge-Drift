"""
report.py  —  turn audit.json into a browsable HTML dashboard.

Usage:
    python report.py              # reads audit.json, writes audit_report.html
    python report.py my_audit.json
"""

import json
import sys
import webbrowser
from pathlib import Path


STATUS_COLORS = {
    "identified":         "#16a34a",
    "possible":           "#ca8a04",
    "conflicting":        "#ea580c",
    "unresolved":         "#dc2626",
    "invalid_identifier": "#7c3aed",
}

STATUS_LABELS = {
    "identified":         "Identified",
    "possible":           "Possible",
    "conflicting":        "Conflicting",
    "unresolved":         "Unresolved",
    "invalid_identifier": "Invalid ID",
}

DRIFT_COLORS = {
    "NO_DRIFT":              "#16a34a",
    "UPDATED":               "#ca8a04",
    "PARTIALLY_OUTDATED":    "#ea580c",
    "CONTRADICTED":          "#dc2626",
    "INSUFFICIENT_EVIDENCE": "#475569",
}

DRIFT_LABELS = {
    "NO_DRIFT":              "No drift",
    "UPDATED":               "Updated",
    "PARTIALLY_OUTDATED":    "Partially outdated",
    "CONTRADICTED":          "Contradicted",
    "INSUFFICIENT_EVIDENCE": "Insufficient evidence",
}

PRIORITY_COLORS = {
    "NO_DRIFT":            "#16a34a",
    "LOW_PRIORITY":        "#475569",
    "REVIEW":              "#ca8a04",
    "HIGH_PRIORITY_REVIEW": "#dc2626",
}

CMP_ICON = {"match": "✓", "conflict": "✗", "unknown": "?"}
CMP_COL  = {"match": "#16a34a", "conflict": "#dc2626", "unknown": "#64748b"}

FIELD_NAMES = {"title": "title", "author": "first author", "year": "publication year", "journal": "journal name"}


def safe(v, fallback="—"):
    if v is None:
        return fallback
    s = str(v).strip()
    return s if s else fallback


def he(s) -> str:
    return (str(s)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("'", "&#39;"))


def _integrity_detail(integrity: dict) -> str:
    lines = []
    if integrity.get("retracted"):
        udoi = integrity.get("update_doi", "")
        lines.append(f'<div style="color:#fca5a5;font-weight:600">🔴 RETRACTED — this paper has been retracted.</div>')
        if udoi:
            lines.append(f'<div style="color:#94a3b8;font-size:12px">Retraction notice DOI: {he(udoi)}</div>')
    elif integrity.get("has_expression_of_concern"):
        lines.append('<div style="color:#fdba74;font-weight:600">🟠 Expression of concern has been issued for this paper.</div>')
    elif integrity.get("has_correction"):
        lines.append('<div style="color:#fcd34d;font-weight:600">🟡 A correction has been issued for this paper.</div>')
    else:
        lines.append('<div style="color:#16a34a;font-size:12px">✓ No retraction or correction found in CrossRef.</div>')

    doaj = integrity.get("journal_in_doaj")
    if doaj is True:
        lines.append('<div style="color:#16a34a;font-size:12px;margin-top:6px">✓ Journal is indexed in DOAJ (Directory of Open Access Journals).</div>')
    elif doaj is False:
        lines.append('<div style="color:#a5b4fc;font-size:12px;margin-top:6px">DOAJ indexing: not found. NOT a legitimacy signal on its own — DOAJ only covers open-access journals, so this is also true of every subscription journal (NEJM, The Lancet, etc.).</div>')
    else:
        lines.append('<div style="color:#64748b;font-size:12px;margin-top:6px">DOAJ: not checked (no journal name available).</div>')

    return "\n".join(lines)


CLAIM_COLORS = {
    "SUPPORTS":           "#16a34a",
    "PARTIALLY_SUPPORTS": "#ca8a04",
    "CONTRADICTS":        "#dc2626",
    "INSUFFICIENT":       "#64748b",
    "UNRELATED":          "#475569",
    "SKIPPED":            "#334155",
    "ERROR":              "#7c3aed",
    "UNKNOWN":            "#475569",
}

CLAIM_LABELS = {
    "SUPPORTS":           "✓ Supports",
    "PARTIALLY_SUPPORTS": "~ Partial",
    "CONTRADICTS":        "✗ Contradicts",
    "INSUFFICIENT":       "? Insufficient",
    "UNRELATED":          "≠ Unrelated",
    "SKIPPED":            "— Skipped",
    "ERROR":              "⚠ Error",
    "UNKNOWN":            "? Unknown",
}


def _claim_badge(claim_check: dict | None) -> str:
    if not claim_check:
        return ""
    v = claim_check.get("verdict", "UNKNOWN")
    color = CLAIM_COLORS.get(v, "#475569")
    label = CLAIM_LABELS.get(v, v)
    tip = he(claim_check.get("explanation", "")[:120])
    return (
        f'<span class="int-badge" style="background:{color};color:#fff;'
        f'border:none;cursor:default" title="LLM claim check: {tip}">'
        f'{label}</span>'
    )


def _detail_toggle(label: str, content: str) -> str:
    if not content:
        return ""
    return (
        f'<details style="margin-top:6px"><summary style="font-size:11px;color:#64748b;cursor:pointer">{he(label)}</summary>'
        f'<pre class="raw-pre" style="font-size:11px">{he(content)}</pre></details>'
    )


def _claim_check_detail(claim_check: dict | None) -> str:
    if not claim_check:
        return ""
    v       = claim_check.get("verdict", "UNKNOWN")
    expl    = claim_check.get("explanation", "")
    prov    = claim_check.get("provider", "")
    model   = claim_check.get("model")
    temp    = claim_check.get("temperature")
    color   = CLAIM_COLORS.get(v, "#475569")
    label   = CLAIM_LABELS.get(v, v)
    raw     = claim_check.get("raw_response", "")
    prompt  = claim_check.get("prompt_sent", "")
    model_line = f' · model: {he(model)} · temperature: {he(temp)}' if model else ""
    return f"""
    <div class="detail-heading" style="margin-top:14px">LLM claim check ({he(prov)}{model_line})</div>
    <div class="detail-section" style="margin-top:6px">
      <div style="font-weight:600;color:{color};margin-bottom:6px">{label}</div>
      <div style="font-size:13px;color:#cbd5e1">{he(expl)}</div>
      {_detail_toggle("Exact prompt sent to the model", prompt)}
      {_detail_toggle("Raw LLM response", raw)}
    </div>"""


def _drift_badge(drift: dict | None) -> str:
    if not drift:
        return ""
    priority = drift.get("clinical_priority", "LOW_PRIORITY")
    if priority == "NO_DRIFT" or priority == "LOW_PRIORITY":
        return ""  # don't clutter the row for the common/uninteresting case
    color = PRIORITY_COLORS.get(priority, "#475569")
    label = "Review" if priority == "REVIEW" else "High priority review"
    tip = he(drift.get("reason", "")[:150])
    return (
        f'<span class="int-badge" style="background:{color};color:#fff;'
        f'border:none;cursor:default" title="Knowledge drift: {tip}">{he(label)}</span>'
    )


def _drift_detail(drift: dict | None) -> str:
    if not drift:
        return ""
    verdict  = drift.get("llm_verdict", "INSUFFICIENT_EVIDENCE")
    color    = DRIFT_COLORS.get(verdict, "#475569")
    label    = DRIFT_LABELS.get(verdict, verdict)
    priority = drift.get("clinical_priority", "LOW_PRIORITY")
    pcolor   = PRIORITY_COLORS.get(priority, "#475569")

    sources_html = ""
    for src in drift.get("top_newer_sources", []):
        sources_html += (
            f'<div class="cand-block">'
            f'<div class="cand-src">{he(safe(src.get("type")))} · {he(safe(src.get("source")))} · {he(safe(src.get("year")))}</div>'
            f'<div class="cand-fields"><span>{he(safe(src.get("title")))}</span></div>'
            f'</div>'
        )
    if not sources_html:
        sources_html = '<div style="color:#64748b;font-size:12px">No newer evidence was found.</div>'

    old_pos = drift.get("old_position") or "—"
    new_pos = drift.get("new_position") or "—"
    sig     = drift.get("clinical_significance") or "—"
    reason  = drift.get("reason") or "—"
    model   = drift.get("model")
    temp    = drift.get("temperature")
    prompt  = drift.get("prompt_sent", "")
    raw     = drift.get("raw_response", "")
    model_line = f' · model: {he(model)} · temperature: {he(temp)}' if model else ""

    return f"""
    <div class="detail-heading" style="margin-top:14px">Knowledge drift check{model_line}</div>
    <div class="detail-section" style="margin-top:6px">
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px">
        <span class="badge" style="background:{color}">{he(label)}</span>
        <span class="badge" style="background:{pcolor}">{he(priority.replace('_',' ').title())}</span>
      </div>
      <div style="font-size:13px;color:#cbd5e1;margin-bottom:8px"><b>Original source said:</b> {he(old_pos)}</div>
      <div style="font-size:13px;color:#cbd5e1;margin-bottom:8px"><b>Newer evidence says:</b> {he(new_pos)}</div>
      <div style="font-size:13px;color:#cbd5e1;margin-bottom:8px"><b>Why:</b> {he(reason)}</div>
      <div style="font-size:13px;color:#cbd5e1;margin-bottom:10px"><b>Clinical significance:</b> {he(sig)}</div>
      <div class="detail-heading" style="margin-bottom:6px">Newer sources considered</div>
      {sources_html}
      {_detail_toggle("Exact prompt sent to the model", prompt)}
      {_detail_toggle("Raw LLM response", raw)}
    </div>"""


def _integrity_badges(integrity: dict) -> str:
    """Return HTML warning badges for retraction / correction / DOAJ status."""
    badges = ""
    if integrity.get("retracted"):
        badges += '<span class="int-badge ret" title="RETRACTED — this paper has been retracted">RETRACTED</span>'
    elif integrity.get("has_expression_of_concern"):
        badges += '<span class="int-badge eoc" title="Expression of concern issued for this paper">CONCERN</span>'
    elif integrity.get("has_correction"):
        badges += '<span class="int-badge cor" title="A correction has been issued for this paper">CORRECTED</span>'
    if integrity.get("journal_in_doaj") is False:
        badges += '<span class="int-badge doaj" title="Not indexed in DOAJ — NOT a legitimacy signal on its own, since DOAJ only covers open-access journals (every subscription journal, including NEJM/The Lancet, is also \'not indexed\')">DOAJ: NOT INDEXED</span>'
    return badges


def plain_explain(n, ec, res, cands, wr):
    """
    Build a plain-English explanation string for a single citation.
    Returned as a JS-safe string (will be embedded in a data attribute).
    """
    status  = res.get("status", "unresolved")
    title   = ec.get("title") or ec.get("url")
    doi     = ec.get("doi")
    pmid    = ec.get("pmid")
    authors = ec.get("authors", [])
    year    = ec.get("year") or ec.get("date")
    journal = ec.get("journal")

    lines = []

    # --- what we found in the Wikipedia citation ---
    have = []
    missing = []
    for label, val in [("title", title), ("authors", authors), ("year", year),
                       ("journal", journal), ("DOI", doi), ("PMID", pmid)]:
        if val and val != "—":
            have.append(label)
        else:
            missing.append(label)

    if have:
        lines.append(f"Wikipedia gives us: {', '.join(have)}.")
    if missing:
        lines.append(f"Missing from Wikipedia citation: {', '.join(missing)}.")

    lines.append("")  # blank line

    # --- what happened ---
    if status == "identified":
        if doi:
            lines.append("✓ We looked up the DOI and found the real paper. Everything checked out — no mismatches.")
        elif pmid:
            lines.append("✓ We looked up the PMID on PubMed and found the real paper. Everything checked out.")
        else:
            lines.append("✓ We searched by title and found exactly one paper that matched all fields.")

    elif status == "conflicting":
        lines.append("⚠ We found the paper (by DOI or PMID), but some info doesn't match between Wikipedia and the real paper:")
        for cand in cands:
            cmps = cand.get("comparisons", {})
            bad = [FIELD_NAMES.get(f, f) for f, v in cmps.items() if v == "conflict"]
            if bad:
                lines.append(f"  • Mismatch in: {', '.join(bad)}")
                lines.append(f"  (Source checked: {cand.get('source', '?')})")
        lines.append("This usually means the Wikipedia citation has a typo, wrong date, or slightly different title than the published version.")

    elif status == "possible":
        lines.append(f"~ We searched by title and found {len(cands)} papers that could be a match, but couldn't pick one with confidence.")
        lines.append("The citation might be correct, but we can't verify it automatically.")

    elif status == "unresolved":
        rtype = wr.get("reference_type", "")
        if rtype == "shortened_footnote_unparseable":
            lines.append("✗ This is a footnote shortcut (like {{sfn|Author|2020}}) that we couldn't parse.")
            lines.append("It points to a bibliography entry somewhere on the page, but we couldn't match it up.")
        elif not title and not doi and not pmid:
            lines.append("✗ We couldn't extract any useful info from this reference — no title, no DOI, no PMID.")
            lines.append("Without something to search for, we can't verify it at all.")
        else:
            lines.append("✗ We searched everywhere (Crossref, PubMed, Europe PMC) but couldn't find a paper that clearly matches.")
            if title:
                lines.append(f"We searched for the title: \"{title[:80]}{'…' if len(str(title)) > 80 else ''}\"")
            if not doi and not pmid:
                lines.append("No DOI or PMID was given, so we had to rely on title search only — which is less reliable.")

    elif status == "invalid_identifier":
        lines.append("✗ The citation contains a DOI or PMID, but it's formatted incorrectly or doesn't exist in the database.")

    return "\\n".join(lines)


def _external_sources_section(data: dict) -> str:
    """--review-url results: claim checks against arbitrary websites, plus
    any real citations found on those pages (linked or plain-text-parsed).
    Previously completely absent from this report despite being a major
    part of what the tool does."""
    reports = data.get("external_sources_audited", [])
    if not reports:
        return ""

    claims_by_url: dict = {}
    for c in data.get("external_source_claims", []):
        claims_by_url.setdefault(c.get("source_url"), []).append(c)
    linked_by_url: dict = {}
    for l in data.get("external_linked_citations", []):
        linked_by_url.setdefault(l.get("source_url"), []).append(l)

    blocks = []
    for r in reports:
        url = r.get("source_url")
        wb  = r.get("wayback_snapshot_url")
        blocks.append(
            f'<div class="detail-heading" style="margin-top:18px;font-size:14px">'
            f'<a href="{he(url)}" target="_blank" style="color:#60a5fa">{he(url)}</a></div>'
        )
        if wb:
            blocks.append(
                f'<div style="font-size:11px;color:#64748b;margin-bottom:8px">Wayback snapshot: '
                f'<a href="{he(wb)}" target="_blank" style="color:#94a3b8">{he(wb)}</a></div>'
            )

        for c in claims_by_url.get(url, []):
            cc    = c.get("claim_check") or {}
            v     = cc.get("verdict", "UNKNOWN")
            color = CLAIM_COLORS.get(v, "#475569")
            label = CLAIM_LABELS.get(v, v)
            quote = cc.get("supporting_quote", "")
            blocks.append(f"""
            <div class="cand-block">
              <div style="margin-bottom:4px"><span class="badge" style="background:{color}">{he(label)}</span></div>
              <div style="font-size:13px;color:#cbd5e1">{he(c.get("claim_text",""))}</div>
              <div style="font-size:12px;color:#94a3b8;margin-top:4px">{he(cc.get("explanation",""))}</div>
              {f'<div style="font-size:11px;color:#64748b;margin-top:4px;font-style:italic">"{he(quote)}"</div>' if quote else ""}
            </div>""")

        for l in linked_by_url.get(url, []):
            status = l.get("status", "unresolved")
            color  = STATUS_COLORS.get(status, "#475569")
            label  = STATUS_LABELS.get(status, status)
            method = l.get("extraction_method", "")
            desc   = l.get("title") or (f'{l.get("id_type","")}: {l.get("id_value","")}' if l.get("id_value") else l.get("raw_text", ""))
            blocks.append(f"""
            <div class="cand-block">
              <span class="badge" style="background:{color}">{he(label)}</span>
              <span style="font-size:11px;color:#64748b;margin-left:8px">[{he(method)}]</span>
              <span style="font-size:12px;color:#cbd5e1;margin-left:6px">{he((desc or "")[:120])}</span>
            </div>""")

    return f"""
<section>
  <h2>External sources audited (--review-url)</h2>
  <div class="detail-section" style="font-size:13px">
    {"".join(blocks)}
  </div>
</section>"""


def _unsourced_claims_section(data: dict) -> str:
    """Sentences with NO Wikipedia citation at all, checked independently
    against current literature. Same claim-check machinery as cited
    references, but there's no cited source to compare against — labeled
    as such, per unsourced_claims_note."""
    claims = data.get("unsourced_wikipedia_claims", [])
    if not claims:
        return ""

    note = data.get("unsourced_claims_note", "")
    blocks = []
    for c in claims:
        cc    = c.get("claim_check") or {}
        v     = cc.get("verdict", "UNKNOWN")
        color = CLAIM_COLORS.get(v, "#475569")
        label = CLAIM_LABELS.get(v, v)
        page  = c.get("wikipedia_page", "")
        blocks.append(f"""
        <div class="cand-block">
          <div style="margin-bottom:4px">
            <span class="badge" style="background:{color}">{he(label)}</span>
            <span style="font-size:11px;color:#64748b;margin-left:8px">{he(page)}</span>
          </div>
          <div style="font-size:13px;color:#cbd5e1">{he(c.get("claim_text",""))}</div>
          <div style="font-size:12px;color:#94a3b8;margin-top:4px">{he(cc.get("explanation",""))}</div>
        </div>""")

    return f"""
<section>
  <h2>Unfootnoted Wikipedia claims — checked against current literature</h2>
  <div style="font-size:12px;color:#64748b;margin-bottom:10px;max-width:900px">{he(note)}</div>
  <div class="detail-section" style="font-size:13px">
    {"".join(blocks)}
  </div>
</section>"""


def build_html(data: dict) -> str:
    meta  = data.get("audit_metadata", {})
    inp   = data.get("input", {})
    summ  = data.get("summary", {})
    types = data.get("reference_type_distribution", {})
    cites = data.get("citations", [])

    statuses   = ["identified", "possible", "conflicting", "unresolved",
                  "invalid_identifier"]
    donut_vals = [summ.get(s, 0) for s in statuses]
    donut_cols = [STATUS_COLORS[s] for s in statuses]
    donut_lbls = [STATUS_LABELS[s]  for s in statuses]
    type_names  = list(types.keys())
    type_counts = list(types.values())

    rows_html = []

    for c in cites:
        wr    = c.get("wikipedia_reference", {})
        ec    = c.get("extracted_citation", {})
        res   = c.get("resolution", {})
        srch  = c.get("search", {})
        cands = c.get("candidates", [])
        n     = c.get("citation_number", "?")
        page_name = c.get("wikipedia_page", "")

        integrity  = c.get("integrity", {})
        claim_check = c.get("claim_check")
        drift       = c.get("knowledge_drift")
        status = res.get("status", "unresolved")
        color  = STATUS_COLORS.get(status, "#475569")
        label  = STATUS_LABELS.get(status, status)

        title   = safe(ec.get("title") or ec.get("url"))
        authors = safe(", ".join(ec.get("authors", [])[:3]))
        year    = safe(ec.get("year") or ec.get("date"))
        journal = safe(ec.get("journal"))
        doi     = safe(ec.get("doi"))
        rtype   = safe(wr.get("reference_type"))
        reason  = safe(res.get("reason") or res.get("decision"))
        ncands  = safe(srch.get("candidate_count"))
        n_used  = safe(wr.get("in_text_citation_count"))
        raw     = safe(wr.get("raw_content", ""), "")

        title_short = he(title[:90] + ("…" if len(title) > 90 else ""))

        explain_text = plain_explain(n, ec, res, cands, wr)

        # ---- candidates detail ---------------------------------------------
        cands_html = ""
        for i, cand in enumerate(cands):
            csrc  = he(cand.get("source", "Unknown"))
            cmeta = cand.get("metadata", {})
            ccmp  = cand.get("comparisons", {})
            cmp_cells = ""
            for f in ["title", "author", "year", "journal"]:
                v   = ccmp.get(f, "unknown")
                ico = CMP_ICON.get(v, "?")
                col = CMP_COL.get(v, "#64748b")
                cmp_cells += (
                    f'<span class="cmp-pill" style="color:{col}" title="{f}: {v}">'
                    f'{ico} {f}</span>'
                )
            cands_html += f"""
            <div class="cand-block">
              <div class="cand-src">#{i+1} {csrc}</div>
              <div class="cand-fields">
                <span><b>Title:</b> {he(safe(cmeta.get("title")))}</span>
                <span><b>Authors:</b> {he(safe(", ".join(cmeta.get("authors",[])[:2])))}</span>
                <span><b>Year:</b> {he(safe(cmeta.get("year") or cmeta.get("date")))}</span>
                <span><b>Journal:</b> {he(safe(cmeta.get("journal")))}</span>
                <span><b>DOI:</b> {he(safe(cmeta.get("doi")))}</span>
              </div>
              <div class="cmp-row">{cmp_cells}</div>
            </div>"""

        if not cands_html:
            cands_html = '<div style="color:#64748b;font-size:12px">No external candidates retrieved.</div>'

        ids_html = ""
        for k in ("doi", "pmid", "pmc", "isbn", "arxiv_id", "url"):
            v = ec.get(k)
            if v:
                ids_html += f'<span class="id-chip"><b>{k.upper()}:</b> {he(v)}</span>'
        if not ids_html:
            ids_html = '<span style="color:#64748b;font-size:12px">No identifiers extracted.</span>'

        raw_html = f'<pre class="raw-pre">{he(raw[:1200])}{"…" if len(raw)>1200 else ""}</pre>' if raw else '<span style="color:#64748b">Empty</span>'

        detail_html = f"""
        <tr class="detail-row" id="detail-{n}" style="display:none">
          <td colspan="13">
            <div class="detail-panel">
              <div class="detail-grid">
                <div class="detail-section">
                  <div class="detail-heading">Resolver reason</div>
                  <div class="detail-reason">{he(reason)}</div>
                </div>
                <div class="detail-section">
                  <div class="detail-heading">Identifiers extracted</div>
                  <div>{ids_html}</div>
                </div>
                <div class="detail-section">
                  <div class="detail-heading">Reference type</div>
                  <div class="detail-txt">{he(rtype)}</div>
                </div>
                <div class="detail-section">
                  <div class="detail-heading">Methods attempted</div>
                  <div class="detail-txt">{he(", ".join(res.get("methods_attempted", [])) or "None")}</div>
                </div>
              </div>
              <div class="detail-heading" style="margin-top:14px">
                External candidates ({he(str(ncands))})
                <span style="font-size:11px;color:#64748b;font-weight:400;margin-left:6px">
                  ✓ match &nbsp; ✗ conflict &nbsp; ? unknown
                </span>
              </div>
              {cands_html}
              <div class="detail-heading" style="margin-top:14px">Integrity checks</div>
              <div class="detail-section" style="margin-top:6px">
                {_integrity_detail(integrity)}
              </div>
              {_claim_check_detail(claim_check)}
              {_drift_detail(drift)}
              <div class="detail-heading" style="margin-top:14px">Raw Wikipedia content</div>
              {raw_html}
            </div>
          </td>
        </tr>"""

        rows_html.append(f"""
        <tr class="data-row" data-status="{status}" data-type="{he(rtype)}" onclick="toggle({n})">
          <td class="num">{n}</td>
          <td style="font-size:12px;color:#94a3b8;max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{he(page_name)}</td>
          <td class="title-cell">{title_short}</td>
          <td>{he(authors)}</td>
          <td style="white-space:nowrap">{he(year)}</td>
          <td>{he(journal)}</td>
          <td style="white-space:nowrap;font-size:12px">{he(doi)}</td>
          <td>
            <span class="badge" style="background:{color}">{label}</span>
            {'<span class="int-badge" style="background:#7c3aed" title="This {{sfn}}/{{harv}} key (surname+year) matched MORE THAN ONE bibliography entry — a different, same-author-same-year work may have been used instead. Check manually.">AMBIGUOUS KEY</span>' if rtype == "shortened_footnote_ambiguous_duplicate_key" else ""}
            {_integrity_badges(integrity)}
            {_claim_badge(claim_check)}
            {_drift_badge(drift)}
            <button class="explain-btn" title="Explain in plain English"
              onclick="event.stopPropagation();showExplain({n}, this)"
              data-explain="{he(explain_text)}">?</button>
          </td>
          <td style="font-size:12px;color:#94a3b8">{he(rtype)}</td>
          <td class="num">{he(ncands)}</td>
          <td class="num">{he(n_used)}</td>
          <td class="expand-arrow">▶</td>
        </tr>
        {detail_html}""")

    rows_joined = "\n".join(rows_html)

    cards_html = ""
    total_examined = summ.get("references_examined", 1) or 1
    for s in statuses:
        v   = summ.get(s, 0)
        col = STATUS_COLORS[s]
        lbl = STATUS_LABELS[s]
        pct = round(100 * v / total_examined, 1)
        cards_html += f"""
        <div class="card" style="border-top:3px solid {col}">
          <div class="card-val" style="color:{col}">{v}</div>
          <div class="card-lbl">{lbl}</div>
          <div class="card-pct">{pct}%</div>
        </div>"""

    type_options = '<option value="">All types</option>'
    for t in sorted(type_names):
        type_options += f'<option value="{he(t)}">{he(t)} ({types[t]})</option>'

    donut_js = json.dumps({"labels": donut_lbls, "values": donut_vals, "colors": donut_cols})
    bar_js   = json.dumps({"labels": type_names, "values": type_counts})

    pages       = meta.get("wikipedia_pages") or ([meta["wikipedia_page"]] if meta.get("wikipedia_page") else [])
    if len(pages) == 1:
        page_title = pages[0]
    elif pages:
        page_title = f"{len(pages)} pages ({pages[0]}, …)"
    else:
        page_title = "Citation Audit"
    generated   = meta.get("generated_at_utc", "")
    version     = meta.get("resolver_version", "")
    n_extracted = inp.get("total_references_extracted", "?")
    n_audited   = inp.get("references_audited", "?")
    n_pages     = inp.get("pages_requested", len(pages) or 1)
    n_excluded  = inp.get("excluded_non_medical_count", 0)
    llm_model   = meta.get("llm_model")
    llm_temp    = meta.get("llm_temperature")
    diagnostics = data.get("diagnostics", {})
    n_net_fail  = diagnostics.get("network_failure_count", 0)
    per_page_summary = data.get("per_page_summary", [])
    search_scale = data.get("search_scale", {})
    n_search_results = search_scale.get("search_results_returned", 0)
    n_abstracts      = search_scale.get("abstracts_fetched", 0)
    external_section  = _external_sources_section(data)
    unsourced_section = _unsourced_claims_section(data)
    methodology_notes = data.get("methodology_notes", {})
    methodology_html  = ""
    for note in methodology_notes.values():
        methodology_html += f'<div style="margin-bottom:10px">{he(note)}</div>'

    sources_html = ""
    for row in per_page_summary:
        if row.get("fetch_failed") or not row.get("permanent_url"):
            continue
        sources_html += (
            f'<div style="margin-bottom:4px">'
            f'<a href="{he(row["permanent_url"])}" target="_blank" style="color:#60a5fa">{he(row["page"])}</a>'
            f' <span style="color:#64748b">(revision {he(row.get("revision_id"))}, fetched {he(row.get("fetched_at_utc",""))})</span>'
            f'</div>'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Audit — {he(page_title)}</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:system-ui,sans-serif;background:#0a0f1e;color:#cbd5e1;font-size:14px;line-height:1.5}}
header{{background:#111827;padding:18px 28px;border-bottom:1px solid #1e293b;display:flex;align-items:center;gap:16px;flex-wrap:wrap}}
header h1{{font-size:17px;font-weight:700;color:#f1f5f9}}
header .sub{{color:#64748b;font-size:12px;margin-top:2px}}
.meta-chips{{display:flex;gap:6px;flex-wrap:wrap;margin-left:auto}}
.chip{{background:#1e293b;border:1px solid #334155;border-radius:999px;padding:3px 10px;font-size:11px;color:#94a3b8}}
main{{padding:24px 28px;max-width:1600px;margin:0 auto}}
section{{margin-bottom:32px}}
h2{{font-size:12px;font-weight:600;color:#64748b;text-transform:uppercase;letter-spacing:.08em;margin-bottom:14px}}

.cards{{display:flex;gap:10px;flex-wrap:wrap}}
.card{{background:#111827;border-radius:8px;padding:16px 18px;min-width:120px;flex:1;border:1px solid #1e293b}}
.card-val{{font-size:26px;font-weight:700;line-height:1}}
.card-lbl{{font-size:11px;color:#64748b;margin-top:4px;text-transform:uppercase;letter-spacing:.05em}}
.card-pct{{font-size:11px;color:#374151;margin-top:2px}}

.charts-row{{display:flex;gap:16px;flex-wrap:wrap}}
.chart-box{{background:#111827;border:1px solid #1e293b;border-radius:8px;padding:20px;flex:1;min-width:280px}}
canvas{{max-width:100%;height:240px!important}}

.controls{{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:10px}}
.controls input,.controls select{{background:#111827;border:1px solid #1e293b;border-radius:6px;
  color:#e2e8f0;padding:6px 12px;font-size:13px;outline:none;transition:border-color .15s}}
.controls input{{flex:1;min-width:180px}}
.controls input:focus,.controls select:focus{{border-color:#3b82f6}}
.row-count{{font-size:12px;color:#64748b;margin-left:auto}}

.tbl-wrap{{overflow-x:auto;border-radius:8px;border:1px solid #1e293b}}
table{{width:100%;border-collapse:collapse;background:#111827}}
th{{background:#0a0f1e;padding:9px 10px;text-align:left;font-size:11px;font-weight:600;
    color:#475569;text-transform:uppercase;letter-spacing:.06em;white-space:nowrap;
    position:sticky;top:0;z-index:2;border-bottom:1px solid #1e293b}}
td{{padding:9px 10px;border-top:1px solid #0a0f1e;vertical-align:middle}}
.data-row{{cursor:pointer;transition:background .1s}}
.data-row:hover td{{background:#1a2236}}
.data-row.open td{{background:#1a2236}}
.num{{text-align:right;font-variant-numeric:tabular-nums;color:#64748b}}
.badge{{display:inline-block;border-radius:4px;padding:2px 8px;font-size:11px;font-weight:600;color:#fff;vertical-align:middle}}
.title-cell{{max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#e2e8f0}}
.expand-arrow{{text-align:center;color:#334155;font-size:11px;transition:transform .2s;width:24px}}
.data-row.open .expand-arrow{{transform:rotate(90deg);color:#60a5fa}}
tr.hidden{{display:none}}

/* integrity badges */
.int-badge{{display:inline-block;border-radius:3px;padding:1px 6px;font-size:10px;
           font-weight:700;vertical-align:middle;margin-left:4px;letter-spacing:.03em}}
.int-badge.ret{{background:#7f1d1d;color:#fca5a5;border:1px solid #dc2626}}
.int-badge.eoc{{background:#451a03;color:#fdba74;border:1px solid #ea580c}}
.int-badge.cor{{background:#1c1917;color:#fcd34d;border:1px solid #ca8a04}}
.int-badge.doaj{{background:#1e1b4b;color:#a5b4fc;border:1px solid #6366f1}}

/* explain button */
.explain-btn{{
  display:inline-flex;align-items:center;justify-content:center;
  width:18px;height:18px;border-radius:50%;
  background:#1e293b;border:1px solid #334155;
  color:#60a5fa;font-size:11px;font-weight:700;
  cursor:pointer;margin-left:5px;vertical-align:middle;
  line-height:1;transition:background .15s;
}}
.explain-btn:hover{{background:#1e40af;border-color:#3b82f6}}

/* explain popover */
#explainBox{{
  display:none;position:fixed;z-index:1000;
  background:#111827;border:1px solid #3b82f6;border-radius:10px;
  padding:18px 20px;max-width:420px;width:90vw;
  box-shadow:0 20px 60px rgba(0,0,0,.6);
  font-size:13px;line-height:1.7;color:#cbd5e1;
}}
#explainBox .ex-title{{font-weight:700;color:#f1f5f9;margin-bottom:10px;font-size:14px;display:flex;align-items:center;gap:8px}}
#explainBox .ex-close{{margin-left:auto;cursor:pointer;color:#64748b;font-size:18px;line-height:1}}
#explainBox .ex-close:hover{{color:#f1f5f9}}
#explainBox p{{margin-bottom:6px}}
#explainBox .ex-line{{margin-bottom:4px}}

/* detail panel */
.detail-row td{{padding:0;border-top:none}}
.detail-panel{{background:#0d1526;border-top:1px solid #1e293b;border-bottom:2px solid #3b82f6;padding:20px 24px}}
.detail-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px;margin-bottom:16px}}
.detail-section{{background:#111827;border:1px solid #1e293b;border-radius:6px;padding:14px}}
.detail-heading{{font-size:11px;font-weight:600;color:#475569;text-transform:uppercase;letter-spacing:.07em;margin-bottom:8px}}
.detail-reason{{color:#e2e8f0;font-size:13px;line-height:1.6}}
.detail-txt{{color:#94a3b8;font-size:13px}}
.id-chip{{display:inline-block;background:#1e293b;border-radius:4px;padding:2px 8px;font-size:11px;margin:2px 4px 2px 0;color:#94a3b8}}
.id-chip b{{color:#60a5fa}}
.cand-block{{background:#111827;border:1px solid #1e293b;border-radius:6px;padding:12px 14px;margin-top:8px}}
.cand-src{{font-size:11px;font-weight:600;color:#60a5fa;margin-bottom:6px}}
.cand-fields{{display:flex;flex-wrap:wrap;gap:6px 20px;font-size:12px;color:#94a3b8;margin-bottom:8px}}
.cand-fields b{{color:#64748b}}
.cmp-row{{display:flex;gap:8px;flex-wrap:wrap}}
.cmp-pill{{font-size:12px;font-weight:600;background:#0a0f1e;border-radius:4px;padding:2px 7px}}
.raw-pre{{background:#0a0f1e;border:1px solid #1e293b;border-radius:4px;padding:10px 12px;
          font-size:11px;font-family:monospace;white-space:pre-wrap;word-break:break-all;
          color:#64748b;max-height:160px;overflow-y:auto;margin-top:4px}}
</style>
</head>
<body>

<!-- explain popover -->
<div id="explainBox">
  <div class="ex-title">
    <span>📋 Plain English explanation</span>
    <span class="ex-close" onclick="closeExplain()">✕</span>
  </div>
  <div id="explainContent"></div>
</div>

<header>
  <div>
    <h1>Citation Audit — {he(page_title)}</h1>
    <div class="sub">Generated {he(generated)}</div>
  </div>
  <div class="meta-chips">
    <span class="chip">v{he(version)}</span>
    <span class="chip">{n_pages} page{'s' if n_pages != 1 else ''}</span>
    <span class="chip">{n_extracted} total extracted</span>
    <span class="chip">{n_audited} audited</span>
    <span class="chip">{n_excluded} non-medical excluded</span>
    {f'<span class="chip">model: {he(llm_model)} (temp {he(llm_temp)})</span>' if llm_model else ""}
    {f'<span class="chip" style="border-color:#dc2626;color:#fca5a5">{n_net_fail} network failures</span>' if n_net_fail else ""}
    {f'<span class="chip">{n_search_results:,} search results scanned</span>' if n_search_results else ""}
    {f'<span class="chip">{n_abstracts:,} abstracts compared</span>' if n_abstracts else ""}
  </div>
</header>
<main>

{f'''<section>
  <h2>Methodology notes — read before writing this up</h2>
  <div class="detail-section" style="font-size:12px;color:#94a3b8;line-height:1.6">
    {methodology_html}
  </div>
</section>''' if methodology_html else ""}

<section>
  <h2>Sources audited (exact Wikipedia version, pinned by revision)</h2>
  <div class="detail-section" style="font-size:13px">
    {sources_html or '<span style="color:#64748b">No page metadata available.</span>'}
  </div>
</section>

<section>
  <h2>Resolution status</h2>
  <div class="cards">{cards_html}</div>
</section>

{external_section}
{unsourced_section}

<section>
  <h2>Visualizations</h2>
  <div class="charts-row">
    <div class="chart-box">
      <div style="font-size:13px;font-weight:600;margin-bottom:12px;color:#e2e8f0">Status distribution</div>
      <canvas id="donutChart"></canvas>
    </div>
    <div class="chart-box">
      <div style="font-size:13px;font-weight:600;margin-bottom:12px;color:#e2e8f0">Reference types</div>
      <canvas id="barChart"></canvas>
    </div>
  </div>
</section>

<section>
  <h2>All citations — click row to expand · click ? for plain English</h2>
  <div class="controls">
    <input type="text" id="search" placeholder="Search title, author, journal, DOI…">
    <select id="statusFilter">
      <option value="">All statuses</option>
      <option value="identified">Identified</option>
      <option value="possible">Possible</option>
      <option value="conflicting">Conflicting</option>
      <option value="unresolved">Unresolved</option>
      <option value="invalid_identifier">Invalid ID</option>
    </select>
    <select id="typeFilter">{type_options}</select>
    <span class="row-count" id="rowCount"></span>
  </div>
  <div class="tbl-wrap">
    <table id="mainTable">
      <thead>
        <tr>
          <th>#</th>
          <th>Page</th>
          <th>Title / URL</th>
          <th>Authors</th>
          <th>Year</th>
          <th>Journal</th>
          <th>DOI</th>
          <th>Status</th>
          <th>Type</th>
          <th>Cands</th>
          <th>Cited</th>
          <th></th>
        </tr>
      </thead>
      <tbody id="tbody">
{rows_joined}
      </tbody>
    </table>
  </div>
</section>
</main>

<script>
// ---- charts ----------------------------------------------------------------
const DONUT = {donut_js};
const BAR   = {bar_js};

function drawDonut(id, data) {{
  const c = document.getElementById(id);
  const ctx = c.getContext('2d');
  c.width = c.offsetWidth||380; c.height=240;
  const cx=c.width/2, cy=c.height/2;
  const R=Math.min(cx,cy)-12, r=R*0.54;
  const total=data.values.reduce((a,b)=>a+b,0)||1;
  let angle=-Math.PI/2;
  data.values.forEach((v,i)=>{{
    if(!v)return;
    const sweep=(v/total)*2*Math.PI;
    ctx.beginPath();ctx.moveTo(cx,cy);
    ctx.arc(cx,cy,R,angle,angle+sweep);ctx.closePath();
    ctx.fillStyle=data.colors[i];ctx.fill();
    angle+=sweep;
  }});
  ctx.beginPath();ctx.arc(cx,cy,r,0,2*Math.PI);
  ctx.fillStyle='#111827';ctx.fill();
  let lx=8,ly=10;
  data.labels.forEach((lbl,i)=>{{
    if(!data.values[i])return;
    ctx.fillStyle=data.colors[i];ctx.fillRect(lx,ly,10,10);
    ctx.fillStyle='#94a3b8';ctx.font='11px system-ui,sans-serif';
    ctx.fillText(`${{lbl}} (${{data.values[i]}})`,lx+14,ly+9);
    ly+=18;
  }});
}}

function drawBar(id, data) {{
  const c=document.getElementById(id);
  const ctx=c.getContext('2d');
  c.width=c.offsetWidth||460;c.height=240;
  const pad={{l:8,r:12,t:18,b:90}};
  const W=c.width-pad.l-pad.r, H=c.height-pad.t-pad.b;
  const max=Math.max(...data.values,1);
  const n=data.labels.length||1;
  const step=W/n, bw=Math.max(4,step-6);
  data.values.forEach((v,i)=>{{
    const bh=(v/max)*H, bx=pad.l+i*step+(step-bw)/2, by=pad.t+H-bh;
    ctx.fillStyle='#1e40af';ctx.fillRect(bx,by,bw,bh);
    ctx.fillStyle='#60a5fa';ctx.font='10px system-ui,sans-serif';
    ctx.textAlign='center';ctx.fillText(v,bx+bw/2,by-4);
    ctx.save();ctx.translate(bx+bw/2,pad.t+H+6);ctx.rotate(-Math.PI/4);
    ctx.textAlign='right';ctx.fillStyle='#64748b';
    ctx.fillText(data.labels[i],0,0);ctx.restore();
  }});
}}

window.addEventListener('load',()=>{{drawDonut('donutChart',DONUT);drawBar('barChart',BAR);}});

// ---- explain popover -------------------------------------------------------
function showExplain(n, btn) {{
  const text = btn.getAttribute('data-explain') || 'No explanation available.';
  const lines = text.split('\\n');
  let html = '';
  for (const line of lines) {{
    if (line.trim() === '') {{ html += '<div style="height:6px"></div>'; continue; }}
    html += `<div class="ex-line">${{escHtml(line)}}</div>`;
  }}
  document.getElementById('explainContent').innerHTML = html;
  const box = document.getElementById('explainBox');
  box.style.display = 'block';
  // position near button
  const rect = btn.getBoundingClientRect();
  const bw2  = box.offsetWidth || 420;
  let left = rect.left + window.scrollX;
  let top  = rect.bottom + window.scrollY + 6;
  if (left + bw2 > window.innerWidth - 16) left = window.innerWidth - bw2 - 16;
  box.style.left = left + 'px';
  box.style.top  = top  + 'px';
}}

function closeExplain() {{
  document.getElementById('explainBox').style.display = 'none';
}}

function escHtml(s) {{
  return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}}

document.addEventListener('click', e => {{
  const box = document.getElementById('explainBox');
  if (box.style.display==='block' && !box.contains(e.target) && !e.target.classList.contains('explain-btn')) {{
    closeExplain();
  }}
}});

// ---- expand/collapse -------------------------------------------------------
function toggle(n) {{
  const row  = document.getElementById('detail-'+n);
  const data = row.previousElementSibling;
  const open = row.style.display !== 'none';
  row.style.display = open ? 'none' : 'table-row';
  data.classList.toggle('open', !open);
}}

// ---- filter ----------------------------------------------------------------
const tbody       = document.getElementById('tbody');
const searchInput = document.getElementById('search');
const statusSel   = document.getElementById('statusFilter');
const typeSel     = document.getElementById('typeFilter');
const rowCountEl  = document.getElementById('rowCount');
const dataRows    = Array.from(tbody.querySelectorAll('tr.data-row'));

function applyFilters() {{
  const q=searchInput.value.toLowerCase(), status=statusSel.value, type=typeSel.value;
  let visible=0;
  dataRows.forEach(tr=>{{
    const text=tr.textContent.toLowerCase();
    const show=(!q||text.includes(q))&&(!status||tr.dataset.status===status)&&(!type||tr.dataset.type===type);
    tr.classList.toggle('hidden',!show);
    const detail=tr.nextElementSibling;
    if(detail&&detail.classList.contains('detail-row')&&!show) detail.style.display='none';
    if(show)visible++;
  }});
  rowCountEl.textContent=`${{visible}} of ${{dataRows.length}} rows`;
}}

searchInput.addEventListener('input',applyFilters);
statusSel.addEventListener('change',applyFilters);
typeSel.addEventListener('change',applyFilters);
applyFilters();
</script>
</body>
</html>"""


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("audit.json")
    if not src.exists():
        print(f"ERROR: {src} not found.")
        sys.exit(1)
    print(f"Reading {src} …")
    data = json.loads(src.read_text(encoding="utf-8"))
    out  = src.with_name(src.stem + "_report.html")
    out.write_text(build_html(data), encoding="utf-8")
    print(f"Report written → {out}")
    print("Opening in browser…")
    webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    main()
