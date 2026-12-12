"""Shared Streamlit styling helpers for WCAG 2.2 AA caption contrast."""

import streamlit as st

CAPTION_CONTRAST_CSS = """
<style data-agents365-caption-contrast="true">
.stApp [data-testid="stCaptionContainer"] {
    color: #52525b;
    opacity: 1;
}

.stApp [data-testid="stCaptionContainer"] p {
    color: #52525b;
}

@media (forced-colors: active) {
    .stApp [data-testid="stCaptionContainer"],
    .stApp [data-testid="stCaptionContainer"] p {
        color: CanvasText;
        opacity: 1;
    }
}
</style>
""".strip()


def apply_caption_contrast_styles() -> None:
    """Inject scoped CSS so st.caption meets WCAG 2.2 AA contrast (7.73:1 on #ffffff)."""
    st.markdown(CAPTION_CONTRAST_CSS, unsafe_allow_html=True)
