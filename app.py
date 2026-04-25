from __future__ import annotations

from pathlib import Path

import streamlit as st

from analyzer import analyze_file
from procedure_catalog import PROCEDURE_CONFIGS, PROCEDURE_OPTIONS


st.set_page_config(
    page_title="RRC / NAS Procedure Analyzer",
    page_icon=":material/radio_button_checked:",
    layout="wide",
    initial_sidebar_state="expanded",
)


CUSTOM_CSS = """
<style>
:root {
    --sand: #f5efe3;
    --paper: #fffaf2;
    --ink: #1f2a30;
    --muted: #5e6d75;
    --teal: #0c6b70;
    --amber: #d97706;
    --rose: #a63a50;
    --line: rgba(12, 107, 112, 0.16);
}

.stApp {
    background:
        radial-gradient(circle at top right, rgba(217, 119, 6, 0.14), transparent 28%),
        radial-gradient(circle at top left, rgba(12, 107, 112, 0.12), transparent 34%),
        linear-gradient(180deg, #f7f1e8 0%, #f5efe3 100%);
    color: var(--ink);
}

[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #17343d 50%, #10262c 10%);
}

[data-testid="stSidebar"] * {
    color: #11f6f7 !important;
}

.hero {
    padding: 1.4rem 1.5rem;
    border-radius: 22px;
    background: linear-gradient(135deg, rgba(255, 250, 242, 0.98), rgba(250, 236, 212, 0.92));
    border: 1px solid rgba(217, 119, 6, 0.20);
    box-shadow: 0 20px 50px rgba(22, 39, 45, 0.08);
    margin-bottom: 1rem;
}

.hero h1 {
    margin: 0;
    font-size: 2rem;
    letter-spacing: 0.02em;
    font-family: Cambria, Georgia, "Trebuchet MS", serif;
}

.hero p {
    margin: 0.45rem 0 0;
    color: var(--muted);
    max-width: 62rem;
    line-height: 1.5;
}

.metric-strip {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.85rem;
    margin: 1rem 0 1.3rem;
}

.metric-card {
    border-radius: 18px;
    padding: 1rem 1.1rem;
    background: rgba(255, 250, 242, 0.96);
    border: 1px solid var(--line);
}

.metric-card .label {
    font-size: 0.82rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--muted);
}

.metric-card .value {
    margin-top: 0.35rem;
    font-size: 1.45rem;
    font-weight: 700;
    color: var(--teal);
}

.section-note {
    margin-top: -0.35rem;
    margin-bottom: 0.75rem;
    color: var(--muted);
}

div[data-testid="stDataFrame"] {
    border: 1px solid var(--line);
    border-radius: 18px;
    overflow: hidden;
    background: rgba(255, 250, 242, 0.88);
}

div[data-testid="stTextArea"] textarea {
    background: rgba(255, 250, 242, 0.94);
    border-radius: 18px;
}

@media (max-width: 900px) {
    .metric-strip {
        grid-template-columns: 1fr;
    }
}
</style>
"""


def format_size(size_in_bytes: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size_in_bytes)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{size_in_bytes} B"


def render_reference_block() -> None:
    st.markdown("### 3GPP Reference Map")
    st.markdown(
        """
        - `5G NR`: TS 38.211 / 38.213 for physical procedures, TS 38.331 for RRC, and TS 24.501 for 5GS NAS.
        - `LTE`: TS 36.211 / 36.304 / 36.331 for LTE radio procedures and TS 24.301 for EPS NAS.
        - `IMS`: TS 24.229 for SIP / IMS registration signalling.
        - `NSA`: TS 36.300, TS 36.331, TS 36.211, and TS 36.304 define the LTE anchor behaviour used by EN-DC.
        """
    )


st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

st.markdown(
    """
    <section class="hero">
        <h1>RRC / NAS Procedure Analyzer</h1>
        <p>
            Upload a modem trace, choose the telecom procedure from the left sidebar, and the app will stream-parse
            the file to extract important parameters, build an L3 call flow, and flag likely UE-side or NW-side issues.
        </p>
    </section>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("Inputs")
    st.caption("Designed for `.txt` modem traces from 1 KB to large multi-hundred MB / 1 GB style logs.")
    uploaded_file = st.file_uploader("Upload a trace log", type=["txt", "log"])
    selected_procedure = st.selectbox("Procedure filter", PROCEDURE_OPTIONS)
    run_analysis = st.button("Analyze selected procedure", type="primary", use_container_width=True)

    st.divider()
    st.subheader("Selected procedure")
    selected_config = PROCEDURE_CONFIGS[selected_procedure]
    st.write(selected_config.summary)
    st.markdown(
        "\n".join(f"- [{label}]({url})" for label, url in selected_config.specs)
    )

if uploaded_file is None:
    st.info("Upload a trace file from the sidebar to start the procedure analysis.")
    render_reference_block()
    st.stop()

file_name = uploaded_file.name
file_size = getattr(uploaded_file, "size", 0)
analysis = None

if run_analysis:
    with st.spinner("Streaming the trace, extracting signalling markers, and checking the selected procedure..."):
        analysis = analyze_file(uploaded_file, selected_procedure)

if analysis is None:
    st.markdown(
        """
        <div class="metric-strip">
            <div class="metric-card">
                <div class="label">Uploaded file</div>
                <div class="value">Ready</div>
            </div>
            <div class="metric-card">
                <div class="label">Filename</div>
                <div class="value">""" + Path(file_name).name + """</div>
            </div>
            <div class="metric-card">
                <div class="label">Size</div>
                <div class="value">""" + format_size(file_size) + """</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.warning("Choose a filter and click `Analyze selected procedure` to generate the tables and diagnostics.")
    render_reference_block()
    st.stop()

issue_count = int((analysis.issues["Severity"] != "Info").sum())
st.markdown(
    f"""
    <div class="metric-strip">
        <div class="metric-card">
            <div class="label">File</div>
            <div class="value">{Path(file_name).name}</div>
        </div>
        <div class="metric-card">
            <div class="label">Matched signalling events</div>
            <div class="value">{len(analysis.matched_events)}</div>
        </div>
        <div class="metric-card">
            <div class="label">Detected risk items</div>
            <div class="value">{issue_count}</div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

st.markdown("### Important Parameters")
st.caption("Important parameters only, curated for the selected telecom procedure.")
st.dataframe(analysis.parameters, use_container_width=True, hide_index=True)

st.markdown("### L3 Signalling Call Flow")
st.caption("RRC and NAS message progression shown as a UE-to-network / network-to-UE call-flow table.")
st.dataframe(analysis.call_flow, use_container_width=True, hide_index=True)

st.markdown("### Unexpected Issues")
st.caption("Potential service-impacting abnormalities tagged as `UE` or `NW` wherever the trace gives enough evidence.")
st.dataframe(analysis.issues, use_container_width=True, hide_index=True)

st.markdown("### Problem Description")
st.text_area(
    "Problem Description",
    value=analysis.description,
    height=260,
    label_visibility="collapsed",
)

with st.expander("Procedure-specific 3GPP references", expanded=False):
    st.markdown(
        "\n".join(f"- [{label}]({url})" for label, url in analysis.config.specs)
    )
    render_reference_block()
