"""Shared accessible Streamlit UI helpers."""
import streamlit as st


def render_plain_text_block(text: str):
    """Render read-only plain text with line wrapping and built-in copy support."""
    return st.code(text, language=None, wrap_lines=True)
