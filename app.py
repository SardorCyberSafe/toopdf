"""Toopdf — Streamlit web interface."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import streamlit as st
from loguru import logger

from toopdf.client import Toopdf

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="Toopdf — PDF vositalari",
    page_icon="📄",
    layout="centered",
)

# ---------------------------------------------------------------------------
# Tool categories
# ---------------------------------------------------------------------------

TOOL_CATEGORIES: dict[str, list[str]] = {
    "🌐 Tarjima": ["translate"],
    "🔄 Konvertatsiya": [
        "pdf-to-word", "pdf-to-jpg", "pdf-to-excel",
        "pdf-to-ppt", "pdf-to-image",
    ],
    "✂️ Tahrirlash": [
        "merge-pdf", "split-pdf", "compress-pdf",
        "rotate-pdf-pages", "delete-pdf-pages",
        "extract-pdf-pages", "crop-pdf", "resize-pdf",
    ],
    "🛡️ Himoya": [
        "encrypt-pdf", "unlock-pdf", "watermark-pdf",
    ],
    "🔍 Boshqa": [
        "ocr-pdf", "repair-pdf", "grayscale-pdf",
        "extract-text-from-pdf",
    ],
}

FLATTENED_TOOLS: list[str] = []
for tools in TOOL_CATEGORIES.values():
    FLATTENED_TOOLS.extend(tools)


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

if "processed" not in st.session_state:
    st.session_state.processed = False
if "result_path" not in st.session_state:
    st.session_state.result_path = None
if "result_name" not in st.session_state:
    st.session_state.result_name = ""


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

st.title("📄 Toopdf")
st.markdown(
    "Brauzersiz PDF bilan ishlash vositasi. "
    "Barcha vositalar **bepul**!"
)

# File uploader
uploaded_file = st.file_uploader(
    "PDF faylni yuklang",
    type=["pdf"],
    help="Faqat PDF formatidagi fayllar qabul qilinadi",
)

# Tool selection
st.subheader("🔧 Vositani tanlang")
col1, col2 = st.columns([1, 1])

selected_tool = None
with col1:
    category = st.selectbox(
        "Kategoriya",
        options=list(TOOL_CATEGORIES.keys()),
    )
with col2:
    tools_in_cat = TOOL_CATEGORIES[category]
    tool_labels = {t: t.replace("-", " ").title() for t in tools_in_cat}
    selected_label = st.selectbox(
        "Vosita",
        options=list(tool_labels.values()),
    )
    # Map back to tool name
    for key, val in tool_labels.items():
        if val == selected_label:
            selected_tool = key
            break

# Language options (only for translate)
if selected_tool == "translate":
    col3, col4 = st.columns([1, 1])
    with col3:
        from_lang = st.text_input("Qaysi tildan", value="en", max_chars=2,
                                  help="2 harfli kod (en, ru, uz...)")
    with col4:
        to_lang = st.text_input("Qaysi tilga", value="uz", max_chars=2,
                                help="2 harfli kod (uz, ru, en...)")
else:
    from_lang = "en"
    to_lang = "uz"

# Process button
process_btn = st.button(
    f"🚀 {selected_label}",
    type="primary",
    use_container_width=True,
    disabled=not uploaded_file,
)

# ---------------------------------------------------------------------------
# Processing
# ---------------------------------------------------------------------------

if process_btn and uploaded_file:
    with st.spinner("⏳ Ishlanmoqda..."):
        try:
            # Save uploaded file to temp
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                tmp.write(uploaded_file.getbuffer())
                tmp_path = Path(tmp.name)

            # Progress bar
            progress_bar = st.progress(0, "Fayl yuklanmoqda...")

            with Toopdf() as api:
                progress_bar.progress(20, text="Serverga yuborilmoqda...")

                if selected_tool == "translate":
                    result = api.translate(
                        tmp_path,
                        from_lang=from_lang,
                        to_lang=to_lang,
                    )
                else:
                    result = api.convert(selected_tool, tmp_path)

                progress_bar.progress(90, text="Yakunlanmoqda...")

            # Read result
            if isinstance(result, Path) and result.exists():
                st.session_state.result_path = str(result)
                st.session_state.result_name = f"toopdf_{result.name}"
                st.session_state.processed = True
                progress_bar.progress(100, text="✅ Tayyor!")
            else:
                st.success(f"✅ {selected_label} bajarildi!")
                st.json(result if isinstance(result, dict) else str(result))
                st.session_state.processed = False

            # Cleanup temp
            tmp_path.unlink(missing_ok=True)

        except Exception as exc:
            st.error(f"❌ Xatolik: {str(exc)[:300]}")
            logger.error(f"Web error: {exc}")
            st.session_state.processed = False

# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------

if st.session_state.processed and st.session_state.result_path:
    result_path = Path(st.session_state.result_path)
    if result_path.exists():
        with open(result_path, "rb") as f:
            st.download_button(
                label="📥 Natijani yuklab olish",
                data=f,
                file_name=st.session_state.result_name,
                mime="application/pdf",
                use_container_width=True,
            )
        # Cleanup after download
        result_path.unlink(missing_ok=True)
        st.session_state.processed = False

# ---------------------------------------------------------------------------
# Info
# ---------------------------------------------------------------------------

st.divider()
with st.expander("ℹ️ Toopdf haqida"):
    st.markdown("""
    **Toopdf** — bu brauzersiz PDF bilan ishlash vositasi.
    
    **Imkoniyatlar:**
    - 30+ PDF vosita (tarjima, konvertatsiya, tahrirlash)
    - Batch ishlov
    - Xavfsiz (shifrlangan ma'lumotlar)
    - Barchasi bepul
    
    **O'rnatish:**
    ```bash
    pip install toopdf
    ```
    
    **GitHub:** https://github.com/SardorCyberSafe/toopdf
    """)
