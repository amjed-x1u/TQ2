"""Reusable transaction-result pieces for the Streamlit pages.

Everything shown here comes from the engine's result dict (qtrust.engine.QRSimEngine.assess). Nothing is
computed or styled to suggest a different decision. REVIEW is a candidate case for an analyst, never a
confirmed fraud; the wording keeps that distinction on every decision.

Decision codes (APPROVE, REVIEW, BLOCK) are never translated: they are API values. Only the words around them are.
"""
import html

import streamlit as st

from qtrust.i18n import text
from ui.common import t, ui_lang
from ui.theme import DECISION_COLORS, TOKENS


def decision_pill(decision):
    """Coloured pill with the decision code and a text label, so colour is never the only signal."""
    colour = DECISION_COLORS.get(decision, TOKENS["text2"])
    word = t("res.word." + decision) if decision in DECISION_COLORS else decision
    return (f'<span style="display:inline-block;padding:6px 14px;border-radius:999px;font-weight:650;'
            f'border:1px solid {colour};color:{colour};background:transparent;">'
            f'{html.escape(decision)} · {html.escape(word)}</span>')


def risk_scale_html(score, review_from, block_from):
    """A linear 0-1 bar: APPROVE, REVIEW and BLOCK bands, a marker at the score, and the two thresholds."""
    def pct(x):
        return max(0.0, min(100.0, 100.0 * x))
    r, b = pct(review_from), pct(block_from)
    marker = pct(score)
    band = lambda start, end, colour: (f'<div style="position:absolute;left:{start:.3f}%;width:{end - start:.3f}%;'
                                       f'top:0;bottom:0;background:{colour};opacity:0.85;"></div>')
    bands = (band(0, r, DECISION_COLORS["APPROVE"]) + band(r, b, DECISION_COLORS["REVIEW"])
             + band(b, 100, DECISION_COLORS["BLOCK"]))
    label = html.escape(t("res.scale_label", score=f"{score:.4f}", review=f"{review_from:.4f}",
                          block=f"{block_from:.4f}"))
    return f"""
    <div role="img" aria-label="{label}"
         style="position:relative;height:18px;border-radius:999px;overflow:hidden;background:{TOKENS['bg2']};
                border:1px solid {TOKENS['border']};">
      {bands}
      <div style="position:absolute;left:{marker:.3f}%;top:-5px;bottom:-5px;width:3px;margin-left:-1.5px;
                  background:{TOKENS['text']};border-radius:2px;"></div>
    </div>
    <div style="display:flex;justify-content:space-between;color:{TOKENS['text2']};font-size:0.8rem;margin-top:6px;">
      <span>0</span><span>{html.escape(t('res.review_from'))} {review_from:.4f}</span>
      <span>{html.escape(t('res.block_from'))} {block_from:.4f}</span><span>1</span>
    </div>"""


def render_decision_result(result, tx):
    """The result panel: decision, score, thresholds, model version, latency, reasons and the disclaimer."""
    decision = result["decision"]
    th = result["thresholds"]
    score = result["risk_score"]
    with st.container(border=True):
        st.markdown(decision_pill(decision), unsafe_allow_html=True)
        st.write("")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric(t("res.model_score"), f"{score:.4f}", help=t("res.model_score_help"), border=True)
        m2.metric(t("res.risk_pct"), f"{100 * score:.2f}%", border=True)
        m3.metric(t("res.threshold"), f"{th['review_from']:.4f}", help=t("res.threshold_help"), border=True)
        m4.metric(t("res.latency"), f"{result['latency_ms']} ms", border=True)
        st.markdown(risk_scale_html(score, th["review_from"], th["block_from"]), unsafe_allow_html=True)
        st.write("")
        st.markdown(f"**{t('res.final')}: {decision}.** {html.escape(result['explanation']['text'])}")
        if result["reasons"]:
            st.markdown(f"**{t('res.signals')}**")
            for r in result["reasons"]:
                st.markdown(f"- {html.escape(r)}")
        else:
            st.caption(t("res.no_signal"))
        st.caption(f"{t('res.not_finding')} {t('res.model_line', version=result['model']['version'], data=result['model']['data'])}")
        st.caption(text("disclaimer", ui_lang()))
